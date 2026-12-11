"""Choose meals using full-package costs and the saved cycle budget."""
import collections
import json
import random
import sqlite3
import tempfile
import time
from pathlib import Path
from .engine import allowed, generate, rotation_allowed, rotation_violations

def optimize_menu(db,start,generated,recipes,history,fixed,replace,seed=None,strict_rotation=False):
    if db.execute('SELECT COUNT(*) FROM prices').fetchone()[0]<10:
        return generated
    row=db.execute(
        'SELECT amount FROM cycle_budgets WHERE start=?',(start,)
    ).fetchone()
    budget=float(row[0]) if row else 300.0
    if budget<=0:
        return generated

    active={r['id']:r for r in recipes if not r.get('archived')}
    editable=[
        i for i,m in enumerate(generated)
        if m.get('recipe_id') and m['date'] not in set(fixed)
    ]
    if not editable:
        return generated

    calendar={m['date'] for m in generated}
    outside=[m for m in history if m['date'] not in calendar]

    eligible={
        i:[r['id'] for r in active.values()
           if allowed(r,generated[i]['date'])
           and (not strict_rotation or rotation_allowed(
               r['id'],generated[i]['date'],outside+list(fixed.values())
           ))]
        for i in editable
    }
    rng=random.Random(seed)
    started=time.monotonic()
    cache={}
    # RODGERS_REGENERATE_VARIETY_20261125
    previous_signature=None
    if replace:
        selected_dates={meal['date'] for meal in generated}
        old_meals={m['date']:m for m in history if m['date'] in selected_dates}
        if len(old_meals)==len(generated):
            previous_signature=tuple(old_meals[m['date']].get('recipe_id') for m in generated)

    with tempfile.TemporaryDirectory(prefix='rodgers-budget-') as folder:
        path=Path(folder)/'candidate.sqlite3'
        with sqlite3.connect(path) as copy:
            copy.executescript('\n'.join(db.iterdump()))
            old=copy.execute(
                'SELECT groceries FROM plans WHERE start=?',(start,)
            ).fetchone()
            excluded=(
                json.loads(old[0]).get('excluded',[])
                if replace and old else []
            )
            edits=json.dumps({
                'additions':[],
                'overrides':{},
                'excluded':excluded,
                'checked':[]
            })
            copy.execute(
                'INSERT INTO plans VALUES(?,?,?,?) '
                'ON CONFLICT(start) DO UPDATE '
                'SET groceries=excluded.groceries',
                (start,'preview','preview',edits)
            )
            copy.commit()

        from .store import Store
        trial=Store(path)
        selected=[generated]
        trial.meals=lambda _db:selected[0]

        last_scheduled = {}
        for meal in history:
            rid = meal.get('recipe_id')
            when = meal['date']
            if rid and when < start:
                last_scheduled[rid] = max(
                    when,last_scheduled.get(rid,when)
                )

        def rotation_score(menu):
            from .engine import day
            return sum(
                min(365,(day(start)-day(last_scheduled[rid])).days)
                if rid in last_scheduled else 365
                for rid in {m.get('recipe_id') for m in menu}
                if rid
            )

        def rank(menu):
            key=tuple(
                (m.get('recipe_id'),m.get('special')) for m in menu
            )
            if key in cache:
                return cache[key]
            if (
                len(cache)>=300
                or time.monotonic()-started>10
            ):
                return None

            selected[0]=menu
            state=trial.state(start)
            cost=round(float(state['priced_subtotal']),2)
            missing=int(state['unestimated_items'])

            ids=[
                m['recipe_id'] for m in menu
                if m.get('recipe_id')
            ]
            counts=collections.Counter(ids)
            duplicates=sum(
                n-1 for n in counts.values() if n>1
            )
            adjacent=sum(
                1 for a,b in zip(menu,menu[1:])
                if a.get('recipe_id')
                and a.get('recipe_id')==b.get('recipe_id')
            )
            penalty=duplicates*100+adjacent*10000

            violations=_rodgers_rule_violations(menu,recipes,fixed)
            if strict_rotation:
                violations += rotation_violations(menu,history,fixed)
            if violations:
                value=(3,violations,cost,penalty)
            elif missing:
                value=(2,missing,cost,penalty)
            elif cost>budget:
                value=(1,round(cost-budget,2),penalty,cost)
            else:
                # The last saved menu may be affordable, but an identical
                # result is NOT a successful Regenerate operation.
                if previous_signature is None:
                    value=(0,0,0,penalty,-rotation_score(menu),round(abs(cost-budget*.9),2))
                else:
                    signature=tuple(m.get('recipe_id') for m in menu)
                    changed=sum(a!=b for a,b in zip(signature,previous_signature))
                    value=(0,0 if changed else 1,-min(changed,10),penalty,-rotation_score(menu),round(abs(cost-budget*.9),2))

            cache[key]=(value,cost,missing)
            return cache[key]

        best=[dict(m) for m in generated]
        best_score=rank(best)
        if best_score is None:
            return generated

        beginnings=[best]
        for _variant in range(14):
            candidate=_rodgers_unique_matching(generated,recipes,fixed,rng,_variant,history,strict_rotation)
            if candidate is not None:
                beginnings.append(candidate)
        dates=[m['date'] for m in generated]
        prior={
            m['date']:m for m in history
            if m['date'] in dates
        }

        if replace and len(prior)==14:
            beginnings.append([
                dict(prior[d]) for d in dates
            ])

        for _ in range(10):
            if time.monotonic()-started>10:
                break
            beginnings.append(
                generate(
                    start,recipes,history,fixed,
                    rng.randrange(1000000000), strict_rotation=strict_rotation
                )
            )

        starting=[]
        for candidate in beginnings:
            score=rank(candidate)
            if score is None:
                break
            starting.append((score[0],candidate))
            if score[0]<best_score[0]:
                best=[dict(m) for m in candidate]
                best_score=score

        starting.sort(key=lambda x:x[0])

        for _,initial in starting[:5]:
            menu=[dict(m) for m in initial]
            current=rank(menu)
            if current is None:
                continue

            for _ in range(4):
                improved=False
                order=editable[:]
                rng.shuffle(order)

                for index in order:
                    if (
                        time.monotonic()-started>10
                        or len(cache)>=300
                    ):
                        break

                    used={
                        m.get('recipe_id')
                        for j,m in enumerate(menu)
                        if j!=index and m.get('recipe_id')
                    }
                    choices=[
                        rid for rid in eligible[index]
                        if rid not in used
                    ]
                    rng.shuffle(choices)

                    for rid in choices:
                        if rid==menu[index].get('recipe_id'):
                            continue
                        if (
                            index>0
                            and menu[index-1].get('recipe_id')==rid
                        ):
                            continue
                        if (
                            index+1<len(menu)
                            and menu[index+1].get('recipe_id')==rid
                        ):
                            continue

                        attempt=[dict(m) for m in menu]
                        attempt[index]=dict(
                            date=menu[index]['date'],
                            recipe_id=rid,
                            special=None,
                            manual=False
                        )
                        candidate=rank(attempt)
                        if candidate is None:
                            break

                        if candidate[0]<current[0]:
                            menu=attempt
                            current=candidate
                            improved=True
                            if current[0]<best_score[0]:
                                best=[dict(m) for m in menu]
                                best_score=current
                            break

                if (
                    not improved
                    or time.monotonic()-started>10
                ):
                    break

        if _rodgers_rule_violations(best,recipes,fixed):
            raise ValueError('Cannot build a no-repeat two-week menu. Two Crockpot Thursdays require two different crockpot recipes, and both Taco Tuesdays need different eligible recipes.')
        if previous_signature is not None:
            final_signature=tuple(m.get('recipe_id') for m in best)
            if final_signature==previous_signature:
                raise ValueError('Regenerate could not find a different two-week menu within this budget while following all dinner rules. Your saved menu is unchanged. Try adjusting the budget or adding more eligible recipes.')
        return best


