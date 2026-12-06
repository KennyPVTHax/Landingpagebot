"""Private, read-only HTML database health report for an administrator.

Reads the existing SQLite account database through account_integrity.report.
Writes a standalone report to a NEW file with mode 0600. It is not an HTTP
service, does not expose records or secrets, and must not be put in a web root.
"""
import argparse
import html
import os
from pathlib import Path
import sqlite3
import sys
from datetime import datetime, timezone
from account_integrity import report

def render(result):
    def esc(value):
        return html.escape(str(value),quote=True)
    status = "PASS" if result.get("ok") is True else "REVIEW REQUIRED"
    sections=[]
    for label, key in (("Database row counts","row_counts"),("Integrity violations","account_integrity_violations")):
        values=result.get(key,{})
        rows="".join("<tr><th scope='row'>"+esc(k.replace("_"," "))+"</th><td>"+esc(v)+"</td></tr>" for k,v in values.items())
        sections.append("<section><h2>"+esc(label)+"</h2><table>"+rows+"</table></section>")
    missing=result.get("missing_tables",[])
    extra=("<p>Missing tables: "+esc(", ".join(missing))+"</p>") if missing else ""
    return """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Private account database health</title><style>
body{font:16px/1.6 system-ui,sans-serif;background:#111827;color:#e5e7eb;margin:0}
main{max-width:760px;margin:auto;padding:24px}section{background:#1f2937;border-radius:12px;padding:20px;margin:16px 0}
table{width:100%;border-collapse:collapse}th{text-align:left;font-weight:500}td{text-align:right;font-variant-numeric:tabular-nums}th,td{padding:9px;border-bottom:1px solid #374151}
small{color:#cbd5e1}h2{font-size:1.15rem}
</style></head><body><main><h1>Account database health</h1><small>Private snapshot. No live traffic or individual account data.</small>"""+(
"<section><h2>"+esc(status)+"</h2><p>Generated: "+esc(datetime.now(timezone.utc).isoformat())+"</p><p>SQLite integrity: "+esc(result.get("sqlite_integrity_ok","not checked"))+"</p><p>Foreign-key violations: "+esc(result.get("foreign_key_violations","not checked"))+"</p>"+extra+"</section>"
)+"".join(sections)+"</main></body></html>"

def write_report(database, destination):
    result=report(database)
    page=render(result)
    destination=Path(destination)
    # Exclusive creation avoids overwriting an existing report or symlink.
    fd=os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w",encoding="utf-8") as f:
        f.write(page)
    return result["ok"]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("database")
    p.add_argument("destination")
    a=p.parse_args()
    try:
        ok=write_report(a.database,a.destination)
    except (OSError,ValueError,sqlite3.Error):
        print("Report not written: database unavailable, incompatible schema or output exists.",file=sys.stderr)
        return 2
    print("Private database health report written.")
    return 0 if ok else 1

if __name__=="__main__":
    raise SystemExit(main())
