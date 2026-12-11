import tempfile, unittest
from pathlib import Path
from planner.store import Store
from planner.budget_optimizer import _rodgers_rule_violations

class RegenerateVarietyTests(unittest.TestCase):
    def test_same_budget_repeated_clicks_change_meals(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'planner.sqlite3')
            with store.connect() as db:
                recipes=store.recipes(db)
                catalog=store.catalog(recipes)
            store.set_prices([
                {'id': item['id'], 'price': 1.00, 'unit': 'count'}
                for item in catalog
            ])
            start='2026-11-30'
            store.plan(start, seed=17, budget=500)
            original=store.state(start)
            previous=tuple(m.get('recipe_id') for m in original['meals'])
            for iteration in range(2):
                store.plan(start, replace=True, budget=500)
                state=store.state(start)
                current=tuple(m.get('recipe_id') for m in state['meals'])
                self.assertNotEqual(previous,current)
                self.assertLessEqual(state['priced_subtotal'],500)
                self.assertEqual(state['unestimated_items'],0)
                with store.connect() as db:
                    recipes=list(store.recipes(db).values())
                self.assertEqual(
                    _rodgers_rule_violations(state['meals'], recipes, {}),0
                )
                previous=current
