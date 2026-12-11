"""Calendar-only dates avoid DST drift; hard rules precede ranked variety."""
from datetime import date, timedelta
import random

ANCHOR = date(2026,10,16)

def day(value):
    if not isinstance(value,str) or len(value)!=10:
        raise ValueError('Use a calendar date in YYYY-MM-DD format.')
    try: return date.fromisoformat(value)
    except ValueError: raise ValueError('Use a valid calendar date in YYYY-MM-DD format.')

def dates(start):
    first=day(start)
    try: return [(first+timedelta(days=i)).isoformat() for i in range(14)]
    except OverflowError: raise ValueError('That date range is outside the supported calendar.')

def eat_out(value):
    d=day(value)
    return d.weekday()==4 and (d-ANCHOR).days % 14 == 0

def allowed(recipe, value, manual=False):
    weekday=day(value).weekday()
    return ((manual or not eat_out(value)) and (not recipe['weekend'] or weekday>=5)
            and (weekday==1 if recipe['taco'] else weekday!=1) and (weekday!=3 or recipe['crockpot']) and (weekday==3 or not recipe['crockpot']))

def validate(meal, recipes):
    d=day(meal['date'])
    if meal.get('recipe_id'):
        r=recipes.get(meal['recipe_id'])
        if not r or r.get('archived') or not allowed(r,meal['date'],manual=bool(meal.get('manual'))):
            raise ValueError('Dinner violates a calendar rule or is archived. Taco meals are restricted to Tuesdays, Thursdays need crockpot meals, weekend-only meals require a weekend, and eat-out Fridays are fixed.')
    elif meal.get('manual') and meal.get('special') in (
        'Eat Out','Fend for Yourself'
    ):
        return
    elif meal.get('special') != ('Eat Out' if eat_out(meal['date']) else 'Fend for Yourself' if d.weekday()==5 else None):
        raise ValueError('This date needs an eligible dinner.')

def generate(start, recipes, history, existing=None, seed=None, strict_rotation=False):
    rng=random.Random(seed)
    existing=existing or {}
    active={r['id']:r for r in recipes if not r.get('archived')}
    result={}
    calendar=dates(start)
    # Reserve restricted dates before ordinary dates so ordinary dinners do not
    # consume all the taco/crockpot variety. Preserve saved overlapping dates.
    for value in calendar:
        if value in existing:
            result[value]=existing[value].copy()
        elif eat_out(value) or day(value).weekday()==5:
            result[value]=dict(date=value,recipe_id=None,special='Eat Out' if eat_out(value) else 'Fend for Yourself',manual=False)
    pending=[v for v in calendar if v not in result]
    pending.sort(key=lambda v:(day(v).weekday() not in (1,3),v))
    if strict_rotation:
        from .budget_optimizer import _rodgers_unique_matching
        original = [
            result.get(v, dict(date=v,recipe_id=None,special=None,manual=False))
            for v in calendar
        ]
        candidate = _rodgers_unique_matching(
            original, recipes, existing, rng, 2,
            history=history, strict_rotation=True
        )
        if candidate is None:
            raise ValueError(
                "Cannot build a complete menu with at least 21 days "
                "between dinners. Add more eligible recipes, select "
                "intentional Must-Include Meals, or choose another date range."
            )
        return candidate

    for value in pending:
        eligible=[r for r in active.values() if allowed(r,value)]
        if not eligible: raise ValueError(f'No eligible recipe for {value}. Add or restore a '+('Taco Tuesday' if day(value).weekday()==1 else 'crockpot' if day(value).weekday()==3 else 'dinner')+' recipe.')
        d=day(value)
        nearby=[m for m in history+list(result.values()) if m.get('recipe_id') and m['date']!=value and abs((day(m['date'])-d).days)<=60]
        def score(r):
            same=[abs((day(m['date'])-d).days) for m in nearby if m['recipe_id']==r['id']]
            used=sum(m.get('recipe_id')==r['id'] for m in result.values())
            consecutive=any(n==1 for n in same)
            recent=sum((61-n)/8 for n in same)
            higher_neighbor=any(abs((day(m['date'])-d).days)<=2 and active.get(m['recipe_id'],{}).get('cost')=='higher' for m in nearby)
            cost=(10 if higher_neighbor else 3) if r['cost']=='higher' else 0
            past = [
                day(m['date']) for m in history
                if m.get('recipe_id') == r['id']
                and day(m['date']) < day(start)
            ]
            age = (day(start)-max(past)).days if past else 365
            rotation = min(age,365)/10
            return 1000*consecutive+100*used+recent+cost-rotation+rng.random()*5
        chosen=min(eligible,key=score)
        result[value]=dict(date=value,recipe_id=chosen['id'],special=None,manual=False)
    for value in calendar:
        # Existing archived recipes remain valid saved dinners; do not rewrite them.
        if value not in existing: validate(result[value],active)
    return [result[v] for v in calendar]


def reserve_required(start, recipes, existing, required, history):
    """Assign requested recipes to compatible dates without changing saved meals."""
    if not isinstance(required, list) or any(type(i) is not int for i in required):
        raise ValueError("Invalid must-include meal selection.")

    active = {r["id"]: r for r in recipes if not r.get("archived")}
    required = list(dict.fromkeys(required))
    fixed = {d: dict(m) for d, m in existing.items()}

    for rid in required:
        if rid not in active:
            raise ValueError("A selected meal is missing or archived.")

    present = {m.get("recipe_id") for m in fixed.values()}
    required = [rid for rid in required if rid not in present]
    slots = [
        d for d in dates(start)
        if d not in fixed and not eat_out(d) and day(d).weekday() != 5
    ]

    options = {
        rid: [d for d in slots if allowed(active[rid], d)]
        for rid in required
    }

    owners = {}
    def assign(rid, visited):
        for value in options[rid]:
            if value in visited:
                continue
            visited.add(value)
            previous = owners.get(value)
            if previous is None or assign(previous, visited):
                owners[value] = rid
                return True
        return False

    for rid in sorted(required, key=lambda r: len(options[r])):
        if not assign(rid, set()):
            raise ValueError(
                "Selected meals cannot all fit while following your "
                "calendar rules and preserving saved dinners. "
                "Remove a selection or choose another date range."
            )

    for value, rid in owners.items():
        fixed[value] = dict(
            date=value, recipe_id=rid, special=None, manual=False
        )

    return fixed


MIN_ROTATION_DAYS = 21

def rotation_allowed(recipe_id, value, history, ignored_dates=()):
    ignored = set(ignored_dates)
    return not any(
        m.get("recipe_id") == recipe_id
        and m["date"] != value
        and m["date"] not in ignored
        and abs((day(m["date"])-day(value)).days) < MIN_ROTATION_DAYS
        for m in history
    )


def rotation_violations(menu, history, fixed):
    calendar = {m["date"] for m in menu}
    outside = [m for m in history if m["date"] not in calendar]
    return sum(
        1 for m in menu
        if m.get("recipe_id") and m["date"] not in fixed
        and not rotation_allowed(
            m["recipe_id"], m["date"], outside + menu
        )
    )
