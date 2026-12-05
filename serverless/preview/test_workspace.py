import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from test_identity import fixture, TOKEN
from workspace_api import read_summary, make_workspace_app

class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "fixture.db"
        clock = int(time.time())
        with sqlite3.connect(self.db) as conn:
            conn.executescript("CREATE TABLE users (active_until INTEGER NOT NULL, suspended INTEGER NOT NULL); CREATE TABLE audit (id INTEGER PRIMARY KEY);")
            conn.executemany("INSERT INTO users VALUES (?,?)", [(clock+3600,0),(clock-3600,0),(clock+3600,1)])
            conn.execute("INSERT INTO audit DEFAULT VALUES")
        self.expected = {"accounts":3,"active_accounts":1,"suspended_accounts":1,"audit_entries":1}
        self.data = fixture(clock)

    def test_persistent_summary(self):
        self.assertEqual(read_summary(self.db), self.expected)
        self.assertEqual(read_summary(self.db), self.expected)

    def test_owner_summary(self):
        with TestClient(make_workspace_app(TOKEN, frozenset({12345}), self.db)) as c:
            r = c.post("/summary", json={"init_data":self.data})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json(),self.expected)

    def test_non_owner(self):
        with TestClient(make_workspace_app(TOKEN, frozenset({99999}), self.db)) as c:
            self.assertEqual(c.post("/summary",json={"init_data":self.data}).status_code,403)

    def test_invalid_identity(self):
        with TestClient(make_workspace_app(TOKEN, frozenset({12345}),self.db)) as c:
            self.assertEqual(c.post("/summary",json={"init_data":"invalid"}).status_code,401)

    def test_missing_db_fails_closed(self):
        missing = self.db.with_name("missing.db")
        with TestClient(make_workspace_app(TOKEN, frozenset({12345}),missing)) as c:
            self.assertEqual(c.post("/summary",json={"init_data":self.data}).status_code,503)
        self.assertFalse(missing.exists())
