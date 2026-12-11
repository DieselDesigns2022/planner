"""Lossless ingredient parsing and conservative grocery aggregation."""
import re
from fractions import Fraction

CATEGORIES = ['Meat & Poultry', 'Dairy & Eggs', 'Bread, Pasta & Grains',
              'Canned & Packaged Foods', 'Produce & Fresh Herbs', 'Frozen Foods',
              'Sauces, Oils & Seasonings', 'Other']
FRACTIONS = {'½': '1/2', '¼': '1/4', '¾': '3/4', '⅓': '1/3', '⅔': '2/3', '⅛': '1/8', '⅜': '3/8', '⅝': '5/8', '⅞': '7/8'}
UNITS = {'lb':'lbs','lbs':'lbs','pound':'lbs','pounds':'lbs','oz':'oz','ounce':'oz','ounces':'oz',
         'cup':'cups','cups':'cups','tbsp':'tbsp','tablespoon':'tbsp','tablespoons':'tbsp',
         'tsp':'tsp','teaspoon':'tsp','teaspoons':'tsp','can':'cans','cans':'cans',
         'box':'boxes','boxes':'boxes','bag':'bags','bags':'bags','pack':'packs','packs':'packs',
         'loaf':'loaves','loaves':'loaves','ct':'count',
         'g':'g','gram':'g','grams':'g',
         'kg':'kg','kilogram':'kg','kilograms':'kg',
         'ml':'ml','milliliter':'ml','milliliters':'ml',
         'l':'l','liter':'l','liters':'l'}
# Only exact, known equivalents. Never infer cheese, meat-cut or package equivalence.
ALIASES = {'canned corn':'corn', 'boxed macaroni & cheese':'macaroni & cheese'}


# Shared ingredient parser used by all recipes.
# Store quantities, product identities and notes separately.

UNITS.update({
    'g':'g','gram':'g','grams':'g',
    'kg':'kg','kilogram':'kg','kilograms':'kg',
    'ml':'ml','milliliter':'ml','milliliters':'ml',
    'l':'l','liter':'l','liters':'l','gal':'gallons','gallon':'gallons','gallons':'gallons',
    'stick':'sticks','sticks':'sticks',
    'piece':'count','pieces':'count',
    'each':'count'
})

NUMBER = (
    r'(?:\d[\d,]*(?:\.\d+)?'
    r'(?:\s+\d+/\d+|\s*[½¼¾⅓⅔⅛⅜⅝⅞])?'
    r'|\d+/\d+|[½¼¾⅓⅔⅛⅜⅝⅞])'
)

def amount(value):
    text=value.strip().replace(',','')
    for glyph,fraction in FRACTIONS.items():
        text=re.sub(r'(\d)'+glyph,r'\1 '+fraction,text)
        text=text.replace(glyph,fraction)
    return float(sum(
        (Fraction(part) for part in text.split()),
        Fraction()
    ))


# Rodgers Family ingredient equivalents.
# Preserve original quantities and recipe wording.
ALIASES.update({
    'garlic, minced':'minced garlic',
    'minced garlic':'minced garlic',
    'jumbo baking potatoes':'potatoes',
    'baking potatoes':'potatoes',
    'potatoes':'potatoes',
    'smooth bbq sauce':'bbq sauce',
    'bbq sauce':'bbq sauce',
    'minute rice':'white rice',
    'white rice':'white rice'
})