# RODGERS_NO_REPEAT_HARD_RULES_20261125

def _rodgers_normalized_title(recipe):
    import re
    title=str(recipe['title']).casefold().replace('&',' and ')
    return ' '.join(re.sub('[^a-z0-9]+',' ',title).split())

def _rodgers_rule_violations(menu,recipes,fixed):
    from datetime import date
    from .engine import allowed,eat_out
    by_id={r['id']:r for r in recipes}
    frozen=fixed or {}
    used=set()
    wrong=0
    if len(menu)!=14 or len({m.get('date') for m in menu})!=14:
        return 100
    for item in menu:
        when=item['date']
        rid=item.get('recipe_id')
        if when in frozen:
            saved=frozen[when]
            if (rid,item.get('special'))!=(
                saved.get('recipe_id'),saved.get('special')
            ):
                wrong+=1
        if when in frozen and frozen[when].get('manual'):
            saved=frozen[when]
            if saved.get('recipe_id') is None:
                wrong+=int(
                    saved.get('special') not in (
                        'Eat Out','Fend for Yourself'
                    )
                )
            elif rid in by_id:
                if not allowed(by_id[rid],when,manual=True):
                    wrong+=1
                title=_rodgers_normalized_title(by_id[rid])
                if title in used:
                    wrong+=1
                used.add(title)
            else:
                wrong+=1
            continue
        if eat_out(when):
            wrong+=int(
                rid is not None
                or item.get('special')!='Eat Out'
            )
        elif date.fromisoformat(when).weekday()==5:
            wrong+=int(
                rid is not None
                or item.get('special')!='Fend for Yourself'
            )
        elif rid not in by_id or item.get('special') is not None:
            wrong+=1
        else:
            if not allowed(by_id[rid],when):
                wrong+=1
            title=_rodgers_normalized_title(by_id[rid])
            if title in used:
                wrong+=1
            used.add(title)
    return wrong

