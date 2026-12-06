"""BranchWeb private operations dashboard.

Read-only aggregate account and database health. Loopback only; access via SSH
forwarding. No Telegram credentials, provider configuration, publishing,
download tracking or account mutation. Never reverse-proxy this service.
"""
import argparse
import base64
import hmac
import html
import secrets
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from account_integrity import report
from workspace_api import read_summary

def snapshot(path):
    health = report(path)
    return {"integrity": health, "accounts": read_summary(path) if health["ok"] else {}}

def render(data):
    def e(v):
        return html.escape(str(v), quote=True)
    accounts = data.get("accounts", {})
    health = data.get("integrity", {})
    metrics = "".join("<div class='metric'><small>"+e(k.replace("_"," ").title())+"</small><strong>"+e(v)+"</strong></div>" for k,v in accounts.items())
    checks = "".join("<tr><th>"+e(k.replace("_"," "))+"</th><td>"+e(v)+"</td></tr>" for k,v in health.get("account_integrity_violations",{}).items())
    status = "Healthy" if health.get("ok") else "Review required"
    return """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>BranchWeb | Operations</title>
<style>body{font:15px/1.55 system-ui,sans-serif;background:#101114;color:#f4f5f7;margin:0}main{max-width:720px;margin:auto;padding:24px}h1{letter-spacing:-1px}small,p{color:#a4a8b4}section{border:1px solid #2b2e35;background:#181a1f;border-radius:12px;padding:18px;margin:16px 0}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.metric{border:1px solid #2b2e35;padding:16px;border-radius:9px}strong{display:block;font-size:28px}table{width:100%;border-collapse:collapse}th,td{border-bottom:1px solid #2b2e35;padding:10px;text-align:left}td{text-align:right}a{color:#9bb5ff}</style></head>
<body><main><h1>BranchWeb <small>Operations</small></h1><p>Private, read-only account database. No publishing functions.</p><a href="/">Refresh from database</a><section><h2>Account overview</h2><div class="grid">"""+metrics+"""</div></section><section><h2>Database health</h2><p>"""+e(status)+"""</p><p>Foreign-key violations: """+e(health.get("foreign_key_violations","Not checked"))+"""</p><table>"""+checks+"""</table></section><p>Live visitor and download statistics are not connected.</p></main></body></html>"""

def handler_for(database, password):
    expected = "Basic " + base64.b64encode(("admin:"+password).encode()).decode()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def respond(self, status, body, challenge=False):
            self.send_response(status)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            if challenge:
                self.send_header("WWW-Authenticate",'Basic realm="BranchWeb private operations"')
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def do_GET(self):
            if self.headers.get("Host") not in ("127.0.0.1:8097","localhost:8097"):
                self.respond(400,b"Invalid host")
                return
            if not hmac.compare_digest(self.headers.get("Authorization","").encode(),expected.encode()):
                self.respond(401,b"Authentication required",True)
                return
            if self.path != "/":
                self.respond(404,b"Not found")
                return
            try:
                data=snapshot(database)
            except (OSError,ValueError,sqlite3.Error):
                self.respond(503,b"Database unavailable or incompatible")
                return
            self.respond(200 if data["integrity"]["ok"] else 503,render(data).encode())
    return Handler

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("database",type=Path)
    args=p.parse_args()
    if not args.database.is_file():
        p.error("Existing SQLite database required; no database will be created.")
    password=secrets.token_urlsafe(24)
    with ThreadingHTTPServer(("127.0.0.1",8097),handler_for(args.database,password)) as server:
        print("Private operations URL: http://127.0.0.1:8097",flush=True)
        print("Username: admin",flush=True)
        print("Temporary password (do not share): "+password,flush=True)
        server.serve_forever()

if __name__=="__main__":
    main()