def canonical(name):
    key=re.sub(r'\s+',' ',name.casefold().strip())

    # Handle legacy price names containing quantities.
    unit_pattern='|'.join(
        re.escape(x) for x in sorted(UNITS,key=len,reverse=True)
    )
    key=re.sub(
        r'^'+NUMBER+r'\s*(?:'+unit_pattern+r')\b\s+',
        '',key,flags=re.I
    )
    key=re.sub(
        r'^'+NUMBER+r'\s+'
        r'(?:extra[- ]large|large|medium|small|jumbo)\s+'
        r'(eggs?)$',
        r'\1',key
    )

    # Known equivalent grocery products.
    key=re.sub(
        r'^(?:extra[- ]large|large|medium|small|jumbo)\s+eggs?$',
        'eggs',key
    )
    if key in ('melted butter','softened butter'):
        key='butter'
    if key in ('milk','whole milk'):
        key='milk'
    if key=='vanilla':
        key='vanilla extract'

    # Black pepper and ordinary pepper share one grocery identity.
    if key in (
        'black pepper',
        'ground black pepper',
        'freshly ground black pepper',
        'ground pepper',
        'freshly ground pepper',
        'cracked black pepper'
    ):
        key='pepper'

    return ALIASES.get(key,key)

def _rodgers_original_parse_line(line):
    original=line.strip()
    if not original:
        raise ValueError('Ingredient name required.')

    parts=re.split(r'\s+[—–-]\s+',original,maxsplit=1)
    name=parts[0].strip()
    detail=parts[1].strip() if len(parts)>1 else ''

    quantity=None
    unit=None
    notes=[]

    # Parentheses contain preparation/option information,
    # not a separate grocery product.
    parenthetical=re.findall(r'\([^()]*\)',name)
    for value in parenthetical:
        notes.append(value[1:-1].strip())
    name=re.sub(r'\s*\([^()]*\)','',name).strip()

    # Example: 656 g flour, 1lb pasta, 4 1/2 cups milk.
    match=re.match(
        r'^('+NUMBER+r')\s*([A-Za-z]+)\b\s*(.*)$',
        name
    )
    if (
        match and
        match.group(2).casefold() in UNITS and
        match.group(3).strip()
    ):
        quantity=amount(match.group(1))
        unit=UNITS[match.group(2).casefold()]
        name=match.group(3).strip()

    else:
        # Example: 15 large eggs.
        match=re.match(
            r'^('+NUMBER+r')\s+'
            r'(?:(extra[- ]large|large|medium|small|jumbo)\s+)?'
            r'(eggs?)$',
            name,re.I
        )
        if match:
            quantity=amount(match.group(1))
            unit='count'
            name=match.group(3)
            if match.group(2):
                notes.append(match.group(2))

        else:
            # Example: 2 large cans tomato sauce.
            match=re.match(
                r'^('+NUMBER+r')\s+'
                r'(large|medium|small)\s+'
                r'([A-Za-z]+)\s+(.+)$',
                name,re.I
            )
            if (
                match and
                match.group(3).casefold() in UNITS
            ):
                quantity=amount(match.group(1))
                unit=UNITS[match.group(3).casefold()]
                name=match.group(4).strip()
                notes.append(match.group(2))

    # Original supported format: Flour — 2 cups.
    if detail:
        match=re.fullmatch(
            r'('+NUMBER+r')\s*'
            r'(?:([A-Za-z]+)\b)?'
            r'(?:\s*,\s*(.*))?',
            detail
        )
        if (
            match and
            (not match.group(2) or
             match.group(2).casefold() in UNITS)
        ):
            quantity=amount(match.group(1))
            unit=UNITS.get(
                (match.group(2) or '').casefold(),'count'
            )
            if match.group(3):
                notes.append(match.group(3))
        else:
            notes.append(detail)

    # Preparation descriptions do not change the item
    # being purchased.
    if re.fullmatch(
        r'(?:melted|softened) butter',name,re.I
    ):
        notes.append(name.split()[0])
        name='Butter'

    name=name.strip(' ,;')
    if not name:
        raise ValueError('Ingredient name required.')

    note='; '.join(x for x in notes if x)
    options=(
        re.split(r'\s+or\s+',name,flags=re.I)
        if re.search(r'\s+or\s+',name,re.I)
        else []
    )

    return dict(
        name=name,
        quantity=quantity,
        unit=unit,
        note=note,
        display_text=original,
        optional=False,
        alternatives=options,
        condition=(
            'halloween'
            if canonical(name)=='sour cream'
            and 'halloween only' in note.casefold()
            else None
        )
    )

