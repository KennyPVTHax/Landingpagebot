"""Disposable-database tests for account-only key administration."""
import tempfile
import unittest
from pathlib import Path
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from release_manager.models import AccessKey, Audit, Base
from release_manager.security import now
from access_key_admin import list_keys, revoke_key

class KeyAdminTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        engine = create_engine("sqlite:///" + str(Path(tmp.name)/"keys.db"))
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.sessions = sessionmaker(engine)
        self.owners = frozenset({100})
        with self.sessions.begin() as s:
            s.add(AccessKey(id=1,key_hash="a"*64,duration_days=30,quota=2,remaining=3,expires_at=now()+86400))
    def test_inventory_masks_secret(self):
        row=list_keys(self.sessions,100,self.owners)[0]
        self.assertEqual(row["remaining"],3)
        self.assertNotIn("key_hash",row)
    def test_revoke_and_audit(self):
        self.assertTrue(revoke_key(self.sessions,100,self.owners,1))
        self.assertEqual(list_keys(self.sessions,100,self.owners)[0]["remaining"],0)
        with self.sessions() as s:
            self.assertEqual(s.scalar(select(Audit)).action,"revoke_key")
    def test_non_owner_denied(self):
        with self.assertRaises(PermissionError):
            revoke_key(self.sessions,200,self.owners,1)
        with self.assertRaises(PermissionError):
            list_keys(self.sessions,200,self.owners)
        self.assertEqual(list_keys(self.sessions,100,self.owners)[0]["remaining"],3)
    def test_idempotent(self):
        self.assertTrue(revoke_key(self.sessions,100,self.owners,1))
        self.assertFalse(revoke_key(self.sessions,100,self.owners,1))
        with self.sessions() as s:
            self.assertEqual(len(s.scalars(select(Audit)).all()),1)
    def test_missing_key(self):
        with self.assertRaises(LookupError):
            revoke_key(self.sessions,100,self.owners,999)
