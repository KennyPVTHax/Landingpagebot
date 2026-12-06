"""Tests use synthetic accounts and disposable SQLite storage."""
import tempfile
import unittest
from pathlib import Path
from draft_workspace import DraftWorkspace
from analytics_report import report

class AnalyticsReportTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"drafts.db"
        self.ws=DraftWorkspace(self.path)
        self.owners=frozenset({100})
        a=self.ws.create(100,"01")
        self.ws.seed_sample_counts(100,a,views=10,downloads=2)
        b=self.ws.create(200,"02")
        self.ws.seed_sample_counts(200,b,views=30,downloads=5)
        self.ws.delete(200,b)
        c=self.ws.create(200,"01")
        self.ws.seed_sample_counts(200,c,views=20,downloads=3)
    def test_owner_personal_and_overall_separate(self):
        r=report(self.path,100,self.owners)
        self.assertEqual(r["personal"],dict(lifetime_drafts=1,active_drafts=1,sample_views=10,sample_downloads=2))
        self.assertEqual(r["overall"],dict(lifetime_drafts=3,active_drafts=2,sample_views=60,sample_downloads=10))
    def test_user_personal_only(self):
        r=report(self.path,200,self.owners)
        self.assertNotIn("overall",r)
        self.assertEqual(r["personal"]["sample_views"],50)
        self.assertEqual(r["personal"]["sample_downloads"],8)
    def test_deleted_draft_included_in_lifetime(self):
        r=report(self.path,200,self.owners)["personal"]
        self.assertEqual(r["lifetime_drafts"],2)
        self.assertEqual(r["active_drafts"],1)
    def test_empty_account(self):
        self.assertTrue(all(v==0 for v in report(self.path,300,self.owners)["personal"].values()))
    def test_report_does_not_change_database(self):
        before=self.path.read_bytes()
        report(self.path,100,self.owners)
        self.assertEqual(before,self.path.read_bytes())
