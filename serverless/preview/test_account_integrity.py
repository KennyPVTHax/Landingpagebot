"""Read-only integrity checker regression tests against disposable databases."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from account_integrity import report

class AccountIntegrityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"accounts.db"
        with sqlite3.connect(self.path) as db:
            db.executescript("""
            CREATE TABLE users(id INTEGER PRIMARY KEY,quota INTEGER,apk_quota INTEGER,storage_quota_mb INTEGER);
            CREATE TABLE access_keys(id INTEGER PRIMARY KEY,remaining INTEGER,duration_days INTEGER);
            CREATE TABLE redemptions(user_id INTEGER REFERENCES users(id),key_id INTEGER REFERENCES access_keys(id));
            CREATE TABLE audit(created_at INTEGER);
            INSERT INTO users VALUES(1,2,2,100);
            INSERT INTO access_keys VALUES(1,1,30);
            INSERT INTO redemptions VALUES(1,1);
            INSERT INTO audit VALUES(100);
            """)
    def execute(self,sql):
        with sqlite3.connect(self.path) as db:
            db.execute(sql)
    def test_clean(self):
        self.assertTrue(report(self.path)["ok"])
    def test_negative_quota(self):
        self.execute("UPDATE users SET quota=-1")
        self.assertEqual(report(self.path)["account_integrity_violations"]["negative_account_quotas"],1)
    def test_duplicate_redemption(self):
        self.execute("INSERT INTO redemptions VALUES(1,1)")
        self.assertFalse(report(self.path)["ok"])
        self.assertEqual(report(self.path)["account_integrity_violations"]["duplicate_redemption_pairs"],1)
    def test_orphan(self):
        self.execute("INSERT INTO redemptions VALUES(999,1)")
        self.assertEqual(report(self.path)["foreign_key_violations"],1)
    def test_missing_table(self):
        self.execute("DROP TABLE audit")
        self.assertEqual(report(self.path)["missing_tables"],["audit"])
    def test_read_only(self):
        before=self.path.read_bytes()
        report(self.path)
        self.assertEqual(before,self.path.read_bytes())
