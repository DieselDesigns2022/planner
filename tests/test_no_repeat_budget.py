
import json,tempfile,unittest
from datetime import date
from pathlib import Path
from planner.engine import allowed,dates,eat_out
from planner.store import Store

class NoRepeatBudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=Store(
            Path(self.tmp.name)/'planner.sqlite3'
        )
        with self.store.connect() as db:
            catalog=self.store.catalog(
                self.store.recipes(db)
            )
        self.store.set_prices([
            {'id':x['id'],'price':3,'unit':'count'}
            for x in catalog
        ])

    def test_menu_has_no_repeated_dinners(self):
        start='2026-11-30'
        with self.store.connect() as db:
            recipes=self.store.recipes(db)
            crockpot={
                r['title'].casefold()
                for r in recipes.values()
                if not r.get('archived')
                and allowed(r,'2026-12-03')
            }

        if len(crockpot)<2:
            with self.assertRaisesRegex(
                ValueError,'21 days|no-repeat'
            ):
                self.store.plan(
                    start,seed=17,budget=200
                )
            return

        self.store.plan(start,seed=17,budget=200)
        menu=self.store.state(start)['meals']
        self.assertEqual(
            [m['date'] for m in menu],
            dates(start)
        )
        titles=[]
        for meal in menu:
            d=meal['date']
            rid=meal.get('recipe_id')
            if eat_out(d):
                self.assertIsNone(rid)
                self.assertEqual(
                    meal.get('special'),'Eat Out'
                )
            elif date.fromisoformat(d).weekday()==5:
                self.assertIsNone(rid)
                self.assertEqual(
                    meal.get('special'),'Fend for Yourself'
                )
            else:
                self.assertTrue(
                    allowed(recipes[rid],d)
                )
                titles.append(
                    recipes[rid]['title']
                    .casefold().replace('&','and')
                )
        self.assertEqual(
            len(titles),len(set(titles))
        )

    def test_only_one_crockpot_recipe_is_rejected(self):
        with self.store.connect() as db:
            rows=db.execute(
                'SELECT id,data FROM recipes'
            ).fetchall()
            kept=False
            for row in rows:
                recipe=json.loads(row['data'])
                if recipe.get('crockpot'):
                    if not kept:
                        kept=True
                    else:
                        recipe['crockpot']=False
                        db.execute(
                            'UPDATE recipes SET data=? WHERE id=?',
                            (json.dumps(recipe),row['id'])
                        )
        self.assertTrue(kept)
        with self.assertRaisesRegex(
            ValueError,'21 days|no-repeat'
        ):
            self.store.plan(
                '2026-11-30',seed=17,budget=200
            )
        self.assertFalse(
            self.store.state('2026-11-30')['saved']
        )
