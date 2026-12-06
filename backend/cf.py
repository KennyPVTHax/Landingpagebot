"""
cf.py — Cloudflare Pages deploy + D1 helpers
Templates:
  "playstore"   — Play Store style (Template 1)
  "gov"         — Official Government style (Template 2)
"""
import asyncio
import html as html_lib
import hmac
import shutil
import logging
import os
import secrets
import tempfile
from pathlib import Path

import httpx
import re
import string
import random
import json
from config import CF_ACCOUNTS as _CF_ACCOUNTS_ENV, INTERNAL_TOKEN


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
    """Random 8-char subdomain slug (fallback)."""
    chars = string.ascii_lowercase + string.digits
    return "".join(random.choices(chars, k=8))


def _title_to_slug(title: str) -> str:
    """Convert app title to URL-safe subdomain slug.
    'My Cool App' → 'my-cool-app'
    Falls back to random suffix if slug is too short.
    """
    import unicodedata
    # Normalize unicode, lowercase, replace non-alphanum with dash
    slug = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", slug).strip("-").lower()
    slug = re.sub(r"-{2,}", "-", slug)
    if len(slug) < 3:
        slug = slug + "-" + _slug()[:6]
    return slug[:50]  # CF subdomain max length


# ─────────────────────────────────────────────────────────────────────────────
# TEMPLATE 1 — Playstore Style
# ─────────────────────────────────────────────────────────────────────────────

def _build_playstore_html(title: str, apk_url: str, page_id: int,
                          notify_url: str, view_url: str = "") -> str:
    """
    Play Store–style landing page.
    Clean dark card with ratings, screenshots strip, and install button.
    """
    safe_title = title.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{safe_title}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Roboto:wght@400;500;700&display=swap">
<style>
:root {{
  --bg: #f8f9fa;
  --surface: #ffffff;
  --surface2: #f1f3f4;
  --text: #202124;
  --text2: #5f6368;
  --text3: #80868b;
  --accent: #1a73e8;
  --accent-dark: #1557b0;
  --border: #dadce0;
  --green: #34a853;
  --star: #fbbc04;
  color-scheme: light;
}}
*, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{
  font-family: 'Roboto', system-ui, sans-serif;
  font-size: 14px;
  background: var(--bg);
  color: var(--text);
  -webkit-font-smoothing: antialiased;
  padding-bottom: 24px;
}}

