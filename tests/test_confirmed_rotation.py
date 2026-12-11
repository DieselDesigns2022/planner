import tempfile
import unittest
from pathlib import Path
from planner.store import Store
from planner.engine import rotation_allowed,rotation_violations

class ConfirmedRotationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=Store(Path(self.tmp.name)/'test.sqlite3')

    def test_exact_rotation_boundary(self):
        history=[dict(date='2026-11-01',recipe_id=1)]
        self.assertFalse(rotation_allowed(1,'2026-11-21',history))
        self.assertTrue(rotation_allowed(1,'2026-11-22',history))
        self.assertFalse(rotation_allowed(1,'2026-10-25',history))

    def test_unused_drafts_excluded(self):
        for seed in range(4):
            self.store.plan('2026-11-30',replace=seed>0,seed=seed)
        self.assertEqual(self.store.history()['confirmed_meals'],[])
        self.assertEqual(self.store.history()['revisions'],[])

    def test_confirmed_rotation(self):
        self.store.plan('2026-11-30',seed=17)
        self.store.confirm_plan('2026-11-30')
        history=self.store.history()['confirmed_meals']

        self.store.plan('2026-12-14',seed=18)
        menu=self.store.state('2026-12-14')['meals']

        self.assertEqual(rotation_violations(menu,history,{}),0)
        self.assertEqual(len(history),14)

    def test_confirmation_protection(self):
        start='2026-11-30'
        self.store.plan(start,seed=17)
        self.store.confirm_plan(start)
        before=self.store.state(start)['meals']

        with self.assertRaises(ValueError):
            self.store.plan(start,replace=True)

        self.assertEqual(self.store.state(start)['meals'],before)
        self.store.confirm_plan(start,False)
        self.assertEqual(self.store.history()['confirmed_meals'],[])

    def test_partial_price_save_preserves_existing(self):
        with self.store.connect() as db:
            catalog=self.store.catalog(self.store.recipes(db))

        a,b=[item['id'] for item in catalog[:2]]

        self.store.set_prices([
            dict(id=a,price=2.50,unit='count'),
            dict(id=b,price=3.50,unit='count')
        ])

        self.store.set_prices([
            dict(id=a,price=4.50,unit='count')
        ])

        with self.store.connect() as db:
            prices=self.store.price_entries(db)
            self.assertEqual(prices[a]['price'],4.50)
            self.assertEqual(prices[b]['price'],3.50)
