
import tempfile
import unittest
from pathlib import Path
from planner.store import Store

class MinimumPurchaseTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store=Store(
            Path(self.temp.name)/'test.sqlite3'
        )

    def make_state(self,ingredients,prices):
        recipe=self.store.save_recipe({
            'title':'Minimum Purchase Test',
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

    def test_minimum_for_several_package_types(self):
        cases=[
            ('French onion dip mix','boxes','box',1.75),
            ('Cream of chicken soup','cans','can',1.25),
            ('Flour','bags','bag',3.49),
            ('Sausage links','count','item',6.98),
            ('Bread','loaves','loaf',2.79),
            ('Milk','gallons','gallon',4.00),
            ('Ground beef','lbs','lb',5.99)
        ]
        for name,unit,label,price in cases:
            with self.subTest(name=name):
                result=self.make_state(
                    name,
                    [{'id':name.lower(),
                      'price':str(price),
                      'unit':unit}]
                )
                item=next(
                    x for x in result['groceries']
                    if x['id']==name.lower()
                )
                self.assertEqual(
                    item['estimated_cost'],price
                )
                self.assertEqual(
                    item['quantity'],'1 '+label
                )
                self.assertEqual(
                    result['unestimated_items'],0
                )

    def test_have_it_removes_minimum_purchase(self):
        state=self.make_state(
            'French onion dip mix',
            [{'id':'french onion dip mix',
              'price':'1.75','unit':'boxes'}]
        )
        self.assertAlmostEqual(
            state['priced_subtotal'],1.75
        )
        edits=state['grocery_edits']
        edits['excluded']=['french onion dip mix']
        self.store.grocery('2026-11-14',edits)
        state=self.store.state('2026-11-14')
        self.assertAlmostEqual(
            state['priced_subtotal'],0.0
        )
        self.assertEqual(state['unestimated_items'],0)

    def test_missing_price_is_not_invented(self):
        state=self.make_state(
            'French onion dip mix',[]
        )
        item=state['groceries'][0]
        self.assertIsNone(item['estimated_cost'])
        self.assertEqual(
            item['quantity'],'amount not specified'
        )
        self.assertEqual(state['unestimated_items'],1)
