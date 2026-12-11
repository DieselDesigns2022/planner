
import tempfile
import unittest
from pathlib import Path
from planner.store import Store

class SausageBudgetFallbackV2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=Store(
            Path(self.tmp.name)/'test.sqlite3'
        )

    def menu(self,line,records):
        recipe=self.store.save_recipe({
            'title':'Fallback Test',
            'ingredient_text':line,
            'instructions':'',
            'taco':False,
            'crockpot':False,
            'weekend':False,
            'cost':'budget'
        })

        start='2026-11-14'
        self.store.plan(start,seed=1)
        self.store.change_meal(
            start,'2026-11-16',recipe['id']
        )

        with self.store.connect() as db:
            db.execute(
                'DELETE FROM meals WHERE date != ?',
                ('2026-11-16',)
            )
            for name,price,unit in records:
                db.execute(
                    'INSERT INTO prices (id,price,unit) '
                    'VALUES(?,?,?)',
                    (name,price,unit)
                )

        return self.store.state(start)

    def test_missing_ground_sausage_uses_related_price(self):
        state=self.menu(
            'Ground sausage — 1/2 lb',
            [('sausage links',6.98,'count')]
        )
        item=state['groceries'][0]
        self.assertEqual(item['estimated_cost'],6.98)
        self.assertEqual(state['unestimated_items'],0)
        self.assertEqual(state['priced_subtotal'],6.98)
        self.assertIn(
            'Temporary estimate',
            item['cost_assumption']
        )

    def test_plain_sausage_uses_related_price(self):
        state=self.menu(
            'Sausage — 1/2 lb',
            [('sausage links',6.98,'count')]
        )
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],6.98
        )

    def test_flavored_sausage_missing_price(self):
        state=self.menu(
            'Ground sausage — maple flavored - 1/2 lb',
            [('sausage links',6.98,'count')]
        )
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],6.98
        )

    def test_base_price_preserves_original_explanation(self):
        state=self.menu(
            'Ground sausage — maple flavored - 1/2 lb',
            [
                ('ground sausage',4.50,'lbs'),
                ('sausage links',6.98,'count')
            ]
        )
        item=state['groceries'][0]
        self.assertEqual(item['estimated_cost'],4.50)
        self.assertIn(
            'base-product',
            item['price_fallback_note']
        )
        self.assertNotIn(
            'Temporary estimate',
            item.get('cost_assumption','')
        )

    def test_exact_price_wins(self):
        state=self.menu(
            'Ground sausage — 1/2 lb',
            [
                ('ground sausage',4.50,'lbs'),
                ('sausage links',6.98,'count')
            ]
        )
        item=state['groceries'][0]
        self.assertEqual(item['estimated_cost'],4.50)
        self.assertNotIn(
            'Temporary estimate',
            item.get('cost_assumption','')
        )

    def test_have_it_excludes_fallback(self):
        state=self.menu(
            'Ground sausage — 1/2 lb',
            [('sausage links',6.98,'count')]
        )

        edits=state['grocery_edits']
        edits['excluded']=['ground sausage']
        self.store.grocery('2026-11-14',edits)

        updated=self.store.state('2026-11-14')
        self.assertEqual(updated['priced_subtotal'],0.0)
        self.assertEqual(updated['unestimated_items'],0)

    def test_no_related_price_remains_unpriced(self):
        state=self.menu(
            'Ground sausage — 1/2 lb',[]
        )
        self.assertIsNone(
            state['groceries'][0]['estimated_cost']
        )
        self.assertEqual(state['unestimated_items'],1)