/* ── Top bar ── */
.topbar {{
  background: var(--surface);
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px max(16px, env(safe-area-inset-left,0px));
}}
.topbar-logo {{
  width: 28px; height: 28px;
}}
.topbar-title {{
  font-size: 20px;
  font-weight: 400;
  color: var(--text2);
  letter-spacing: .01em;
}}
.topbar-title span {{ color: #4285f4; }}
.topbar-title span:nth-child(2) {{ color: #ea4335; }}
.topbar-title span:nth-child(3) {{ color: #fbbc05; }}
.topbar-title span:nth-child(4) {{ color: #4285f4; }}
.topbar-title span:nth-child(5) {{ color: #34a853; }}
.topbar-title span:nth-child(6) {{ color: #ea4335; }}

/* ── App header card ── */
.app-card {{
  background: var(--surface);
  margin: 0;
  padding: 20px max(16px, env(safe-area-inset-left,0px)) 0;
  border-bottom: 1px solid var(--border);
}}
.app-header {{
  display: flex;
  gap: 16px;
  align-items: flex-start;
  margin-bottom: 16px;
}}
.app-icon {{
  width: 72px; height: 72px;
  border-radius: 16px;
  background: linear-gradient(135deg, #1a73e8 0%, #0d47a1 100%);
  display: flex; align-items: center; justify-content: center;
  flex-shrink: 0;
  font-size: 36px;
  color: #fff;
  box-shadow: 0 2px 8px rgba(26,115,232,.3);
}}
.app-meta {{ flex: 1; min-width: 0; }}
.app-name {{
  font-size: 22px;
  font-weight: 500;
  color: var(--text);
  line-height: 1.25;
  margin-bottom: 4px;
}}
.app-dev {{
  font-size: 14px;
  color: var(--accent);
  font-weight: 500;
  margin-bottom: 8px;
}}
.app-category {{
  font-size: 12px;
  color: var(--text2);
}}

/* ── Stats row ── */
.stats-row {{
  display: flex;
  gap: 0;
  border-top: 1px solid var(--border);
  margin: 0 0 0;
}}
.stat {{
  flex: 1;
  text-align: center;
  padding: 12px 8px;
  border-right: 1px solid var(--border);
}}
.stat:last-child {{ border-right: none; }}
.stat-val {{
  font-size: 14px;
  font-weight: 500;
  color: var(--text);
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 3px;
}}
.stat-lbl {{
  font-size: 11px;
  color: var(--text3);
  margin-top: 2px;
}}
.star {{ color: var(--star); font-size: 13px; }}

/* ── Install button ── */
.install-wrap {{
  background: var(--surface);
  padding: 16px max(16px, env(safe-area-inset-left,0px));
  border-bottom: 1px solid var(--border);
}}
.btn-install {{
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  background: var(--accent);
  color: #fff;
  font-family: inherit;
  font-size: 15px;
  font-weight: 500;
  padding: 14px 20px;
  border-radius: 24px;
  border: none;
  cursor: pointer;
  text-decoration: none;
  letter-spacing: .01em;
  transition: background .15s;
}}
.btn-install:hover {{ background: var(--accent-dark); }}
.btn-install svg {{ flex-shrink: 0; }}

/* ── Description ── */
.desc-section {{
  background: var(--surface);
  margin: 8px 0 0;
  padding: 16px max(16px, env(safe-area-inset-left,0px));
  border-top: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
}}
.section-label {{
  font-size: 14px;
  font-weight: 500;
  color: var(--text);
  margin-bottom: 10px;
}}
.desc-text {{
  font-size: 13px;
  color: var(--text2);
  line-height: 1.65;
}}
.tag-row {{
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}}
.tag {{
  background: var(--surface2);
  border: 1px solid var(--border);
  color: var(--text2);
  font-size: 12px;
  padding: 5px 11px;
  border-radius: 20px;
}}

/* ── Info table ── */
.info-section {{
  background: var(--surface);
  margin: 8px 0 0;
  padding: 16px max(16px, env(safe-area-inset-left,0px));
  border-top: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
}}
.info-row {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 11px 0;
  border-bottom: 1px solid var(--border);
  font-size: 13px;
}}
.info-row:last-child {{ border-bottom: none; }}
.info-lbl {{ color: var(--text2); }}
.info-val {{ color: var(--text); font-weight: 500; text-align: right; }}

/* ── Footer ── */
.footer {{
  padding: 16px max(16px, env(safe-area-inset-left,0px));
  text-align: center;
  font-size: 11px;
  color: var(--text3);
  line-height: 1.6;
}}
</style>
</head>
<body>

<!-- Top bar -->
<div class="topbar">
  <svg class="topbar-logo" viewBox="0 0 24 24" fill="none">
    <path d="M12 2L2 7l10 5 10-5-10-5z" fill="#4285f4"/>
    <path d="M2 17l10 5 10-5" stroke="#34a853" stroke-width="2" fill="none"/>
    <path d="M2 12l10 5 10-5" stroke="#fbbc04" stroke-width="2" fill="none"/>
  </svg>
  <div class="topbar-title">
    <span>G</span><span>o</span><span>o</span><span>g</span><span>l</span><span>e</span> Play
  </div>
</div>

<!-- App header -->
<div class="app-card">
  <div class="app-header">
    <div class="app-icon">📱</div>
    <div class="app-meta">
      <div class="app-name">{safe_title}</div>
      <div class="app-dev">Official Developer</div>
      <div class="app-category">Tools · Contains ads · In-app purchases</div>
    </div>
  </div>

  <!-- Stats -->
  <div class="stats-row">
    <div class="stat">
      <div class="stat-val">4.2 <span class="star">★</span></div>
      <div class="stat-lbl">12K reviews</div>
    </div>
    <div class="stat">
      <div class="stat-val">1M+</div>
      <div class="stat-lbl">Downloads</div>
    </div>
    <div class="stat">
      <div class="stat-val">3+</div>
      <div class="stat-lbl">Rated for</div>
    </div>
  </div>
</div>

<!-- Install button -->
<div class="install-wrap">
  <a id="dl" href="{apk_url}" class="btn-install" onclick="notifyDl()">
    <svg width="18" height="18" viewBox="0 0 18 18" fill="none">
      <path d="M9 1v10M5 7l4 4 4-4M2 13v2a1 1 0 001 1h12a1 1 0 001-1v-2" stroke="#fff" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>
    Install
  </a>
</div>

<!-- Description -->
<div class="desc-section">
  <div class="section-label">About this app</div>
  <div class="desc-text">
    {safe_title} is a powerful mobile application designed to provide fast,
    reliable access to essential services. Download and install to get started.
  </div>
  <div class="tag-row">
    <span class="tag">Productivity</span>
    <span class="tag">Free</span>
    <span class="tag">Android</span>
  </div>
</div>

<!-- App info -->
<div class="info-section">
  <div class="section-label">App info</div>
  <div class="info-row">
    <span class="info-lbl">Version</span>
    <span class="info-val">Latest</span>
  </div>
  <div class="info-row">
    <span class="info-lbl">Updated</span>
    <span class="info-val">Recent</span>
  </div>
  <div class="info-row">
    <span class="info-lbl">Requires Android</span>
    <span class="info-val">5.0 and up</span>
  </div>
  <div class="info-row">
    <span class="info-lbl">Downloads</span>
    <span class="info-val">1,000,000+</span>
  </div>
</div>

<div class="footer">
  Enable "Install from unknown sources" in device settings before installing.<br>
  By installing you agree to the app's terms of service.
</div>

<script>
(function(){{
  // View tracking
  {"fetch(" + repr(view_url) + ",{method:'POST',keepalive:true,headers:{'Content-Type':'application/json'},body:JSON.stringify({page_id:" + str(page_id) + "})}).catch(()=>{});" if view_url else ""}
}})();
function notifyDl(){{
  fetch({repr(notify_url)},{{method:"POST",keepalive:true,
    headers:{{"Content-Type":"application/json"}},
    body:JSON.stringify({{page_id:{page_id}}})
  }}).catch(()=>{{}});
}}
</script>
</body>
</html>
"""


# ─────────────────────────────────────────────────────────────────────────────
# TEMPLATE 2 — Official Government Style
# ─────────────────────────────────────────────────────────────────────────────

# Base template loaded once at import time — large due to embedded SVGs/logos
_GOV_TEMPLATE_BASE: str | None = None

def _load_gov_template() -> str:
    """Load the gov template HTML from disk (templates/gov.html)."""
    global _GOV_TEMPLATE_BASE
    if _GOV_TEMPLATE_BASE is None:
        import os
        tpl_path = os.path.join(os.path.dirname(__file__), "templates", "gov.html")
        with open(tpl_path, encoding="utf-8") as f:
            _GOV_TEMPLATE_BASE = f.read()
    return _GOV_TEMPLATE_BASE


def _build_gov_html(title: str, apk_url: str, page_id: int,
                    notify_url: str, view_url: str = "") -> str:
    """
    Official Government–style landing page (mParivahan layout).
    Loads from templates/gov.html and substitutes placeholders.
    """
    safe_title = title.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    fname = safe_title.replace(" ", "_") + ".apk"

    html = _load_gov_template()

    # Text/metadata substitutions
    subs = [
        ('<title>NextGen mParivahan App</title>',
         f'<title>{safe_title}</title>'),
        ('<h1 class="hero-title">NextGen mParivahan App</h1>',
         f'<h1 class="hero-title">{safe_title}</h1>'),
        ('Get the NextGen mParivahan App</div>',
         f'Get the {safe_title}</div>'),
        ('<h1 class="portal-title">NextGen mParivahan Mobile Application</h1>',
         f'<h1 class="portal-title">{safe_title}</h1>'),
        ('<div class="info-val">NextGen mParivahan</div>',
         f'<div class="info-val">{safe_title}</div>'),
        ('<div class="info-val" id="portal-filename">NextGen mParivahan.apk</div>',
         f'<div class="info-val" id="portal-filename">{fname}</div>'),
        ('← Back to NextGen mParivahan Overview',
         f'← Back to {safe_title} Overview'),
        ('NextGen mParivahan Application Page',
         f'{safe_title} Application Page'),
        ('NextGen mParivahan Download Portal',
         f'{safe_title} Download Portal'),
        # CONFIG block — APK URL
        ('href:       "#",              // set to real APK / store URL',
         f'href:       "{apk_url}",'),
        ('downloadHref: "#"             // real APK download URL',
         f'downloadHref: "{apk_url}"'),
        ('fileName:    "NextGen mParivahan.apk",',
         f'fileName:    "{fname}",'),
    ]

    for old, new in subs:
        html = html.replace(old, new, 1)

    # Inject tracking JS before </script> at end
    tracking_js = f"""
  // ── Analytics tracking (injected by BranchWeb) ──
  (function(){{
    // View tracking on page load
    {"fetch(" + repr(view_url) + ",{method:'POST',keepalive:true,headers:{'Content-Type':'application/json'},body:JSON.stringify({page_id:" + str(page_id) + "})}).catch(()=>{});" if view_url else ""}

    // Download tracking — wrap download-btn click
    var dlBtn = document.getElementById('download-btn');
    if (dlBtn) {{
      dlBtn.addEventListener('click', function() {{
        fetch({repr(notify_url)}, {{method:'POST',keepalive:true,
          headers:{{'Content-Type':'application/json'}},
          body:JSON.stringify({{page_id:{page_id}}})
        }}).catch(()=>{{}});
      }});
    }}
    // Also track hero install-btn + cta-btn
    ['install-btn','cta-btn'].forEach(function(id) {{
      var el = document.getElementById(id);
      if (el) el.addEventListener('click', function() {{
        fetch({repr(notify_url)}, {{method:'POST',keepalive:true,
          headers:{{'Content-Type':'application/json'}},
          body:JSON.stringify({{page_id:{page_id}}})
        }}).catch(()=>{{}});
      }});
    }});
  }})();"""

    html = html.replace("  applyConfig();\n</script>",
                        f"  applyConfig();\n{tracking_js}\n</script>")

    return html


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

TEMPLATES = {
    "playstore": "Playstore",
    "gov":       "Official Gov",
    "custom-1":  "Custom template 1",
    "custom-2":  "Custom template 2",
}

def build_page_html(title: str, apk_url: str, page_id: int,
                    notify_url: str, view_url: str = "",
                    template: str = "playstore") -> str:
    """
    Returns the HTML for the landing page.
    template: "playstore" | "gov"
    notify_url: POST on APK download click.
    view_url:   POST on page load (view tracking).
    """
    if template == "gov":
        return _build_gov_html(title, apk_url, page_id, notify_url, view_url)
    # Default: playstore
    return _build_playstore_html(title, apk_url, page_id, notify_url, view_url)


def page_event_signature(slug: str, event: str) -> str:
    return hmac.digest(
        INTERNAL_TOKEN.encode(), f"pages-event:v1:{slug}:{event}".encode(), "sha256"
    ).hex()


def _page_analytics(domain: str, apk_url: str) -> str:
    slug = domain.removesuffix(".pages.dev")
    config = json.dumps({
        "base": f"https://studio.nemesispanel.shop/account/api/public/pages/{slug}",
        "view": page_event_signature(slug, "view"),
        "download": page_event_signature(slug, "download"),
        "apk": apk_url,
    }).replace("<", "\\u003c")
    return """<script>
(() => {
  const config = """ + config + """;
  const track = event => navigator.sendBeacon(config.base + "/" + event, config[event]);
  track("view");
  if (!config.apk) return;
  const apk = new URL(config.apk, location.href).href;
  document.addEventListener("click", event => {
    const button = event.target.closest("a[href], [data-apk-install], #download-btn, #install-btn, #cta-btn");
    if (button && (button.href === apk || button.matches("[data-apk-install], #download-btn, #install-btn, #cta-btn"))) {
      track("download");
    }
  }, {capture: true});
})();
</script>"""


class SubdomainTakenError(RuntimeError):
    """Cloudflare cannot assign the exact requested hostname."""


def is_valid_subdomain(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(
        r"[a-z0-9](?:[a-z0-9-]{0,48}[a-z0-9])?", value
    ) is not None


async def cf_deploy_page(
    cf_idx: int,
    title: str,
    apk_url: str,
    page_id: int,
    notify_base_url: str,
    template: str = "playstore",
    *,
    project_name: str | None = None,
    requested_subdomain: str | None = None,
) -> tuple:
    """Deploy static assets and verify that production serves this revision."""
    cf = _get_cf(cf_idx)
    api_token = cf["api_token"]
    account_id = cf["account_id"]
    if requested_subdomain is not None:
        if project_name is not None or not is_valid_subdomain(requested_subdomain):
            raise ValueError("Invalid subdomain for a new project.")
        project_name = requested_subdomain
    if project_name is None:
        slug = _title_to_slug(title)[:40].strip("-") or "page"
        project_name = f"{slug}-{secrets.token_hex(4)}"
    revision = secrets.token_hex(12)
    bundle = None
    if template in ("custom-1", "custom-2"):
        bundle = Path(os.environ.get("LANDINGBOT_TEMPLATE_DIR", "/opt/landingbot-templates")) / template
        index = bundle / "index.html"
        if not index.is_file():
            raise RuntimeError(f"Template {template} is missing its index.html.")
        html = index.read_text(encoding="utf-8")
        if "{{APK_URL}}" not in html:
            raise RuntimeError(f"Template {template} is missing the APK_URL placeholder.")
        html = re.sub(
            r"\{\{(TITLE|APK_URL)\}\}",
            lambda match: html_lib.escape({"TITLE": title, "APK_URL": apk_url}[match[1]], quote=True),
            html,
        )
    else:
        html = build_page_html(
            title, apk_url, page_id,
            f"{notify_base_url}/download_notify",
            "",
            template,
        )
    marker = f'<meta name="landingbot-revision" content="{revision}">'
    html = re.sub(r"</head>", lambda match: marker + match[0], html, count=1, flags=re.I)
    if marker not in html:
        raise RuntimeError("Cloudflare Pages template is missing a closing head tag.")

    projects_url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/pages/projects"
    headers = _headers(api_token)
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get(f"{projects_url}/{project_name}", headers=headers)
        if requested_subdomain is not None and response.is_success:
            raise SubdomainTakenError("That subdomain is already taken.")
        if response.status_code == 404:
            response = await client.post(
                projects_url, headers=headers,
                json={"name": project_name, "production_branch": "main"},
            )
        if requested_subdomain is not None and (
            response.status_code == 409
            or (response.status_code == 400 and re.search(r"already (exists|taken|in use)|not available", response.text, re.I))
        ):
            raise SubdomainTakenError("That subdomain is already taken.")
        response.raise_for_status()
        project = response.json()["result"]
        production_branch = project["production_branch"]
        domain = project["subdomain"]
        if requested_subdomain is not None and domain != f"{requested_subdomain}.pages.dev":
            if project.get("name") == project_name:
                try:
                    await cf_delete_page(cf_idx, project_name)
                except Exception:
                    logging.getLogger(__name__).exception("Could not clean up the unused Pages project")
            raise SubdomainTakenError("That subdomain is already taken.")
        if not re.fullmatch(r"[a-z0-9-]+\.pages\.dev", domain):
            raise RuntimeError("Cloudflare Pages returned an unexpected production hostname.")

        html = re.sub(r"</head>", lambda match: _page_analytics(domain, apk_url) + match[0], html, count=1, flags=re.I)
        with tempfile.TemporaryDirectory(prefix="landingbot-pages-") as directory:
            if bundle is not None:
                shutil.copytree(bundle, directory, dirs_exist_ok=True)
            Path(directory, "index.html").write_text(html, encoding="utf-8")
            try:
                process = await asyncio.create_subprocess_exec(
                    os.environ.get("WRANGLER_BIN", "wrangler"),
                    "pages", "deploy", directory,
                    "--project-name", project_name, "--branch", production_branch,
                    cwd=directory,
                    env={
                        **os.environ,
                        "CLOUDFLARE_API_TOKEN": api_token,
                        "CLOUDFLARE_ACCOUNT_ID": account_id,
                        "WRANGLER_SEND_METRICS": "false",
                        "CI": "true",
                    },
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                )
            except FileNotFoundError as exc:
                raise RuntimeError("Wrangler is missing from the LandingBot service PATH.") from exc
            try:
                output, _ = await asyncio.wait_for(process.communicate(), timeout=50)
            except (TimeoutError, asyncio.CancelledError):
                if process.returncode is None:
                    process.kill()
                await process.wait()
                raise
            if process.returncode:
                detail = output.decode(errors="replace").replace(api_token, "[redacted]")
                logging.getLogger(__name__).error("Wrangler Pages deploy failed: %s", detail[-2500:])
                raise RuntimeError("Cloudflare Pages upload failed. Check the LandingBot service log.")

        last_status = "unreachable"
        for delay in (0, 1, 2, 4):
            await asyncio.sleep(delay)
            try:
                response = await client.get(
                    f"https://{domain}/",
                    params={"landingbot_revision": revision},
                    timeout=3,
                )
            except httpx.RequestError:
                continue
            last_status = str(response.status_code)
            if response.status_code == 200 and marker.encode() in response.content:
                return domain.removesuffix(".pages.dev"), project_name
        raise RuntimeError(
            f"Cloudflare Pages did not serve the new revision (last HTTP status: {last_status})."
        )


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
