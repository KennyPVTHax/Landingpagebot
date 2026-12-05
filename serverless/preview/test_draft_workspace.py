"""Local quota and history tests; no network or provider access."""
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from draft_workspace import DraftWorkspace, QuotaExceeded

class DraftWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/"drafts.db"
        self.ws = DraftWorkspace(self.path)
    def test_maximum_two(self):
        self.ws.create(1,"01")
        self.ws.create(1,"02")
        with self.assertRaises(QuotaExceeded):
            self.ws.create(1,"01")
        self.assertEqual(self.ws.summary(1)["available_slots"],0)
    def test_delete_frees_one_slot(self):
        a=self.ws.create(1,"01")
        self.ws.create(1,"02")
        self.assertTrue(self.ws.delete(1,a))
        self.assertFalse(self.ws.delete(1,a))
        self.ws.create(1,"01")
        self.assertEqual(self.ws.summary(1)["active_count"],2)
        self.assertEqual(self.ws.summary(1)["lifetime_drafts"],3)
    def test_owner_isolation(self):
        a=self.ws.create(1,"01")
        self.ws.create(1,"02")
        self.ws.create(2,"01")
        self.assertFalse(self.ws.delete(2,a))
        self.assertEqual(self.ws.summary(2)["active_count"],1)
    def test_lifetime_sample_stats_after_deletion(self):
        a=self.ws.create(1,"01")
        self.ws.seed_sample_counts(1,a,views=100,downloads=20)
        self.ws.delete(1,a)
        b=self.ws.create(1,"02")
        self.ws.seed_sample_counts(1,b,views=50,downloads=10)
        s=DraftWorkspace(self.path).summary(1)
        self.assertEqual(s["lifetime_sample_views"],150)
        self.assertEqual(s["lifetime_sample_downloads"],30)
        self.assertEqual(s["active_drafts"][0]["sample_views"],50)
        self.assertEqual(s["archived_drafts"][0]["sample_downloads"],20)
    def test_concurrent_create(self):
        def attempt(_):
            try:
                self.ws.create(1,"01")
                return True
            except QuotaExceeded:
                return False
        with ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(attempt,range(12)))
        self.assertEqual(sum(results),2)
        self.assertEqual(self.ws.summary(1)["active_count"],2)
    def test_invalid_template(self):
        with self.assertRaises(ValueError):
            self.ws.create(1,"03")
    def test_archived_counts_frozen(self):
        a=self.ws.create(1,"01")
        self.ws.delete(1,a)
        with self.assertRaises(LookupError):
            self.ws.seed_sample_counts(1,a,views=1,downloads=1)
