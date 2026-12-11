
import tempfile
import unittest
from pathlib import Path
from planner.store import Store

class BulkRecipeEditTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store=Store(
            Path(self.temp.name)/'bulk-test.sqlite3'
        )
        self.one=self.store.save_recipe({
            'title':'Bulk Test One',
            'ingredient_text':'Milk',
            'instructions':'Keep these instructions',
            'taco':False,
            'crockpot':False,
            'weekend':False,
            'cost':'budget'
        })
        self.two=self.store.save_recipe({
            'title':'Bulk Test Two',
            'ingredient_text':'Corn',
            'instructions':'Do not change',
            'taco':True,
            'crockpot':False,
            'weekend':False,
            'cost':'moderate'
        })

    def recipes(self):
        with self.store.connect() as db:
            return self.store.recipes(db)

    def test_two_recipes_save_together_and_keep_other_fields(self):
        result=self.store.bulk_update_ingredients({
            'recipes':[
                {
                    'id':self.one['id'],
                    'expected_text':'Milk',
                    'ingredient_text':'Milk — 2 cups'
                },
                {
                    'id':self.two['id'],
                    'expected_text':'Corn',
                    'ingredient_text':'Corn — 3 cans'
                }
            ]
        })
        self.assertEqual(result['updated'],2)
        recipes=self.recipes()
        self.assertEqual(
            recipes[self.one['id']]['ingredient_text'],
            'Milk — 2 cups'
        )
        self.assertEqual(
            recipes[self.two['id']]['ingredient_text'],
            'Corn — 3 cans'
        )
        self.assertEqual(
            recipes[self.one['id']]['instructions'],
            'Keep these instructions'
        )
        self.assertTrue(
            recipes[self.two['id']]['taco']
        )

    def test_invalid_recipe_rolls_back_every_change(self):
        with self.assertRaises(ValueError):
            self.store.bulk_update_ingredients({
                'recipes':[
                    {
                        'id':self.one['id'],
                        'expected_text':'Milk',
                        'ingredient_text':'Milk — 2 cups'
                    },
                    {
                        'id':self.two['id'],
                        'expected_text':'Corn',
                        'ingredient_text':''
                    }
                ]
            })
        recipes=self.recipes()
        self.assertEqual(
            recipes[self.one['id']]['ingredient_text'],
            'Milk'
        )
        self.assertEqual(
            recipes[self.two['id']]['ingredient_text'],
            'Corn'
        )

    def test_stale_edit_rejected(self):
        with self.assertRaises(ValueError):
            self.store.bulk_update_ingredients({
                'recipes':[{
                    'id':self.one['id'],
                    'expected_text':'Outdated',
                    'ingredient_text':'Milk — 2 cups'
                }]
            })
        self.assertEqual(
            self.recipes()[self.one['id']]['ingredient_text'],
            'Milk'
        )
