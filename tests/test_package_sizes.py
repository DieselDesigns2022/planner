
import tempfile
import unittest
from pathlib import Path
from planner.store import Store
from planner.ingredients import parse_line

class PackageSizeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=Store(Path(self.tmp.name)/'test.sqlite3')

    def menu(self,ingredient,prices):
        recipe=self.store.save_recipe({
            'title':'Package Test',
            'ingredient_text':ingredient,
            'instructions':'','taco':False,
            'crockpot':False,'weekend':False,'cost':'budget'
        })
        start='2026-11-14'
        self.store.plan(start,seed=1)
        self.store.change_meal(start,'2026-11-16',recipe['id'])
        with self.store.connect() as db:
            db.execute(
                'DELETE FROM meals WHERE date != ?',
                ('2026-11-16',)
            )
        self.store.set_prices(prices)
        return self.store.state(start)

    def test_baking_powder_package(self):
        state=self.menu('32 g baking powder',[{
            'id':'baking powder',
            'price':'0.26','unit':'oz',
            'package_quantity':'8','package_unit':'oz'
        }])
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],2.08
        )

    def test_two_containers(self):
        state=self.menu('Baking powder — 10 oz',[{
            'id':'baking powder',
            'price':'0.26','unit':'oz',
            'package_quantity':'8','package_unit':'oz'
        }])
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],4.16
        )

    def test_mixed_grams_ounces(self):
        state=self.menu(
            '32 g baking powder\nBaking powder — 1 oz',
            [{
                'id':'baking powder',
                'price':'0.26','unit':'oz',
                'package_quantity':'8','package_unit':'oz'
            }]
        )
        self.assertEqual(len(state['groceries']),1)
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],2.08
        )

    def test_milk_two_gallons(self):
        state=self.menu('Milk — 20 cups',[{
            'id':'milk','price':'4.00','unit':'gallons',
            'package_quantity':'1','package_unit':'gallons'
        }])
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],8.0
        )

    def test_flour_one_bag(self):
        state=self.menu('All-purpose flour — 6 tbsp',[{
            'id':'all-purpose flour','price':'3.25','unit':'bags',
            'package_quantity':'5','package_unit':'lbs'
        }])
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],3.25
        )

    def test_flavored_sausage_parsing(self):
        item=parse_line(
            'Ground sausage — maple flavored - 1/2 lb'
        )
        self.assertEqual(item['name'],'Ground sausage')
        self.assertEqual(item['note'],'maple flavored')
        self.assertEqual(item['unit'],'lbs')
        self.assertAlmostEqual(item['quantity'],0.5)

    def test_vanilla_minimum(self):
        state=self.menu(
            'Vanilla\n18 g vanilla extract',
            [{
                'id':'vanilla extract',
                'price':'2.17','unit':'count'
            }]
        )
        self.assertEqual(
            state['groceries'][0]['estimated_cost'],2.17
        )

    def test_legacy_prices(self):
        self.menu('Corn — 3 cans',[{
            'id':'corn','price':'1.25','unit':'cans'
        }])
        with self.store.connect() as db:
            price=self.store.price_entries(db)['corn']
        self.assertEqual(price['price'],1.25)
        self.assertIsNone(price['package_quantity'])

    def test_missing_price(self):
        state=self.menu('French onion dip mix',[])
        self.assertIsNone(
            state['groceries'][0]['estimated_cost']
        )
