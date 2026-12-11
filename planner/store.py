"""Transactional SQLite persistence, snapshots, and append-only meal revisions."""
import json
import sqlite3
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timezone
from pathlib import Path
from .ingredients import parse_text, aggregate
from .engine import dates, validate, generate

def now(): return datetime.now(timezone.utc).isoformat()
def dump(value): return json.dumps(value,ensure_ascii=False)

class Store:
    def __init__(self,path):
        self.path=str(path)
        Path(path).parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS migrations(version INTEGER PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS confirmed_plans(
                    start TEXT PRIMARY KEY,
                    confirmed_at TEXT NOT NULL,
                    FOREIGN KEY(start) REFERENCES plans(start)
                );
                CREATE TABLE IF NOT EXISTS recipes(id INTEGER PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS meals(date TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS plans(start TEXT PRIMARY KEY, created TEXT NOT NULL, updated TEXT NOT NULL, groceries TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY, start TEXT NOT NULL, kind TEXT NOT NULL, created TEXT NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS prices(id TEXT PRIMARY KEY, price REAL NOT NULL, unit TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS cycle_budgets(start TEXT PRIMARY KEY, amount REAL NOT NULL);
            ''')
            if not db.execute('SELECT 1 FROM migrations WHERE version=1').fetchone():
                for recipe in json.loads(Path(__file__).with_name('seed.json').read_text()):
                    recipe.update(ingredients=parse_text(recipe['ingredient_text']),archived=False,created=now(),updated=now())
                    db.execute('INSERT INTO recipes(id,data) VALUES(?,?)',(recipe['id'],dump(recipe)))
                for key,value in [('season','winter'),('budget',300),('timezone','America/Detroit'),('eat_out_anchor','2026-10-16')]:
                    db.execute('INSERT INTO settings VALUES(?,?)',(key,dump(value)))
                db.execute('INSERT INTO migrations VALUES(1)')
    def connect(self):
        db=sqlite3.connect(self.path,timeout=15)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('PRAGMA journal_mode=WAL')
        return db
    def recipes(self,db):
        recipes={r['id']:json.loads(r['data']) for r in db.execute('SELECT * FROM recipes')}
        for recipe in recipes.values():
            recipe['ingredients']=parse_text(recipe['ingredient_text'])
            if recipe.get('review','').startswith('Rice is in the title') and any(
                'rice' in i['name'].casefold()
                for i in recipe.get('ingredients',[])
            ):
                recipe['review']=''
        return recipes

    def catalog(self,recipes):
        from .ingredients import canonical
        import re

        catalog={}
        for recipe in recipes.values():
            for item in recipe.get('ingredients',[]):
                options=item.get('alternatives') or [item['name']]
                for option in options:
                    name=canonical(option)
                    ident=name+(
                        '|'+item['note'].casefold()
                        if item.get('note') and any(
                            x in item['note'].casefold()
                            for x in ('flavored','flavoured')
                        ) else ''
                    )
                    if ident not in catalog:
                        catalog[ident]=dict(
                            id=ident,
                            name={
                                'minced garlic':'Minced garlic',
                                'potatoes':'Potatoes',
                                'bbq sauce':'BBQ sauce',
                                'white rice':'White rice'
                            }.get(ident,option.strip()),
                            suggested_unit=item.get('unit') or 'count'
                        )
        return sorted(
            catalog.values(),
            key=lambda x:x['name'].casefold()
        )

    def price_entries(self,db):
        from .ingredients import canonical

        packages={}
        exists=db.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type='table' AND name='price_packages'"
        ).fetchone()
        if exists:
            packages={
                row['id']:(row['quantity'],row['unit'])
                for row in db.execute(
                    'SELECT id,quantity,unit FROM price_packages'
                )
            }

        result={}
        rows=db.execute('SELECT * FROM prices').fetchall()
        rows=sorted(rows,key=lambda row:(
            row['id'].split('|',1)[0]==canonical(
                row['id'].split('|',1)[0]
            ),row['id']
        ))
        for row in rows:
            parts=row['id'].split('|',1)
            ident=canonical(parts[0])
            if len(parts)>1:
                ident+='|'+parts[1]
            pack=packages.get(row['id'])
            result[ident]=dict(
                price=row['price'],unit=row['unit'],
                package_quantity=pack[0] if pack else None,
                package_unit=pack[1] if pack else None
            )
        return result


    def estimate(self,item,price):
        # Estimate one complete purchasable package.
        # Container size is unknown; label this assumption in the UI.
        if (
            price
            and price.get('unit') == 'count'
            and not item.get('estimate_incomplete')
        ):
            parts=item.get('components') or {}
            if len(parts)==1:
                family,amount=next(iter(parts.items()))
                if (
                    family in (
                        'volume','metric_volume',
                        'weight','metric_weight'
                    )
                    and isinstance(amount,(int,float))
                    and amount>0
                ):
                    return float(price['price'])

        if not price or item.get('estimate_incomplete'):
            return None
        components=item.get('components',{})
        if len(components)!=1:
            return None
        conversions={'dozen':('count',12),
            'cups':('volume',48), 'gallons':('volume',768),
            'tbsp':('volume',3),
            'tsp':('volume',1),
            'lbs':('weight',16),
            'oz':('weight',1),
            'g':('metric_weight',1),
            'kg':('metric_weight',1000),
            'ml':('metric_volume',1),
            'l':('metric_volume',1000)
        }
        unit=price['unit']
        family,factor=conversions.get(unit,(unit,1))
        if family not in components:
            return None
        amount=Decimal(str(components[family]))
        cost=amount/Decimal(str(factor))*Decimal(str(price['price']))
        return float(cost.quantize(
            Decimal('0.01'),rounding=ROUND_HALF_UP
        ))

    def set_prices(self,entries):
        units={
            'count','dozen','lbs','oz','g','kg','ml','l',
            'gallons','cups','tbsp','tsp',
            'cans','boxes','bags','packs','loaves'
        }
        if not isinstance(entries,list) or len(entries)>500:
            raise ValueError('Invalid price list.')

        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute(
                'CREATE TABLE IF NOT EXISTS price_packages ('
                'id TEXT PRIMARY KEY,'
                'quantity REAL NOT NULL,'
                'unit TEXT NOT NULL)'
            )
            allowed={
                x['id'] for x in self.catalog(self.recipes(db))
            }
            previous={
                r['id']:(r['quantity'],r['unit'])
                for r in db.execute(
                    'SELECT id,quantity,unit FROM price_packages'
                )
            }
            seen=set()
            rows=[]
            packages=[]

            for entry in entries:
                if not isinstance(entry,dict):
                    raise ValueError('Invalid price entry.')
                ident=entry.get('id')
                unit=entry.get('unit')
                if ident not in allowed or ident in seen or unit not in units:
                    raise ValueError('Invalid ingredient or unit.')
                seen.add(ident)

                value=entry.get('price')
                if value is None or value=='':
                    continue
                if isinstance(value,bool):
                    raise ValueError(f'{ident}: Invalid price.')
                try:
                    number=Decimal(str(value))
                except Exception:
                    raise ValueError(f'{ident}: Price must be numeric.')
                if (
                    not number.is_finite() or number<0
                    or number>100000
                    or number.as_tuple().exponent < -2
                ):
                    raise ValueError(f'{ident}: Enter a price between 0 and 100000 with up to two decimal places.')
                rows.append((ident,float(number),unit))

                if (
                    'package_quantity' not in entry
                    and 'package_unit' not in entry
                ):
                    if ident in previous:
                        quantity,punit=previous[ident]
                        packages.append((ident,quantity,punit))
                    continue

                quantity=entry.get('package_quantity')
                punit=entry.get('package_unit')
                if quantity in ('',None):
                    if punit not in ('',None):
                        raise ValueError(f'{ident}: Enter a package quantity.')
                    continue
                if isinstance(quantity,bool):
                    raise ValueError(f'{ident}: Invalid package quantity.')
                try:
                    size=Decimal(str(quantity))
                except Exception:
                    raise ValueError(f'{ident}: Package quantity must be numeric.')
                if (
                    not size.is_finite() or size<=0
                    or size>1000000 or punit not in units
                ):
                    raise ValueError(f'{ident}: Check the package size and select its unit.')
                packages.append((ident,float(size),punit))

            db.executemany(
                'INSERT INTO prices VALUES(?,?,?) '
                'ON CONFLICT(id) DO UPDATE SET '
                'price=excluded.price,unit=excluded.unit',rows
            )
            db.executemany(
                'DELETE FROM price_packages WHERE id=?',
                [(ident,) for ident,_,_ in rows]
            )
            db.executemany(
                'INSERT INTO price_packages VALUES(?,?,?)',
                packages
            )


    def set_budget(self,start,value):
        dates(start)
        if isinstance(value,bool):
            raise ValueError('Invalid budget.')
        try:
            amount=Decimal(str(value))
        except Exception:
            raise ValueError('Invalid budget.')
        if (not amount.is_finite() or amount<0 or
            amount>100000 or amount.as_tuple().exponent < -2):
            raise ValueError('Invalid budget.')
        with self.connect() as db:
            if not db.execute(
                'SELECT 1 FROM plans WHERE start=?',(start,)
            ).fetchone():
                raise ValueError('Save a menu before setting its budget.')
            db.execute(
                'INSERT INTO cycle_budgets VALUES(?,?) '
                'ON CONFLICT(start) DO UPDATE SET amount=excluded.amount',
                (start,float(amount))
            )

    def meals(self,db): return [json.loads(r[0]) for r in db.execute('SELECT data FROM meals ORDER BY date')]
    def confirmed_dates(self,db):
        return {
            value
            for row in db.execute('SELECT start FROM confirmed_plans')
            for value in dates(row[0])
        }

    def confirmed_meals(self,db):
        confirmed=self.confirmed_dates(db)
        return [m for m in self.meals(db) if m['date'] in confirmed]

    def confirm_plan(self,start,confirmed=True):
        calendar=dates(start)
        if type(confirmed) is not bool:
            raise ValueError('Invalid confirmation status.')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute(
                'SELECT 1 FROM plans WHERE start=?',(start,)
            ).fetchone():
                raise ValueError('Generate a menu first.')

            if confirmed:
                meals=[m for m in self.meals(db) if m['date'] in calendar]
                if len(meals)!=14:
                    raise ValueError('Menu is incomplete.')
                db.execute(
                    'INSERT OR IGNORE INTO confirmed_plans VALUES(?,?)',
                    (start,now())
                )
            else:
                db.execute(
                    'DELETE FROM confirmed_plans WHERE start=?',(start,)
                )

    def settings(self,db): return {r[0]:json.loads(r[1]) for r in db.execute('SELECT * FROM settings')}
    def revision(self,db,start,kind):
        if not db.execute(
            'SELECT 1 FROM confirmed_plans WHERE start=?',(start,)
        ).fetchone():
            return
        calendar=dates(start)
        meals=[m for m in self.meals(db) if m['date'] in calendar]
        db.execute('INSERT INTO revisions(start,kind,created,data) VALUES(?,?,?,?)',(start,kind,now(),dump(meals)))
    def save_meal(self,db,meal,recipes):
        meal=meal.copy()
        meal['snapshot']=recipes.get(meal.get('recipe_id'))
        meal['updated']=now()
        db.execute('INSERT INTO meals VALUES(?,?) ON CONFLICT(date) DO UPDATE SET data=excluded.data',(meal['date'],dump(meal)))
    def state(self,start=None):
        with self.connect() as db:
            recipes=self.recipes(db); settings=self.settings(db)
            plans=[dict(r) for r in db.execute(
                'SELECT p.start,p.created,p.updated,'
                'c.confirmed_at FROM plans p '
                'LEFT JOIN confirmed_plans c ON p.start=c.start '
                'ORDER BY p.start DESC'
            )]
            if start: dates(start)
            elif plans: start=plans[0]['start']
            meals=[m for m in self.meals(db) if start and m['date'] in dates(start)]
            row=db.execute('SELECT groceries FROM plans WHERE start=?',(start,)).fetchone() if start else None
            edits=json.loads(row[0]) if row else {'additions':[],'overrides':{},'excluded':[],'checked':[]}
            groceries=aggregate(meals,recipes,settings['season'])
            prices=self.price_entries(db)
            from .ingredients import canonical
            import re
            for item in groceries:
                alternatives=re.split(
                    r'\\s+or\\s+',item['name'],flags=re.I
                )
                if len(alternatives)>1:
                    item['estimated_cost']=None
                    options=[]
                    for name in alternatives:
                        ident=canonical(name)
                        price=prices.get(ident)
                        options.append(dict(
                            name=name.strip(),
                            estimated_cost=self.estimate(item,price),
                            unit_price=price['price'] if price else None,
                            unit=price['unit'] if price else None
                        ))
                    item['alternative_estimates']=options
                else:
                    item['estimated_cost']=self.estimate(
                        item,prices.get(item['id'])
                    )
            budget_row=db.execute(
                'SELECT amount FROM cycle_budgets WHERE start=?',
                (start,)
            ).fetchone() if start else None
            budget=budget_row[0] if budget_row else 300.0
            for item in groceries:
                item['excluded']=item['id'] in edits['excluded']
                item['checked']=item['id'] in edits['checked']
                if item['id'] in edits['overrides']: item['quantity']=edits['overrides'][item['id']]
            groceries.extend(edits['additions'])
            subtotal=Decimal('0')
            missing=0
            for item in groceries:
                if item.get('excluded'):
                    continue
                if item['id'] in edits['overrides']:
                    item['estimated_cost']=None
                cost=item.get('estimated_cost')
                if cost is None:
                    missing+=1
                else:
                    subtotal+=Decimal(str(cost))
            # Final grocery subtotal reconciliation.
            # Run after shopping-list edits are applied.
            subtotal=Decimal('0')
            missing=0
            for item in groceries:
                if item.get('excluded'):
                    continue

                ident=item.get('id','')

                if (
                    ident.startswith('manual:')
                    or ident in edits['overrides']
                    or item.get('alternative_estimates')
                ):
                    cost=None
                else:
                    cost=self.estimate(
                        item,prices.get(ident)
                    )

                # Manual additions are also stored in grocery_edits.
                # Never add calculated fields to those saved dictionaries.
                if not ident.startswith('manual:'):
                    item['estimated_cost']=cost

                if cost is None:
                    missing+=1
                else:
                    subtotal+=Decimal(str(cost))

            # Calculate FULL PURCHASE costs for the shopping list.
            # Store.estimate() remains a recipe-portion calculation.
            from .ingredients import canonical, UNITS
            from decimal import ROUND_CEILING
            import re

            measures={
                'count':('count',1),'dozen':('count',12),
                'cups':('volume',48),'tbsp':('volume',3),
                'tsp':('volume',1),'gallons':('volume',768),
                'lbs':('weight',16),'oz':('weight',1),
                'g':('metric_weight',1),'kg':('metric_weight',1000),
                'ml':('metric_volume',1),'l':('metric_volume',1000),
                'cans':('cans',1),'boxes':('boxes',1),
                'bags':('bags',1),'packs':('packs',1),
                'loaves':('loaves',1),'sticks':('sticks',1)
            }
            packages={
                'count','dozen','gallons','cans','boxes',
                'bags','packs','loaves','sticks'
            }
            spices={
                'salt','pepper','white pepper','cinnamon',
                'nutmeg','paprika','chili powder','garlic powder',
                'onion powder','oregano','thyme','rosemary',
                'parsley','cumin','basil','italian seasoning',
                'seasoning salt','cayenne pepper','ground ginger'
            }

            def purchase(item,price,override=None,spice=False):
                if not price:
                    return None
                from decimal import ROUND_CEILING

                conversions={
                    'count':('count',1),
                    'dozen':('count',12),
                    'cups':('volume',48),
                    'tbsp':('volume',3),
                    'tsp':('volume',1),
                    'gallons':('volume',768),
                    'lbs':('weight',16),
                    'oz':('weight',1),
                    'g':('weight',1/28.349523125),
                    'kg':('weight',1000/28.349523125),
                    'ml':('volume',1/4.92892159375),
                    'l':('volume',1000/4.92892159375),
                    'cans':('cans',1),
                    'boxes':('boxes',1),
                    'bags':('bags',1),
                    'packs':('packs',1),
                    'loaves':('loaves',1),
                    'sticks':('sticks',1)
                }
                packaged={
                    'count','dozen','gallons','cans',
                    'boxes','bags','packs','loaves','sticks'
                }
                def normalized(q,unit):
                    entry=conversions.get(unit)
                    if entry is None:
                        return None
                    return (
                        entry[0],
                        Decimal(str(q))*Decimal(str(entry[1]))
                    )

                requested={}
                if override is not None:
                    matched=re.fullmatch(
                        r'([0-9]+(?:\.[0-9]+)?)\s+([A-Za-z]+)',
                        str(override).strip()
                    )
                    if not matched:
                        return None
                    label=UNITS.get(
                        matched.group(2).casefold(),
                        matched.group(2).casefold()
                    )
                    entry=normalized(matched.group(1),label)
                    if entry is None:
                        return None
                    requested[entry[0]]=entry[1]
                else:
                    for family,raw in (
                        item.get('components') or {}
                    ).items():
                        q=Decimal(str(raw))
                        if family=='metric_weight':
                            family='weight'
                            q=q/Decimal('28.349523125')
                        elif family=='metric_volume':
                            family='volume'
                            q=q/Decimal('4.92892159375')
                        requested[family]=(
                            requested.get(family,Decimal('0'))+q
                        )

                # Milk can be measured by weight or volume.
                # Approximately 1.03 grams per milliliter.
                if (
                    canonical(item.get('name',''))=='milk'
                    and 'weight' in requested
                ):
                    weight=requested.pop('weight')
                    grams=weight*Decimal('28.349523125')
                    milliliters=grams/Decimal('1.03')
                    teaspoons=milliliters/Decimal(
                        '4.92892159375'
                    )
                    requested['volume']=(
                        requested.get('volume',Decimal('0'))
                        +teaspoons
                    )

                if len(requested)>1:
                    # Volume + weight cannot be converted
                    # without an ingredient-specific density.
                    return None

                target=conversions.get(price['unit'])
                if target is None:
                    return None

                unitprice=Decimal(str(price['price']))
                q=price.get('package_quantity')
                u=price.get('package_unit')
                capacity=normalized(q,u) if q is not None and u else None

                if capacity:
                    if target[0]==capacity[0]:
                        fullprice=(
                            capacity[1]/Decimal(str(target[1]))
                            *unitprice
                        )
                    elif price['unit'] in packaged:
                        fullprice=unitprice
                    else:
                        return None
                else:
                    fullprice=unitprice

                if not requested:
                    pieces=Decimal('1')
                else:
                    family,amount=next(iter(requested.items()))
                    if amount<=0 or not amount.is_finite():
                        return None

                    if capacity and family==capacity[0]:
                        pieces=(amount/capacity[1]).to_integral_value(
                            rounding=ROUND_CEILING
                        )
                    elif capacity and price['unit'] in packaged:
                        # Measurement incompatible with package size:
                        # one container is a minimum estimate.
                        pieces=Decimal('1')
                    elif not capacity and family==target[0]:
                        pieces=(
                            amount/Decimal(str(target[1]))
                        ).to_integral_value(rounding=ROUND_CEILING)
                    elif price['unit'] in packaged:
                        # Exact size not yet stored.
                        pieces=Decimal('1')
                    else:
                        return None

                if pieces<1:
                    pieces=Decimal('1')
                return float((pieces*fullprice).quantize(
                    Decimal('0.01'),rounding=ROUND_HALF_UP
                ))

            # RODGERS_AUTO_PACKAGE_FALLBACK_20261125
            # Original calculator always gets first chance.
            _rodgers_original_purchase=purchase

            def purchase(item,price,override=None,spice=False):
                result=_rodgers_original_purchase(
                    item,price,override,spice
                )

                if not price or override is not None:
                    return result

                raw=item.get('components') or {}

                # The original calculator already defaults an
                # ingredient with no quantity to one purchase unit.
                if not raw:
                    return result

                try:
                    amounts={
                        family:Decimal(str(value))
                        for family,value in raw.items()
                    }
                    if any(
                        not value.is_finite() or value<=0
                        for value in amounts.values()
                    ):
                        return result
                except (ValueError,TypeError,ArithmeticError):
                    return result

                from decimal import ROUND_CEILING,ROUND_HALF_UP

                package_units={
                    'boxes','bags','cans','packs','loaves'
                }

                saved_unit=price.get('unit')
                unit_price=Decimal(str(price['price']))

                def explicit_packages(family,amount):
                    # 3 boxes must cost 3 boxes, even when
                    # package capacity is stored in ounces.
                    if (
                        family==saved_unit
                        and family in package_units
                    ):
                        count=amount.to_integral_value(
                            rounding=ROUND_CEILING
                        )
                        return float(
                            (count*unit_price).quantize(
                                Decimal('0.01'),
                                rounding=ROUND_HALF_UP
                            )
                        )
                    return None

                if len(amounts)==1:
                    family,amount=next(iter(amounts.items()))

                    direct=explicit_packages(family,amount)
                    if direct is not None:
                        return direct

                    if result is not None:
                        return result

                    # The ingredient has a saved price, but its
                    # amount cannot convert to the package size.
                    # Use one purchase unit as a minimum estimate.
                    blank=dict(item,components={})
                    return _rodgers_original_purchase(
                        blank,price,None,spice
                    )

                if result is not None:
                    return result

                # Butter: one stick = 8 tbsp = 24 tsp.
                name=canonical(item.get('name',''))

                if (
                    name in (
                        'butter','salted butter','unsalted butter'
                    )
                    and 'sticks' in amounts
                ):
                    sticks=amounts.pop('sticks')

                    amounts['volume']=(
                        amounts.get('volume',Decimal('0'))
                        +sticks*Decimal('24')
                    )

                    if len(amounts)==1:
                        combined=dict(
                            item,
                            components={
                                'volume':float(amounts['volume'])
                            }
                        )

                        cost=_rodgers_original_purchase(
                            combined,price,None,spice
                        )

                        if cost is not None:
                            return cost

                # Mixed measurements that cannot safely convert:
                # calculate each group separately and add them.
                # Example: 4 cups plus 1 box of rice may require
                # 2 boxes when cup-to-package conversion is unknown.
                costs=[]

                for family,amount in amounts.items():
                    cost=explicit_packages(family,amount)

                    if cost is None:
                        single=dict(
                            item,
                            components={family:float(amount)}
                        )

                        cost=_rodgers_original_purchase(
                            single,price,None,spice
                        )

                    if cost is None:
                        blank=dict(item,components={})

                        cost=_rodgers_original_purchase(
                            blank,price,None,spice
                        )

                    if cost is None:
                        return None

                    costs.append(Decimal(str(cost)))

                return float(
                    sum(costs).quantize(
                        Decimal('0.01'),
                        rounding=ROUND_HALF_UP
                    )
                )



            subtotal=Decimal('0')
            missing=0
            for item in groceries:
                if item.get('excluded'):
                    continue
                ident=item.get('id','')
                if ident.startswith('manual:'):
                    missing+=1
                    continue

                options=re.split(
                    r'\s+or\s+',item.get('name',''),flags=re.I
                )
                if len(options)>1:
                    estimates=[]
                    for option in options:
                        price=prices.get(canonical(option))
                        cost=purchase(item,price)
                        if cost is None and price and not item.get('components'):
                            # One purchase unit is the conservative baseline.
                            cost=float(price['price'])
                        estimates.append(dict(
                            name=option.strip(),
                            estimated_cost=cost,
                            unit_price=price['price'] if price else None,
                            unit=price['unit'] if price else None
                        ))
                    item['alternative_estimates']=estimates
                    if all(
                        x['estimated_cost'] is not None for x in estimates
                    ):
                        chosen=max(estimates,key=lambda x:x['estimated_cost'])
                        cost=chosen['estimated_cost']
                        item['budget_choice']=chosen['name']
                    else:
                        cost=None
                    item['estimated_cost']=cost
                else:
                    item.pop('alternative_estimates',None)
                    item.pop('budget_choice',None)
                    price=prices.get(ident)
                    used_base_price=False
                    if price is None and '|' in ident:
                        base=ident.split('|',1)[0]
                        price=prices.get(base)
                        used_base_price=price is not None
                    spice=canonical(item.get('name','')) in spices
                    cost=purchase(
                        item,price,edits['overrides'].get(ident),spice
                    )
                    item['estimated_cost']=cost
                    if used_base_price and item.get('estimated_cost') is not None:
                        item['price_fallback_note']=(
                            'Estimated using the saved base-product price; '
                            'the flavored variety may cost differently.'
                        )
                    if cost is not None and price:
                        if spice and price['unit'] in packages:
                            item['cost_assumption']='One full spice container'
                        elif price['unit'] in packages:
                            item['cost_assumption']='Budgeted in full '+price['unit']

                # Present the automatic purchase amount in the
                # shopping list, without editing the actual recipe.
                if (
                    cost is not None
                    and len(options)==1
                    and price
                    and ident not in edits['overrides']
                    and not item.get('components')
                    and 'amount not specified' in
                        str(item.get('quantity',''))
                ):
                    unit=price['unit']
                    singular={
                        'count':'item',
                        'dozen':'dozen',
                        'gallons':'gallon',
                        'cans':'can',
                        'boxes':'box',
                        'bags':'bag',
                        'packs':'pack',
                        'loaves':'loaf',
                        'sticks':'stick',
                        'lbs':'lb',
                        'oz':'oz',
                        'kg':'kg',
                        'g':'g',
                        'l':'liter',
                        'ml':'ml'
                    }
                    if unit in singular:
                        item['quantity']='1 '+singular[unit]
                        item['cost_assumption']=(
                            'Minimum purchase assumed: 1 '+
                            singular[unit]
                        )

                if cost is None:
                    missing+=1
                else:
                    subtotal+=Decimal(str(cost))

            # SAUSAGE_BUDGET_FALLBACK_V2
            # Only handle sausage items STILL unpriced after all
            # normal calculations and exact/base-price fallbacks.
            from decimal import Decimal as _SausageDecimal
            from decimal import ROUND_HALF_UP as _SausageRound

            _sausage_sources=[]

            for _key in ('sausage links','sausage','ground sausage'):
                _entry=prices.get(_key)

                if (
                    not _entry
                    or _entry.get('unit')
                    not in ('count','packs','lbs')
                ):
                    continue

                try:
                    _value=_SausageDecimal(str(_entry['price']))
                except (ValueError,ArithmeticError,TypeError):
                    continue

                if _value.is_finite() and _value>=0:
                    _sausage_sources.append((_value,_key))

            if _sausage_sources:
                _value,_source=max(
                    _sausage_sources,
                    key=lambda entry:entry[0]
                )
                _whole_cost=float(_value.quantize(
                    _SausageDecimal('0.01'),
                    rounding=_SausageRound
                ))

                for _item in groceries:
                    _ident=str(_item.get('id',''))
                    _base=_ident.split('|',1)[0]

                    if _base not in ('sausage','ground sausage'):
                        continue

                    if (
                        _item.get('excluded')
                        or _item.get('estimated_cost') is not None
                    ):
                        continue

                    # Never replace an exact or base-product price
                    # merely because a unit conversion failed.
                    if prices.get(_ident) or prices.get(_base):
                        continue

                    _item['estimated_cost']=_whole_cost
                    _item['cost_assumption']=(
                        'Temporary estimate using saved '+
                        _source+
                        ' price, not the exact ground sausage price'
                    )
                    _item['price_fallback_note']=(
                        _item['cost_assumption']
                    )

                    subtotal+=_SausageDecimal(str(_whole_cost))
                    missing-=1
            return dict(recipes=list(recipes.values()),settings=settings,plans=plans,start=start,meals=meals,groceries=groceries,grocery_edits=edits,saved=bool(row),confirmed=any(
                p['start']==start and p['confirmed_at'] for p in plans
            ),catalog=self.catalog(recipes),prices=prices,cycle_budget=budget,priced_subtotal=float(subtotal),unestimated_items=missing)
    def bulk_update_ingredients(self,data):
        if not isinstance(data,dict):
            raise ValueError('Invalid bulk recipe request.')

        changes=data.get('recipes')
        if not isinstance(changes,list) or not 1<=len(changes)<=100:
            raise ValueError('Select recipes to update.')

        seen=set()
        prepared=[]

        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            existing=self.recipes(db)

            # Validate ALL changes before making ANY database update.
            for change in changes:
                if not isinstance(change,dict):
                    raise ValueError('Invalid recipe change.')

                ident=change.get('id')
                text=change.get('ingredient_text')
                expected=change.get('expected_text')

                if (
                    type(ident) is not int
                    or ident in seen
                    or ident not in existing
                ):
                    raise ValueError('Invalid or duplicate recipe ID.')

                seen.add(ident)
                original=existing[ident]

                if original.get('archived'):
                    raise ValueError(
                        'Archived recipes cannot be bulk edited.'
                    )

                if (
                    not isinstance(expected,str)
                    or expected!=original['ingredient_text']
                ):
                    raise ValueError(
                        'A recipe changed since this editor opened. '
                        'Refresh before saving.'
                    )

                if (
                    not isinstance(text,str)
                    or not text.strip()
                    or len(text)>30000
                ):
                    raise ValueError(
                        'Recipe ingredients must not be empty '
                        'or exceed 30,000 characters.'
                    )

                ingredients=parse_text(text)
                if not ingredients:
                    raise ValueError('Add at least one ingredient.')

                updated=dict(original)
                updated['ingredient_text']=text
                updated['ingredients']=ingredients
                updated['updated']=now()
                prepared.append((ident,updated))

            for ident,recipe in prepared:
                db.execute(
                    'UPDATE recipes SET data=? WHERE id=?',
                    (dump(recipe),ident)
                )

        return {'updated':len(prepared)}

    def save_recipe(self,data):
        title=data.get('title','').strip()
        if not title or len(title)>200: raise ValueError('Recipe title must be 1–200 characters.')
        ingredients=parse_text(data.get('ingredient_text',''))
        if not ingredients: raise ValueError('Add at least one ingredient.')
        if data.get('cost') not in ['budget','moderate','higher']: raise ValueError('Select a valid cost category.')
        instructions=data.get('instructions','')
        if not isinstance(instructions,str) or len(instructions)>30000: raise ValueError('Instructions are too long.')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            recipes=self.recipes(db); ident=data.get('id')
            if ident is not None and ident not in recipes: raise ValueError('Recipe not found.')
            ident=ident if ident is not None else max(recipes.keys(),default=0)+1
            old=recipes.get(ident,{})
            recipe=dict(id=ident,title=title,ingredient_text=data['ingredient_text'],ingredients=ingredients,instructions=instructions,
                        taco=bool(data.get('taco')),crockpot=bool(data.get('crockpot')),weekend=bool(data.get('weekend')),
                        cost=data['cost'],archived=old.get('archived',False),created=old.get('created',now()),updated=now(),review=old.get('review',''))
            db.execute('INSERT INTO recipes VALUES(?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data',(ident,dump(recipe)))
            return recipe
    def archive(self,ident):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            recipe=self.recipes(db).get(ident)
            if not recipe: raise ValueError('Recipe not found.')
            recipe.update(archived=True,updated=now())
            db.execute('UPDATE recipes SET data=? WHERE id=?',(dump(recipe),ident))
    def plan(self,start,replace=False,seed=None,budget=None,required=None):
        calendar=dates(start)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM plans WHERE start=?',(start,)).fetchone() and not replace: return
            recipes=self.recipes(db); history=self.meals(db)
            existing={m['date']:m for m in history if m['date'] in calendar}
            if replace and set(calendar) & self.confirmed_dates(db):
                raise ValueError(
                    'This menu overlaps confirmed dinners. '
                    'Unconfirm the affected menu before regenerating.'
                )

            rotation_history=self.confirmed_meals(db)
            if replace:
                # Snapshot every affected saved menu before intentional shared-date replacement.
                for row in db.execute('SELECT start FROM plans').fetchall():
                    if set(dates(row[0])) & set(calendar): self.revision(db,row[0],'before regeneration')
            if budget is not None:
                if isinstance(budget,bool): raise ValueError('Invalid budget.')
                amount=Decimal(str(budget))
                if (not amount.is_finite() or amount<=0 or amount>100000 or amount.as_tuple().exponent < -2):
                    raise ValueError('Budget must be a positive dollar amount.')
                db.execute('INSERT INTO cycle_budgets(start,amount) VALUES(?,?) '
                           'ON CONFLICT(start) DO UPDATE SET amount=excluded.amount',
                           (start,float(amount)))

            from .engine import reserve_required, eat_out, day
            def day_override(d):
                return eat_out(d) or day(d).weekday()==5
            fixed = reserve_required(
                start, list(recipes.values()),
                {
                    d:m for d,m in existing.items()
                    if m.get('manual') and (
                        m.get('special') in ('Eat Out','Fend for Yourself')
                        or day_override(d)
                    )
                } if replace else existing,
                [] if required is None else required, history
            )
            result=generate(start,list(recipes.values()),rotation_history,fixed,seed,strict_rotation=True)
            from .budget_optimizer import optimize_menu # RODGERS_BUDGET_FIRST_20261125
            optimizer_history=rotation_history+[
                m for m in history if m['date'] in calendar
                and m['date'] not in self.confirmed_dates(db)
            ]
            result=optimize_menu(db,start,result,list(recipes.values()),optimizer_history,fixed,replace,seed,strict_rotation=True)
            from .engine import rotation_violations
            if rotation_violations(result,rotation_history,fixed):
                raise ValueError('Cannot satisfy the 21-day meal rotation. Your saved menu is unchanged.')
            if not set(required or []).issubset({m.get('recipe_id') for m in result}):
                raise ValueError('Unable to retain every selected meal. Your saved menu is unchanged.')
            for meal in result:
                if not replace and meal['date'] in existing: continue
                self.save_meal(db,meal,recipes)
            previous_row=db.execute(
                'SELECT groceries FROM plans WHERE start=?',
                (start,)
            ).fetchone()
            previous=json.loads(previous_row[0]) if previous_row and replace else {}
            edits=dump({
                'additions':[],
                'overrides':{},
                'excluded':previous.get('excluded',[]),
                'checked':[]
            })
            db.execute('INSERT INTO plans VALUES(?,?,?,?) ON CONFLICT(start) DO UPDATE SET updated=excluded.updated,groceries=excluded.groceries',(start,now(),now(),edits))
            db.execute('UPDATE plans SET updated=? WHERE start<=? AND date(start,"+13 days")>=?',(now(),calendar[-1],start))
            self.revision(db,start,'generated' if not replace else 'regenerated')
    def change_meal(self,start,value,recipe_id=None,special=None):
        if value not in dates(start): raise ValueError('Date is outside this menu.')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM plans WHERE start=?',(start,)).fetchone(): raise ValueError('Generate or open a saved menu first.')
            recipes=self.recipes(db)
            if value in self.confirmed_dates(db):
                raise ValueError(
                    'Unconfirm the affected menu before changing its dinners.'
                )
            meal=dict(date=value,recipe_id=recipe_id,special=special,manual=True)
            validate(meal,recipes)
            affected=[r[0] for r in db.execute('SELECT start FROM plans') if value in dates(r[0])]
            for menu in affected: self.revision(db,menu,'before dinner change')
            self.save_meal(db,meal,recipes)
            for menu in affected:
                db.execute('UPDATE plans SET updated=? WHERE start=?',(now(),menu))
                self.revision(db,menu,'dinner changed')
    def grocery(self,start,edits):
        dates(start)
        if not isinstance(edits,dict) or set(edits)!={'additions','overrides','excluded','checked'}: raise ValueError('Invalid grocery edits.')
        if any(not isinstance(edits[k],list) for k in ['additions','excluded','checked']) or not isinstance(edits['overrides'],dict): raise ValueError('Invalid grocery edit format.')
        if len(dump(edits))>50000: raise ValueError('Shopping list is too large.')
        for item in edits['additions']:
            if not isinstance(item,dict) or not isinstance(item.get('name'),str) or not item['name'].strip() or not isinstance(item.get('quantity'),str) or not str(item.get('id','')).startswith('manual:'):
                raise ValueError('Invalid extra grocery item.')
            item['category']='Other'
        if any(not isinstance(v,str) for v in list(edits['overrides'].values())+edits['checked']+edits['excluded']): raise ValueError('Invalid grocery edit value.')
        with self.connect() as db:
            if not db.execute('UPDATE plans SET groceries=?,updated=? WHERE start=?',(dump(edits),now(),start)).rowcount: raise ValueError('Menu not found.')
    def season(self,season):
        if season not in ['summer','winter']: raise ValueError('Choose Summer or Winter.')
        with self.connect() as db: db.execute('UPDATE settings SET value=? WHERE key="season"',(dump(season),))
    def history(self):
        with self.connect() as db:
            return dict(confirmed_meals=self.confirmed_meals(db),meals=self.meals(db),revisions=[dict(r,data=json.loads(r['data'])) for r in db.execute('SELECT * FROM revisions ORDER BY id DESC')])
    def backup(self,target):
        # sqlite backup API includes committed WAL contents, unlike copying a live db file.
        with self.connect() as source, sqlite3.connect(target) as dest: source.backup(dest)
        with sqlite3.connect(target) as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise RuntimeError('Backup verification failed.')
