"""Persistent non-secret account preferences for standalone local evaluation.

No public HTTP endpoints, provider credentials, tracking or messaging delivery.
The caller must derive actor_id from a verified identity before use.
"""
import sqlite3
from contextlib import closing
from pathlib import Path

DEFAULTS={"own_activity_notifications":False,"timezone":"Asia/Kolkata"}
TIMEZONES={"Asia/Kolkata","UTC"}

class Preferences:
    def __init__(self, database):
        self.path=Path(database)
        with closing(self._connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS account_preferences (
                actor_id INTEGER PRIMARY KEY CHECK(actor_id>0),
                own_activity_notifications INTEGER NOT NULL DEFAULT 0 CHECK(own_activity_notifications IN (0,1)),
                timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata' CHECK(timezone IN ('Asia/Kolkata','UTC'))
            )""")
    def _connect(self):
        return sqlite3.connect(self.path,timeout=5)
    @staticmethod
    def _actor(actor_id):
        if type(actor_id) is not int or actor_id<=0:
            raise ValueError("Invalid account")
        return actor_id
    def get(self,actor_id):
        actor_id=self._actor(actor_id)
        with closing(self._connect()) as db:
            row=db.execute("SELECT own_activity_notifications,timezone FROM account_preferences WHERE actor_id=?",(actor_id,)).fetchone()
        return dict(DEFAULTS) if row is None else {"own_activity_notifications":bool(row[0]),"timezone":row[1]}
    def set(self,actor_id,*,own_activity_notifications,timezone):
        actor_id=self._actor(actor_id)
        if type(own_activity_notifications) is not bool or timezone not in TIMEZONES:
            raise ValueError("Invalid preference")
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO account_preferences(actor_id,own_activity_notifications,timezone) VALUES (?,?,?) "
                       "ON CONFLICT(actor_id) DO UPDATE SET own_activity_notifications=excluded.own_activity_notifications,timezone=excluded.timezone",
                       (actor_id,int(own_activity_notifications),timezone))
        return self.get(actor_id)
