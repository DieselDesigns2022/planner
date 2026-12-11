import unittest
from planner.engine import allowed, day, generate, reserve_required

class TacoOnlyTests(unittest.TestCase):
    def setUp(self):
        self.recipes = [
            dict(id=i,title=f"Meal {i}",taco=i<=4,
                 crockpot=i in (5,6),weekend=False,
                 cost="budget",archived=False)
            for i in range(1,25)
        ]

    def test_tacos_only_on_tuesday(self):
        for seed in range(30):
            menu = generate("2026-12-14",self.recipes,[],seed=seed)
            for meal in menu:
                rid = meal.get("recipe_id")
                if rid:
                    self.assertEqual(rid<=4,day(meal["date"]).weekday()==1)

    def test_required_tacos_only_on_tuesday(self):
        fixed = reserve_required(
            "2026-12-14",self.recipes,{},[1,2],[]
        )
        self.assertEqual(len(fixed),2)
        for value in fixed:
            self.assertEqual(day(value).weekday(),1)

    def test_three_required_tacos_rejected(self):
        with self.assertRaises(ValueError):
            reserve_required(
                "2026-12-14",self.recipes,{},[1,2,3],[]
            )

    def test_manual_eligibility(self):
        self.assertFalse(allowed(self.recipes[0],"2026-12-14"))
        self.assertTrue(allowed(self.recipes[0],"2026-12-15"))
