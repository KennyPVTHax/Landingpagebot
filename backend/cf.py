"""
cf.py — Cloudflare Pages deploy + D1 helpers
"""
import httpx
import re
import string
import random
import zipfile
import io
import json
from config import CF_ACCOUNTS as _CF_ACCOUNTS_ENV


def _cf_accounts():
    """Lazy-load CF accounts: DB first, .env fallback."""
    try:
        import db as _db
        raw = _db.get_config("cf_accounts")
        if raw:
            return json.loads(raw)
    except Exception:
        pass
    return _CF_ACCOUNTS_ENV


# Keep CF_ACCOUNTS as a property-like accessor for backwards compat
def _get_cf(idx: int) -> dict:
    accs = _cf_accounts()
    return accs[idx]


def _headers(api_token: str) -> dict:
    return {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json",
    }


def _slug() -> str:
    """Random 8-char subdomain slug."""
    chars = string.ascii_lowercase + string.digits
    return "".join(random.choices(chars, k=8))


def build_page_html(title: str, apk_url: str, page_id: int,
                    notify_url: str, view_url: str = "") -> str:
    """
    Returns the HTML for the landing page.
    notify_url: POST on APK download click.
    view_url:   POST on page load (view tracking).
    """
    view_script = ""
    if view_url:
        view_script = f"""
  fetch("{view_url}",{{method:"POST",keepalive:true,
    headers:{{"Content-Type":"application/json"}},
    body:JSON.stringify({{page_id:{page_id}}})
  }}).catch(()=>{{}});"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
  *{{box-sizing:border-box;margin:0;padding:0}}
  body{{min-height:100vh;display:flex;align-items:center;justify-content:center;
       background:#0f0f0f;font-family:system-ui,sans-serif;color:#fff;padding:24px}}
  .card{{background:#1a1a1a;border-radius:16px;padding:40px 32px;max-width:420px;
         width:100%;text-align:center;box-shadow:0 8px 32px rgba(0,0,0,.5)}}
  h1{{font-size:1.6rem;margin-bottom:8px}}
  p{{color:#aaa;font-size:.95rem;margin-bottom:28px}}
  .btn{{display:inline-block;background:#2563eb;color:#fff;padding:14px 32px;
        border-radius:10px;font-size:1rem;font-weight:600;text-decoration:none;
        transition:background .2s}}
  .btn:hover{{background:#1d4ed8}}
  .note{{margin-top:16px;font-size:.8rem;color:#555}}
</style>
</head>
<body>
<div class="card">
  <h1>📱 {title}</h1>
  <p>Tap the button below to download the app.</p>
  <a class="btn" href="{apk_url}" id="dl"
     onclick="notifyDl()">⬇ Install APK</a>
  <p class="note">Enable "Install unknown apps" in settings.</p>
</div>
<script>
(function(){{
  // View tracking on page load{view_script}
}})();
function notifyDl(){{
  fetch("{notify_url}",{{method:"POST",keepalive:true,
    headers:{{"Content-Type":"application/json"}},
    body:JSON.stringify({{page_id:{page_id}}})
  }}).catch(()=>{{}});
}}
</script>
</body>
</html>
"""


def _make_zip(html: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("index.html", html)
    return buf.getvalue()


async def cf_deploy_page(
    cf_idx: int,
    title: str,
    apk_url: str,
    page_id: int,
    notify_base_url: str,
) -> dict:
    """
    Deploy a Cloudflare Pages site.
    Returns {"subdomain": ..., "url": ..., "project_name": ...}
    """
    cf = _get_cf(cf_idx)
    api_token   = cf["api_token"]
    account_id  = cf["account_id"]
    pages_proj  = cf["pages_project"]   # base project name; we suffix with slug
    public_origin = cf.get("public_origin", "")

    slug          = _slug()
    project_name  = f"{pages_proj}-{slug}"
    notify_url    = f"{notify_base_url}/download_notify"
    view_url      = f"{notify_base_url}/view_notify"

    html = build_page_html(title, apk_url, page_id, notify_url, view_url)
    zip_bytes = _make_zip(html)

    async with httpx.AsyncClient(timeout=60) as client:
        # 1. Create Pages project
        r = await client.post(
            f"https://api.cloudflare.com/client/v4/accounts/{account_id}/pages/projects",
            headers=_headers(api_token),
            json={
                "name": project_name,
                "production_branch": "main",
            },
        )
        r.raise_for_status()

        # 2. Upload deployment (direct upload)
        r2 = await client.post(
            f"https://api.cloudflare.com/client/v4/accounts/{account_id}/pages/projects/{project_name}/deployments",
            headers={"Authorization": f"Bearer {api_token}"},
            files={"file": ("site.zip", zip_bytes, "application/zip")},
        )
        r2.raise_for_status()
        deploy_data = r2.json()

    # CF production URL is project_name.pages.dev
    return slug, project_name


async def cf_delete_page(cf_idx: int, project_name: str):
    cf = _get_cf(cf_idx)
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.delete(
            f"https://api.cloudflare.com/client/v4/accounts/{cf['account_id']}/pages/projects/{project_name}",
            headers=_headers(cf["api_token"]),
        )
        # 404 is fine — already gone
        if r.status_code not in (200, 404):
            r.raise_for_status()


async def cf_d1_insert(cf_idx: int, page_id: int, subdomain: str, apk_url: str):
    """Write a row to D1 (optional metadata store)."""
    cf = _get_cf(cf_idx)
    if not cf.get("d1_id"):
        return  # D1 not configured for this account

    async with httpx.AsyncClient(timeout=30) as client:
        await client.post(
            f"https://api.cloudflare.com/client/v4/accounts/{cf['account_id']}/d1/database/{cf['d1_id']}/query",
            headers=_headers(cf["api_token"]),
            json={
                "sql": "INSERT OR REPLACE INTO pages (page_id, subdomain, apk_url) VALUES (?,?,?)",
                "params": [page_id, subdomain, apk_url],
            },
        )


async def cf_worker_deploy(cf_idx: int, project_name: str, notify_internal_url: str):
    """
    Deploy / update a lightweight CF Worker that proxies download notifications.
    Optional — only if worker_name is configured.
    """
    cf = _get_cf(cf_idx)
    if not cf.get("worker_name"):
        return

    worker_script = f"""
export default {{
  async fetch(request, env) {{
    if (request.method !== "POST") return new Response("ok");
    const body = await request.json().catch(()=>({{}}));
    await fetch("{notify_internal_url}", {{
      method: "POST",
      headers: {{"Content-Type":"application/json","X-Internal-Token": env.INTERNAL_TOKEN}},
      body: JSON.stringify(body),
    }}).catch(()=>{{}});
    return new Response("ok");
  }}
}};
""".strip()

    async with httpx.AsyncClient(timeout=30) as client:
        await client.put(
            f"https://api.cloudflare.com/client/v4/accounts/{cf['account_id']}/workers/scripts/{cf['worker_name']}",
            headers={"Authorization": f"Bearer {cf['api_token']}"},
            content=worker_script.encode(),
            headers_update={"Content-Type": "application/javascript"},
        )