def parse_text(text):
    if not isinstance(text,str) or len(text)>30000:
        raise ValueError(
            'Ingredients must be text under 30,000 characters.'
        )

    lines=[]

    for raw in text.splitlines():
        line=raw.strip().lstrip('•* ').strip()
        if not line:
            continue

        # Continue an unfinished parenthetical note.
        # Also catch standalone recipe comments.
        if lines and (
            line.startswith('(')
            or re.match(
                r'^\d+%\s+(?:works?|can|if)\b',
                line,re.I
            )
            or lines[-1].count('(')>lines[-1].count(')')
        ):
            lines[-1]+=' '+line
            continue

        # Notes must never become shopping products.
        if re.fullmatch(r'\([^)]*\)',line):
            if lines:
                lines[-1]+=' '+line
            continue

        lines.append(line)

    result=[]

    for line in lines:
        if (
            re.match(r'^\d+%\s+\w+',line)
            or re.fullmatch(r'\([^)]*\)',line)
        ):
            continue

        item=parse_line(line)

        # A combined seasoning is two grocery items.
        # Do not split real product names such as
        # macaroni & cheese.
        # Separate combined salt-and-pepper seasonings.
        # Supports black/ground/freshly ground pepper and
        # optional 'to taste' wording.
        #
        # Do not split unrelated products like
        # macaroni & cheese or peanut butter & jelly.
        cleaned=re.sub(
            r'\s*,?\s*to taste\s*$',
            '',
            item['name'],
            flags=re.I
        ).strip()

        seasoning=re.fullmatch(
            r'salt\s*(?:&|and)\s*'
            r'((?:(?:freshly ground|ground|cracked|black|white)'
            r'\s+)*pepper)',
            cleaned,
            flags=re.I
        )

        if seasoning:
            pepper_name=seasoning.group(1).strip()
            products=[
                'Salt',
                'White pepper'
                if 'white' in pepper_name.casefold().split()
                else 'Pepper'
            ]

            for product in products:
                separate=item.copy()
                separate['name']=product
                separate['alternatives']=[]

                notes=[
                    item.get('note','').strip()
                ]

                if re.search(
                    r'\bto taste\s*$',
                    item['name'],re.I
                ):
                    notes.append('to taste')

                # A combined amount must not be counted twice.
                if item.get('quantity') is not None:
                    notes.append(
                        'Shared amount; individual quantity unspecified'
                    )
                    separate['quantity']=None
                    separate['unit']=None

                separate['note']='; '.join(
                    n for n in notes if n
                )
                result.append(separate)
        else:
            result.append(item)

    return result


# Support "Milk 1/4 cup" as well as "Milk — 1/4 cup".
# Applies to every saved and future recipe.
def parse_line(line):
    original=line.strip()
    units='|'.join(
        re.escape(k)
        for k in sorted(UNITS,key=len,reverse=True)
    )
    match=re.fullmatch(
        r'(.+?)\s+('+NUMBER+r')\s*('+units+r')',
        original,
        flags=re.I
    )
    if match and not re.search(
        r'\s+[—–-]\s+',original
    ):
        name,quantity,unit=match.groups()
        item=_rodgers_original_parse_line(
            name+' — '+quantity+' '+unit
        )
        item['display_text']=original
        return item

    item=_rodgers_original_parse_line(line)
    if item.get('quantity') is None and item.get('note'):
        match=re.fullmatch(
            r'(.+?)\s*[-—–]\s*('+NUMBER+r')\s*([A-Za-z]+)',
            item['note'],flags=re.I
        )
        if match and match.group(3).casefold() in UNITS:
            item['quantity']=amount(match.group(2))
            item['unit']=UNITS[match.group(3).casefold()]
            item['note']=match.group(1).strip()
    return item


