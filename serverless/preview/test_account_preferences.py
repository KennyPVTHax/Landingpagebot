import tempfile
import unittest
from pathlib import Path
from account_preferences import Preferences

class PreferencesTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"preferences.db"
        self.store=Preferences(self.path)
    def test_default_opt_out(self):
        self.assertFalse(self.store.get(200)["own_activity_notifications"])
    def test_persistence(self):
        self.store.set(200,own_activity_notifications=True,timezone="UTC")
        self.assertEqual(Preferences(self.path).get(200),{"own_activity_notifications":True,"timezone":"UTC"})
    def test_isolation(self):
        self.store.set(100,own_activity_notifications=True,timezone="UTC")
        self.assertFalse(self.store.get(200)["own_activity_notifications"])
    def test_disable(self):
        self.store.set(200,own_activity_notifications=True,timezone="UTC")
        self.store.set(200,own_activity_notifications=False,timezone="Asia/Kolkata")
        self.assertFalse(self.store.get(200)["own_activity_notifications"])
    def test_invalid_values(self):
        with self.assertRaises(ValueError):
            self.store.set(200,own_activity_notifications="true",timezone="UTC")
        with self.assertRaises(ValueError):
            self.store.set(200,own_activity_notifications=True,timezone="bad")
        with self.assertRaises(ValueError):
            self.store.get(0)
