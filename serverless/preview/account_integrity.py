"""Read-only SQLite account integrity report.

Checks an existing database without creating tables, modifying data, returning
account identifiers or exposing credentials. No network access.
"""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

CHECKS = {
    "negative_account_quotas": "SELECT count(*) FROM users WHERE quota < 0 OR apk_quota < 0 OR storage_quota_mb < 0",
    "negative_key_uses": "SELECT count(*) FROM access_keys WHERE remaining < 0",
    "invalid_key_duration": "SELECT count(*) FROM access_keys WHERE duration_days < 1",
    "duplicate_redemption_pairs": "SELECT count(*) FROM (SELECT user_id,key_id FROM redemptions GROUP BY user_id,key_id HAVING count(*) > 1)",
    "orphan_redemptions": "SELECT count(*) FROM redemptions r LEFT JOIN users u ON u.id=r.user_id LEFT JOIN access_keys k ON k.id=r.key_id WHERE u.id IS NULL OR k.id IS NULL",
    "invalid_audit_timestamps": "SELECT count(*) FROM audit WHERE created_at <= 0",
}
REQUIRED = {"users","access_keys","redemptions","audit"}

def report(path):
    path=Path(path).resolve(strict=True)
    if not path.is_file():
        raise ValueError("Database must be a file")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing=sorted(REQUIRED-tables)
        if missing:
            return {"ok":False,"missing_tables":missing}
        quick=db.execute("PRAGMA quick_check").fetchall()==[("ok",)]
        foreign=len(db.execute("PRAGMA foreign_key_check").fetchall())
        counts={name:db.execute(sql).fetchone()[0] for name,sql in CHECKS.items()}
        totals={t:db.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in sorted(REQUIRED)}
        return {"ok":quick and foreign==0 and not any(counts.values()),
                "sqlite_integrity_ok":quick,"foreign_key_violations":foreign,
                "account_integrity_violations":counts,"row_counts":totals}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    args=parser.parse_args()
    try:
        result=report(args.database)
    except (OSError,ValueError,sqlite3.Error):
        result={"ok":False,"error":"Database unavailable or schema incompatible"}
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result["ok"] else 1)
