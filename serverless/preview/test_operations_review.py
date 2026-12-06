"""Disposable-fixture tests for offline operations review."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from operations_review import account_summary, backup_rehearsal, readiness

class OperationsReviewTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"accounts.db"
        with sqlite3.connect(self.path) as db:
            db.executescript("""
            CREATE TABLE users(id INTEGER PRIMARY KEY, quota INTEGER, apk_quota INTEGER, storage_quota_mb INTEGER, active_until INTEGER, suspended INTEGER);
            CREATE TABLE access_keys(id INTEGER PRIMARY KEY, remaining INTEGER, duration_days INTEGER, expires_at INTEGER);
            CREATE TABLE redemptions(user_id INTEGER REFERENCES users(id), key_id INTEGER REFERENCES access_keys(id));
            CREATE TABLE audit(action TEXT, created_at INTEGER, description TEXT);
            INSERT INTO users VALUES(1,2,2,100,9999999999,0),(2,2,2,100,1,0),(3,2,2,100,9999999999,1);
            INSERT INTO access_keys VALUES(1,1,30,9999999999),(2,0,30,9999999999);
            INSERT INTO redemptions VALUES(1,1);
            INSERT INTO audit VALUES('issue',100,'private fixture'),('redeem',100,'private fixture'),('custom',100,'private fixture');
            """)
    def test_account_totals(self):
        self.assertEqual(account_summary(self.path,clock=100)["accounts"],{"total":3,"active":1,"suspended":1,"expired":1})
    def test_available_key_count(self):
        self.assertEqual(account_summary(self.path,clock=100)["available_keys"],1)
    def test_audit_aggregation(self):
        s=account_summary(self.path,clock=100)
        self.assertEqual(s["audit_action_counts"]["issue"],1)
        self.assertEqual(s["audit_action_counts"]["other"],1)
        self.assertNotIn("private fixture",str(s))
    def test_disposable_backup(self):
        before=self.path.read_bytes()
        r=backup_rehearsal(self.path)
        self.assertTrue(r["ok"])
        self.assertEqual(r["snapshot_counts"]["users"],3)
        self.assertEqual(self.path.read_bytes(),before)
    def test_combined_readiness(self):
        r=readiness(self.path,rehearse=True)
        self.assertTrue(r["ok"])
        self.assertTrue(r["backup_rehearsal"]["ok"])
    def test_bad_integrity_blocks_rehearsal(self):
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE users SET quota=-1 WHERE id=1")
        r=readiness(self.path,rehearse=True)
        self.assertFalse(r["ok"])
        self.assertNotIn("backup_rehearsal",r)
    def test_missing_database_not_created(self):
        missing=self.path.with_name("missing.db")
        with self.assertRaises(FileNotFoundError):
            readiness(missing)
        self.assertFalse(missing.exists())
