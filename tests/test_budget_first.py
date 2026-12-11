import tempfile
import unittest
from pathlib import Path
from planner.store import Store
from planner.engine import generate,allowed

class BudgetFirstTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store=Store(
            Path(self.temp.name)/'planner.sqlite3'
        )

    def test_budget_entered_before_first_generation(self):
        start='2026-11-30'
        self.assertFalse(self.store.state(start)['saved'])

        self.store.plan(start,seed=27,budget=150)
        self.assertEqual(
            self.store.state(start)['cycle_budget'],150
        )

        self.store.plan(
            start,replace=True,seed=28,budget=180
        )
        self.assertEqual(
            self.store.state(start)['cycle_budget'],180
        )

    def test_without_prices_uses_strict_generator(self):
        start='2026-11-30'
        with self.store.connect() as db:
            recipes=list(self.store.recipes(db).values())

        old=generate(start,recipes,[],seed=27,strict_rotation=True)
        self.store.plan(start,seed=27)
        new=self.store.state(start)['meals']

        self.assertEqual(
            [
                (m['date'],m.get('recipe_id'),m.get('special'))
                for m in old
            ],
            [
                (m['date'],m.get('recipe_id'),m.get('special'))
                for m in new
            ]
        )

    def test_budget_guides_generation_and_keeps_rules(self):
        start='2026-11-30'
        with self.store.connect() as db:
            recipes=list(self.store.recipes(db).values())
            catalog=self.store.catalog(
                self.store.recipes(db)
            )

        self.store.set_prices([
            {'id':x['id'],'price':3,'unit':'count'}
            for x in catalog
        ])
        baseline=generate(start,recipes,[],seed=31,strict_rotation=True)
        self.store.plan(
            start,seed=31,budget=150
        )
        selected=self.store.state(start)

        for meal in selected['meals']:
            if meal.get('recipe_id'):
                recipe=next(
                    r for r in recipes
                    if r['id']==meal['recipe_id']
                )
                self.assertTrue(
                    allowed(recipe,meal['date'])
                )

        original=self.store.meals
        try:
            self.store.meals=lambda _:baseline
            before=self.store.state(start)
        finally:
            self.store.meals=original

        if (
            not before['unestimated_items']
            and not selected['unestimated_items']
        ):
            self.assertLessEqual(
                max(0,selected['priced_subtotal']-150),
                max(0,before['priced_subtotal']-150)
            )
