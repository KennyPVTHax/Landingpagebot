"""
gh.py — GitHub Releases APK upload helpers
"""
import httpx
import json
from config import GH_ACCOUNTS as _GH_ACCOUNTS_ENV


def _gh_accounts():
    """Lazy-load GH accounts: DB first, .env fallback."""
    try:
        import db as _db
        raw = _db.get_config("gh_accounts")
        if raw:
            return json.loads(raw)
    except Exception:
        pass
    return _GH_ACCOUNTS_ENV


def _get_gh(idx: int) -> dict:
    return _gh_accounts()[idx]


def _headers(token: str) -> dict:
    return {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def apk_asset_filename(value: object) -> str:
    """Keep the uploaded basename and accept only APK filenames."""
    if value is None or value == "":
        return "app.apk"
    if not isinstance(value, str):
        raise ValueError("Invalid APK filename.")
    name = value.replace("\\", "/").rsplit("/", 1)[-1]
    if not name.lower().endswith(".apk") or len(name) <= 4 or name != name.strip():
        raise ValueError("Invalid APK filename.")
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        raise ValueError("Invalid APK filename.")
    return name


async def gh_create_release(gh_idx: int, tag: str, name: str) -> dict:
    """Create a GitHub release. Returns release dict with id and upload_url."""
    gh = _get_gh(gh_idx)
    repo_url = f"https://api.github.com/repos/{gh['owner']}/{gh['repo']}"
    async with httpx.AsyncClient(timeout=30) as client:
        public_repo = await client.get(repo_url, headers={"Accept": "application/vnd.github+json"})
        if public_repo.status_code == 404:
            raise RuntimeError("The GitHub release repository is unavailable to signed-out visitors.")
        public_repo.raise_for_status()
        r = await client.post(
            f"{repo_url}/releases",
            headers=_headers(gh["token"]),
            json={
                "tag_name": tag,
                "name": name,
                "draft": False,
                "prerelease": False,
            },
        )
        r.raise_for_status()
        return r.json()


async def gh_upload_apk(gh_idx: int, release_id: int, apk_bytes: bytes, filename: str) -> str:
    """Upload APK bytes to a release. Returns download URL."""
    filename = apk_asset_filename(filename)
    gh = _get_gh(gh_idx)
    upload_url = (
        f"https://uploads.github.com/repos/{gh['owner']}/{gh['repo']}"
        f"/releases/{release_id}/assets"
    )
    async with httpx.AsyncClient(timeout=120) as client:
        r = await client.post(
            upload_url,
            headers={
                "Authorization": f"token {gh['token']}",
                "Content-Type": "application/vnd.android.package-archive",
            },
            params={"name": filename},
            content=apk_bytes,
        )
        r.raise_for_status()
        asset_url = r.json()["browser_download_url"]

        # Use an anonymous, bounded probe so a private or missing asset never
        # replaces a working link on a public landing page.
        async with client.stream(
            "GET", asset_url, headers={"Range": "bytes=0-0"}, follow_redirects=True
        ) as probe:
            if probe.status_code not in (200, 206):
                raise RuntimeError(
                    f"GitHub uploaded the APK but the public download returned HTTP {probe.status_code}."
                )
        return asset_url


async def gh_get_latest_release_url(gh_idx: int) -> str | None:
    """Get the APK download URL from the latest release."""
    gh = _get_gh(gh_idx)
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(
            f"https://api.github.com/repos/{gh['owner']}/{gh['repo']}/releases/latest",
            headers=_headers(gh["token"]),
        )
        if r.status_code == 404:
            return None
        r.raise_for_status()
        data = r.json()
        for asset in data.get("assets", []):
            if asset["name"].endswith(".apk"):
                return asset["browser_download_url"]
    return None


async def gh_delete_release(gh_idx: int, release_id: int):
    gh = _get_gh(gh_idx)
    async with httpx.AsyncClient(timeout=20) as client:
        await client.delete(
            f"https://api.github.com/repos/{gh['owner']}/{gh['repo']}/releases/{release_id}",
            headers=_headers(gh["token"]),
        )
