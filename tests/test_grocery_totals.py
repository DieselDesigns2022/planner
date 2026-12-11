import tempfile
import unittest
from pathlib import Path
from planner.store import Store
from planner.ingredients import parse_text,aggregate


class GroceryTotalTests(unittest.TestCase):

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store=Store(
            Path(self.temp.name)/"test.sqlite3"
        )

    def test_quantity_multiplication_and_unit_conversions(self):
        recipes={
            999:{
                "title":"Price Test",
                "ingredients":parse_text(
                    "Corn — 3 cans\n"
                    "Milk — 2 cups\n"
                    "Eggs — 6"
                )
            }
        }
        items=aggregate(
            [{"date":"2026-11-16","recipe_id":999}],
            recipes
        )
        byid={x["id"]:x for x in items}

        self.assertEqual(
            self.store.estimate(
                byid["corn"],
                {"price":1.25,"unit":"cans"}
            ),
            3.75
        )
        self.assertEqual(
            self.store.estimate(
                byid["milk"],
                {"price":4.00,"unit":"gallons"}
            ),
            0.50
        )
        self.assertEqual(
            self.store.estimate(
                byid["eggs"],
                {"price":3.60,"unit":"dozen"}
            ),
            1.80
        )

    def test_have_it_removes_entire_cost(self):
        recipe=self.store.save_recipe({
            "title":"Grocery Subtotal Test Dinner",
            "ingredient_text":(
                "Corn — 3 cans\n"
                "Milk — 2 cups\n"
                "Eggs — 6"
            ),
            "instructions":"",
            "taco":False,
            "crockpot":False,
            "weekend":False,
            "cost":"budget"
        })

        start="2026-11-14"
        self.store.plan(start,seed=1)
        self.store.change_meal(
            start,"2026-11-16",recipe["id"]
        )

        # This is a temporary TEST database only.
        # Remove other generated meals so the test
        # isolates exactly three grocery ingredients.
        with self.store.connect() as db:
            db.execute(
                "DELETE FROM meals WHERE date != ?",
                ("2026-11-16",)
            )

        self.store.set_prices([
            {"id":"corn","price":"1.25","unit":"cans"},
            {"id":"milk","price":"4.00","unit":"gallons"},
            {"id":"eggs","price":"3.60","unit":"dozen"}
        ])

        state=self.store.state(start)
        self.assertAlmostEqual(
            state["priced_subtotal"],11.35
        )
        self.assertEqual(
            state["unestimated_items"],0
        )

        edits={
            "additions":[],
            "overrides":{},
            "excluded":["corn"],
            "checked":[]
        }
        self.store.grocery(start,edits)
        state=self.store.state(start)

        self.assertAlmostEqual(
            state["priced_subtotal"],7.60
        )
        self.assertEqual(
            state["unestimated_items"],0
        )

        # Checked items were purchased and should
        # still count toward the grocery spending.
        edits["checked"]=["milk"]
        self.store.grocery(start,edits)
        state=self.store.state(start)
        self.assertAlmostEqual(
            state["priced_subtotal"],7.60
        )

        # Include corn again and verify that its
        # full three-can cost returns to the total.
        edits["excluded"]=[]
        self.store.grocery(start,edits)
        state=self.store.state(start)
        self.assertAlmostEqual(
            state["priced_subtotal"],11.35
        )

        # Custom amount overrides must not silently
        # use an incorrect cost estimate.
        edits["overrides"]={"corn":"5 cans"}
        self.store.grocery(start,edits)
        state=self.store.state(start)
        self.assertAlmostEqual(
            state["priced_subtotal"],13.85
        )
        self.assertEqual(
            state["unestimated_items"],0
        )


if __name__=="__main__":
    unittest.main()
