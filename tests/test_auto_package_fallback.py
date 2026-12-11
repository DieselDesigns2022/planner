
import tempfile,unittest
from pathlib import Path
from planner.store import Store

class AutoPackageFallbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=Store(
            Path(self.tmp.name)/'test.sqlite3'
        )

    def menu(self,ingredients,prices,packages=None):
        recipe=self.store.save_recipe({
            'title':'Package Calculation Test',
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

            for name,price,unit in prices:
                db.execute(
                    'INSERT INTO prices(id,price,unit) '
                    'VALUES(?,?,?)',
                    (name,price,unit)
                )

            if packages:
                db.execute(
                    'CREATE TABLE IF NOT EXISTS '
                    'price_packages ('
                    'id TEXT PRIMARY KEY,'
                    'quantity REAL NOT NULL,'
                    'unit TEXT NOT NULL)'
                )

                for name,qty,unit in packages:
                    db.execute(
                        'INSERT INTO price_packages '
                        'VALUES(?,?,?)',
                        (name,qty,unit)
                    )

        return self.store.state(start)

    def test_butter_sticks_plus_tablespoons(self):
        state=self.menu(
            'Butter — 1 stick\n'
            'Butter — 12 tbsp\n'
            'Butter — for macaroni & cheese',
            [('butter',8.33,'count')]
        )
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],
            8.33
        )
        self.assertEqual(state['unestimated_items'],0)

    def test_no_amount_one_package(self):
        state=self.menu(
            'Butter — for macaroni & cheese',
            [('butter',8.33,'count')]
        )
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],
            8.33
        )

    def test_rice_cups_and_box(self):
        state=self.menu(
            'White rice — 4 cups\n'
            'White rice — 1 box',
            [('white rice',6.48,'boxes')],
            [('white rice',42,'oz')]
        )
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],
            12.96
        )
        self.assertEqual(state['unestimated_items'],0)

    def test_three_boxes_not_one(self):
        state=self.menu(
            'White rice — 3 boxes',
            [('white rice',6.48,'boxes')],
            [('white rice',42,'oz')]
        )
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],
            19.44
        )

    def test_unconvertible_amount_one_can(self):
        state=self.menu(
            'Corn — 1 cup',
            [('corn',0.50,'cans')],
            [('corn',15.25,'oz')]
        )
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],
            0.50
        )

    def test_missing_price_not_invented(self):
        state=self.menu(
            'Butter — 1 stick\nButter — 12 tbsp',
            []
        )
        self.assertIsNone(
            state['groceries'][0]['estimated_cost']
        )
        self.assertEqual(state['unestimated_items'],1)

    def test_have_it_still_excludes_cost(self):
        state=self.menu(
            'White rice — 4 cups\nWhite rice — 1 box',
            [('white rice',6.48,'boxes')],
            [('white rice',42,'oz')]
        )

        edits=state['grocery_edits']
        edits['excluded']=['white rice']

        self.store.grocery('2026-11-14',edits)
        updated=self.store.state('2026-11-14')

        self.assertEqual(
            updated['priced_subtotal'],0.0
        )