def _rodgers_unique_matching(original,recipes,fixed,rng,style,history=None,strict_rotation=False):
    from datetime import date
    from .engine import allowed,eat_out
    active={r['id']:r for r in recipes if not r.get('archived')}
    by_id={r['id']:r for r in recipes}
    frozen=fixed or {}
    reserved={
        _rodgers_normalized_title(by_id[m['recipe_id']])
        for m in frozen.values()
        if m.get('recipe_id') in by_id
    }
    calendar={m['date'] for m in original}
    outside=[m for m in (history or []) if m['date'] not in calendar]
    slots=[]
    options={}
    for i,meal in enumerate(original):
        when=meal['date']
        if (
            when in frozen
            or eat_out(when)
            or date.fromisoformat(when).weekday()==5
        ):
            continue
        slots.append(i)
        available=[
            rid for rid,r in active.items()
            if allowed(r,when)
            and (not strict_rotation or rotation_allowed(
                rid,when,outside+list(frozen.values())
            ))
            and _rodgers_normalized_title(r) not in reserved
        ]
        rng.shuffle(available)
        if style==0:
            available.sort(
                key=lambda rid:rid!=meal.get('recipe_id')
            )
        elif style%3==1:
            rank={'budget':0,'moderate':1,'higher':2}
            available.sort(
                key=lambda rid:rank.get(
                    active[rid].get('cost'),1
                )
            )
        options[i]=available

    assigned={}
    owner={}

    def assign(i,visited):
        for rid in options[i]:
            key=_rodgers_normalized_title(active[rid])
            if key in visited:
                continue
            visited.add(key)
            other=owner.get(key)
            if other is None or assign(other,visited):
                owner[key]=i
                assigned[i]=rid
                return True
        return False

    order=slots[:]
    rng.shuffle(order)
    order.sort(key=lambda i:len(options[i]))
    for i in order:
        if not assign(i,set(reserved)):
            return None

    candidate=[dict(m) for m in original]
    for i,rid in assigned.items():
        candidate[i]=dict(
            date=candidate[i]['date'],
            recipe_id=rid,
            special=None,
            manual=False
        )
    return (
        candidate
        if _rodgers_rule_violations(
            candidate,recipes,fixed
        )==0
        else None
    )
