import tempfile
import unittest
from pathlib import Path
from planner.store import Store
from planner.engine import allowed, day, eat_out
from planner.budget_optimizer import _rodgers_rule_violations


class RequiredMealTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / "test.sqlite3")
        self.start = "2026-12-14"

        with self.store.connect() as db:
            self.recipes = self.store.recipes(db)
            self.catalog = self.store.catalog(self.recipes)

        self.active = [
            r for r in self.recipes.values()
            if not r.get("archived")
        ]

    def selections(self):
        crockpot = next(r for r in self.active if r["crockpot"])
        taco = next(r for r in self.active if r["taco"] and not r["crockpot"] and not r["weekend"])
        weekend = next(r for r in self.active if r["weekend"] and not r["crockpot"])
        return [crockpot["id"], taco["id"], weekend["id"]]

    def verify_menu(self, required):
        menu = self.store.state(self.start)["meals"]
        self.assertEqual(len(menu), 14)
        self.assertTrue(set(required).issubset(
            {m.get("recipe_id") for m in menu}
        ))
        for meal in menu:
            rid = meal.get("recipe_id")
            if rid:
                self.assertTrue(allowed(self.recipes[rid], meal["date"]))
                self.assertNotEqual(day(meal["date"]).weekday(), 5)
                self.assertFalse(eat_out(meal["date"]))

    def test_required_without_prices(self):
        required = self.selections()
        self.store.plan(self.start, seed=17, required=required)
        self.verify_menu(required)

    def test_required_with_budget_optimizer(self):
        self.store.set_prices([
            {"id": item["id"], "price": 1.00, "unit": "count"}
            for item in self.catalog
        ])
        required = self.selections()
        self.store.plan(self.start, seed=17, budget=500, required=required)
        self.verify_menu(required)

        state = self.store.state(self.start)
        self.assertEqual(
            _rodgers_rule_violations(
                state["meals"], self.active, {}
            ), 0
        )
        self.assertLessEqual(state["priced_subtotal"], 500)

    def test_required_regeneration(self):
        self.store.plan(self.start, seed=17)
        required = self.selections()
        self.store.plan(self.start, replace=True, seed=23, required=required)
        self.verify_menu(required)

    def test_invalid_recipe(self):
        with self.assertRaises(ValueError):
            self.store.plan(self.start, required=[-999])
        self.assertFalse(self.store.state(self.start)["saved"])

    def test_impossible_selection(self):
        with self.assertRaises(ValueError):
            self.store.plan(
                self.start,
                required=[r["id"] for r in self.active]
            )
        self.assertFalse(self.store.state(self.start)["saved"])

    def test_failed_regeneration_preserves_menu(self):
        self.store.plan(self.start, seed=17)
        before = self.store.state(self.start)["meals"]
        with self.assertRaises(ValueError):
            self.store.plan(
                self.start,
                replace=True,
                required=[-999]
            )
        self.assertEqual(
            before, self.store.state(self.start)["meals"]
        )

    def test_duplicate_selection(self):
        rid = self.selections()[0]
        self.store.plan(self.start, required=[rid, rid])
        self.verify_menu([rid])

    def test_empty_selection(self):
        self.store.plan(self.start, required=[])
        self.assertTrue(self.store.state(self.start)["saved"])


if __name__ == "__main__":
    unittest.main()
