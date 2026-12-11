
import tempfile,unittest
from pathlib import Path
from planner.store import Store

class PurchaseBudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=Store(Path(self.tmp.name)/'test.sqlite3')

    def setup_menu(self,ingredients,prices):
        recipe=self.store.save_recipe(dict(
            title='Budget Purchase Test',ingredient_text=ingredients,
            instructions='',taco=False,crockpot=False,
            weekend=False,cost='budget'
        ))
        self.store.plan('2026-11-14',seed=1)
        self.store.change_meal(
            '2026-11-14','2026-11-16',recipe['id']
        )
        with self.store.connect() as db:
            db.execute('DELETE FROM meals WHERE date != ?',
                       ('2026-11-16',))
        self.store.set_prices(prices)
        return self.store.state('2026-11-14')

    def test_alternative_flour_and_milk_notes(self):
        state=self.setup_menu(
            'Bacon or sausage links\n'
            'All-purpose flour — 6 tbsp\n'
            'Milk — 4.75 cups, for soup',
            [
                dict(id='bacon',price='6.48',unit='lbs'),
                dict(id='sausage links',price='6.98',unit='count'),
                dict(id='all-purpose flour',price='3.25',unit='bags'),
                dict(id='milk',price='4.00',unit='gallons')
            ]
        )
        items={x['id']:x for x in state['groceries']}
        alt=items['bacon or sausage links']
        self.assertEqual(alt['estimated_cost'],6.98)
        self.assertEqual(alt['budget_choice'],'sausage links')
        self.assertEqual(
            [x['estimated_cost'] for x in alt['alternative_estimates']],
            [6.48,6.98]
        )
        self.assertEqual(
            items['all-purpose flour']['estimated_cost'],3.25
        )
        self.assertEqual(items['milk']['estimated_cost'],4.0)
        self.assertAlmostEqual(state['priced_subtotal'],14.23)
        self.assertEqual(state['unestimated_items'],0)
        edits=state['grocery_edits']
        edits['excluded']=['bacon or sausage links']
        self.store.grocery('2026-11-14',edits)
        self.assertAlmostEqual(
            self.store.state('2026-11-14')['priced_subtotal'],7.25
        )

    def test_milk_twenty_cups_two_gallons(self):
        state=self.setup_menu(
            'Milk — 20 cups',
            [dict(id='milk',price='4.00',unit='gallons')]
        )
        self.assertEqual(state['groceries'][0]['estimated_cost'],8.0)

    def test_unmeasured_spice_one_container(self):
        state=self.setup_menu(
            'Cinnamon',
            [dict(id='cinnamon',price='2.19',unit='count')]
        )
        self.assertEqual(state['groceries'][0]['estimated_cost'],2.19)

    def test_missing_alternative_price_unknown(self):
        state=self.setup_menu(
            'Bacon or sausage links',
            [dict(id='bacon',price='6.48',unit='lbs')]
        )
        self.assertIsNone(state['groceries'][0]['estimated_cost'])
        self.assertEqual(state['unestimated_items'],1)
