"""Offline BranchWeb account database review, with no server or provider access.

Reports aggregate integrity, account state and audit action counts. Can rehearse
a SQLite backup/restore entirely in a temporary private directory. No live
records, credentials, URLs or per-user activity are printed.
"""
import argparse
import json
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

from account_integrity import report

def readonly(path):
    path=Path(path).resolve(strict=True)
    if not path.is_file():
        raise ValueError("Existing database required")
    return sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=5)

def account_summary(path, *, clock=None):
    clock=int(time.time()) if clock is None else clock
    with closing(readonly(path)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        total,active,suspended,expired=db.execute(
            """SELECT count(*),
            coalesce(sum(CASE WHEN suspended=0 AND active_until>? THEN 1 ELSE 0 END),0),
            coalesce(sum(CASE WHEN suspended=1 THEN 1 ELSE 0 END),0),
            coalesce(sum(CASE WHEN suspended=0 AND active_until<=? THEN 1 ELSE 0 END),0)
            FROM users""",(clock,clock)).fetchone()
        keys=db.execute("SELECT count(*) FROM access_keys WHERE remaining>0 AND expires_at>?",(clock,)).fetchone()[0]
        # Count only well-known administrative actions, not descriptions or actors.
        actions=("issue","redeem","grant","setexpiry","suspend","revoke_key")
        audit={action:db.execute("SELECT count(*) FROM audit WHERE action=?",(action,)).fetchone()[0] for action in actions}
        audit["other"]=db.execute("SELECT count(*) FROM audit").fetchone()[0]-sum(audit.values())
        return {"accounts":{"total":total,"active":active,"suspended":suspended,"expired":expired},
                "available_keys":keys,"audit_action_counts":audit}

def backup_rehearsal(path):
    """Copy a consistent snapshot to disposable private storage, then verify it."""
    with tempfile.TemporaryDirectory(prefix="branchweb-db-rehearsal-") as tmp:
        dest=Path(tmp)/"snapshot.sqlite"
        with closing(readonly(path)) as source, closing(sqlite3.connect(dest)) as target:
            source.backup(target,pages=128,sleep=.05)
        dest.chmod(0o600)
        check=report(dest)
        return {"ok":check["ok"],"snapshot_counts":check.get("row_counts",{}),
                "mode":"temporary snapshot; no production restore performed"}

def readiness(path, *, rehearse=False):
    integrity=report(path)
    result={"integrity":integrity,"ok":integrity["ok"],
            "mode":"offline account database review"}
    if integrity["ok"]:
        result["summary"]=account_summary(path)
        if rehearse:
            result["backup_rehearsal"]=backup_rehearsal(path)
            result["ok"]=result["ok"] and result["backup_rehearsal"]["ok"]
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("database",type=Path)
    p.add_argument("--rehearse",action="store_true")
    args=p.parse_args()
    try:
        result=readiness(args.database,rehearse=args.rehearse)
    except (OSError,sqlite3.Error,ValueError):
        result={"ok":False,"error":"Existing compatible database required"}
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result["ok"] else 1)
