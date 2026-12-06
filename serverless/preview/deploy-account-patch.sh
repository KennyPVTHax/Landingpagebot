#!/usr/bin/env bash
# Update the existing read-only account service and main dashboard. No provider
# credentials, release actions, or publishing endpoints are installed.
set -euo pipefail
[[ $(id -u) == 0 ]] || { echo "Run as root on the BranchWeb VPS"; exit 1; }
repo=/opt/landingpagebot
service_dir=/opt/branchweb-account
site=/var/www/landingstudio/index.html
conf=/etc/nginx/sites-available/landingstudio
py="$repo/.venv/bin/python"
systemctl is-active --quiet branchweb-account || { echo "Existing account service is not running"; exit 1; }
[[ -f "$conf" && -f "$site" && -d "$service_dir" ]]
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
git -C "$repo" fetch origin feature/railway-preview
revision=$(git -C "$repo" rev-parse FETCH_HEAD)
for f in account_portal.py account-portal.html account_preferences.py workspace_api.py identity.py miniapp-review.html test_account_portal.py; do
    git -C "$repo" show "$revision:serverless/preview/$f" > "$stage/$f"
    test -s "$stage/$f"
done
(cd "$stage" && PYTHONPATH="$repo" "$py" -m unittest test_account_portal -v)
# No live file changes occur before the regression tests pass.
backup=$(mktemp -d /root/branchweb-update.XXXXXX)
chmod 700 "$backup"
cp -a "$conf" "$backup/nginx"
cp -a "$site" "$backup/index.html"
cp -a "$service_dir" "$backup/service"
rollback() {
    echo "Deployment failed; restoring existing configuration and code." >&2
    cp -a "$backup/nginx" "$conf"
    cp -a "$backup/index.html" "$site"
    cp -a "$backup/service/." "$service_dir/"
    systemctl restart branchweb-account || true
    nginx -t && systemctl reload nginx || true
}
trap 'rollback; rm -rf "$stage"' ERR
for f in account_portal.py account-portal.html account_preferences.py workspace_api.py identity.py; do
    install -m 644 "$stage/$f" "$service_dir/$f"
done
systemctl restart branchweb-account
for attempt in {1..15}; do
    if curl -fsS http://127.0.0.1:8096/health; then break; fi
    sleep 1
done
curl -fsS http://127.0.0.1:8096/health >/dev/null
python3 - "$conf" <<'PY'
import re,sys
from pathlib import Path
p=Path(sys.argv[1])
s=p.read_text()
blocks=[m for m in re.finditer(r"(?ms)^server\s*\{.*?^\}",s)
        if re.search(r"listen\s+[^;]*\b443\b",m.group()) and "studio.nemesispanel.shop" in m.group()]
if len(blocks)!=1:
    raise SystemExit("HTTPS server block not uniquely identified")
b=blocks[0]
if not re.search(r"location\s+(?:\^~\s+)?/account/\s*\{",b.group()):
    i=s.index("{",b.start())+1
    s=s[:i]+"""
    location ^~ /account/ {
        proxy_pass http://127.0.0.1:8096/;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        client_max_body_size 32k;
    }
"""+s[i:]
    p.write_text(s)
PY
nginx -t
systemctl reload nginx
install -m 644 "$stage/miniapp-review.html" "$site.new"
mv "$site.new" "$site"
curl -fsS https://studio.nemesispanel.shop/account/health
printf '\n'
status=$(curl -sS -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d '{"init_data":"invalid"}' https://studio.nemesispanel.shop/account/api/account)
[[ "$status" == 401 ]]
trap - ERR
echo "BranchWeb account patch deployed: $revision"
echo "Backup: $backup"
