
import tempfile
import unittest
from pathlib import Path
from planner.store import Store

class MilkFlavorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=Store(
            Path(self.tmp.name)/'test.sqlite3'
        )

    def menu(self,ingredients,prices):
        recipe=self.store.save_recipe({
            'title':'Milk Flavor Test',
            'ingredient_text':ingredients,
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
        self.store.set_prices(prices)
        return self.store.state(start)

    def test_milk_weight_and_volume(self):
        state=self.menu(
            'Milk — 4 tbsp\n1050 g milk',
            [{
                'id':'milk',
                'price':'4.00',
                'unit':'gallons',
                'package_quantity':'1',
                'package_unit':'gallons'
            }]
        )
        milk=next(
            x for x in state['groceries']
            if x['id']=='milk'
        )
        self.assertEqual(milk['estimated_cost'],4.0)
        self.assertEqual(state['unestimated_items'],0)

    def test_two_gallons(self):
        state=self.menu(
            'Milk — 7000 g',
            [{
                'id':'milk',
                'price':'4.00',
                'unit':'gallons',
                'package_quantity':'1',
                'package_unit':'gallons'
            }]
        )
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],8.0
        )

    def test_no_flavored_price(self):
        state=self.menu(
            'Ground sausage — maple flavored - 1/2 lb',
            []
        )
        self.assertIsNone(
            state['groceries'][0]['estimated_cost']
        )

    def test_base_price_fallback(self):
        self.menu(
            'Ground sausage — maple flavored - 1/2 lb',
            []
        )
        with self.store.connect() as db:
            db.execute(
                'INSERT INTO prices(id,price,unit) '
                'VALUES(?,?,?)',
                ('ground sausage',4.50,'lbs')
            )
        state=self.store.state('2026-11-14')
        item=state['groceries'][0]
        self.assertEqual(item['estimated_cost'],4.50)
        self.assertIn(
            'base-product',item['price_fallback_note']
        )

    def test_exact_flavored_price(self):
        state=self.menu(
            'Ground sausage — maple flavored - 1/2 lb',
            [{
                'id':'ground sausage|maple flavored',
                'price':'5.25',
                'unit':'lbs'
            }]
        )
        item=state['groceries'][0]
        self.assertEqual(item['estimated_cost'],5.25)
        self.assertNotIn('price_fallback_note',item)

    def test_have_it_excludes_milk(self):
        state=self.menu(
            'Milk — 4 tbsp\n1050 g milk',
            [{
                'id':'milk',
                'price':'4.00',
                'unit':'gallons'
            }]
        )
        edits=state['grocery_edits']
        edits['excluded']=['milk']
        self.store.grocery('2026-11-14',edits)
        state=self.store.state('2026-11-14')
        self.assertEqual(state['priced_subtotal'],0.0)
        self.assertEqual(state['unestimated_items'],0)