def category(name):
    n = canonical(name)
    if 'broth' in n: return CATEGORIES[6]
    if any(w in n for w in ['frozen', 'steak-ums']): return CATEGORIES[5]
    if any(w in n for w in ['soup','canned','beans','corn','peas','tomato sauce','hamburger helper','skillet dinner','doritos','crackers','dip mix','instant mashed','macaroni & cheese']): return CATEGORIES[3]
    if any(w in n for w in ['chicken breast','beef','pork','sausage','bacon','chuck roast']): return CATEGORIES[0]
    if any(w in n for w in ['cheese','milk','cream','butter','eggs','refrigerated']): return CATEGORIES[1]
    if any(w in n for w in ['fresh ','potato','carrot']): return CATEGORIES[4]
    if any(w in n for w in ['bread','noodle','rice','rolls','bun','tortilla','waffle','flour']): return CATEGORIES[2]
    if any(w in n for w in ['sauce','oil','salt','pepper','garlic','powder','thyme','parsley','oregano','vanilla','cinnamon','nutmeg','sugar','broth','seasoning','smoke','paprika']): return CATEGORIES[6]
    return CATEGORIES[7]

def fmt(q):
    return str(int(q)) if q == int(q) else f'{q:.4f}'.rstrip('0').rstrip('.')

def aggregate(meals, recipes, season='winter'):
    groups = {}
    for meal in meals:
        if not meal.get('recipe_id'): continue
        recipe = recipes.get(meal['recipe_id'], meal.get('snapshot', {}))
        for item in recipe.get('ingredients', []):
            name = canonical(item['name'])
            if name == 'eggs' and season == 'summer': continue
            if item.get('condition') == 'halloween' and meal['date'][5:] != '10-31': continue
            # Flavor descriptors identify a different product, not a preparation note.
            identity = name + ('|' + item['note'].casefold() if item.get('note') and any(w in item['note'].casefold() for w in ['flavored', 'flavoured']) else '')
            group = groups.setdefault(identity, dict(id=identity, name='Corn' if name == 'corn' else item['name'], category=category(name), amounts={}, unknown=False, details=set(), notes=set(), sources=[]))
            group['sources'].append({
                'date':meal['date'],
                'recipe':recipe.get('title','Saved dinner'),
                'ingredient':item['display_text']
            })
            q, unit = item.get('quantity'), item.get('unit')
            if q is not None:
                # Exact conversions within volume and weight families only.
                family, factor = {'cups':('volume',48), 'gallons':('volume',768), 'tbsp':('volume',3), 'tsp':('volume',1), 'lbs':('weight',16), 'oz':('weight',1),
                    'g':('metric_weight',1),
                    'kg':('metric_weight',1000),
                    'ml':('metric_volume',1),
                    'l':('metric_volume',1000)}.get(unit, (unit,1))
                group['amounts'][family] = group['amounts'].get(family,0) + q * factor
            elif item.get('note'):
                group['details'].add(item['note'])
            else:
                group['unknown'] = True
            if item.get('note') and q is not None: group['notes'].add(item['note'])
    out=[]
    for g in groups.values():
        pieces=[]
        g['components']=g['amounts'].copy()
        g['estimate_incomplete']=bool(g['unknown'] or g['details'])
        for unit,q in g.pop('amounts').items():
            if unit == 'volume': unit,q = ('cups', q/48) if q>=48 else ('tbsp',q/3) if q>=3 else ('tsp',q)
            if unit == 'weight': unit,q = ('lbs',q/16) if q>=16 else ('oz',q)
            if unit == 'metric_weight': unit='g'
            if unit == 'metric_volume': unit='ml'
            pieces.append(fmt(q) + ('' if unit=='count' else ' '+str(unit)))
        pieces.extend(sorted(g.pop('details')))
        if g.pop('unknown'): pieces.append('additional amount not specified' if pieces else 'amount not specified')
        g['quantity'] = '; '.join(pieces)
        g['note'] = '; '.join(sorted(g.pop('notes')))
        out.append(g)
    return sorted(out,key=lambda g:(CATEGORIES.index(g['category']), g['name'].casefold()))
