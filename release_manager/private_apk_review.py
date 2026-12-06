"""Private, local APK integrity review. Never uploads, installs or publishes files.

Expected package and signer must come from a separately established publisher
record, not from the APK being examined. ClamAV screening is required; no
finding is not proof of safety or authorization to distribute the file.
"""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
from datetime import datetime, timezone

from release_manager.apk import InvalidApk, digest_file, verified_metadata

LIMIT = 20 * 1024 * 1024

def malware_screen(path):
    """Required local scan; no external submission or detection details exposed."""
    try:
        result = subprocess.run(
            ["/usr/bin/clamscan", "--no-summary", "--official-db-only=yes",
             "--fail-if-cvd-older-than=7", "--alert-exceeds-max=yes",
             "--alert-encrypted=yes", "--max-filesize=320M",
             "--max-scansize=400M", "--max-files=10000",
             str(path)],
            capture_output=True, text=True, timeout=120, check=False,
            env={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C"},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise InvalidApk("Required malware screening unavailable") from exc
    if result.returncode == 1:
        raise InvalidApk("File blocked by malware screening")
    if result.returncode != 0 or result.stderr.strip() or not any(
        line.strip() == f"{path}: OK" for line in result.stdout.splitlines()
    ):
        raise InvalidApk("Required malware screening incomplete or unavailable")


def review(path, expected_package, expected_signer, *, apksigner="apksigner", aapt="aapt"):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:[.][A-Za-z][A-Za-z0-9_]*)+", expected_package):
        raise InvalidApk("Expected package is invalid")
    expected = expected_signer.replace(":", "").lower()
    if not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise InvalidApk("Expected signer fingerprint is invalid")
    path = Path(path)
    if path.suffix.lower() != ".apk":
        raise InvalidApk("Expected an APK file")
    # Do not follow symlinks or open devices/pipes. Work on a bounded private copy
    # so the file passed to the Android tools cannot be replaced during review.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source, tempfile.TemporaryDirectory(prefix="apk-review-") as tmp:
            st = os.fstat(source.fileno())
            if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= LIMIT:
                raise InvalidApk("Expected a regular APK of at most 20 MiB")
            copy = Path(tmp) / "review.apk"
            with copy.open("xb") as target:
                remaining = LIMIT + 1
                while remaining:
                    chunk = source.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        break
                    target.write(chunk)
                    remaining -= len(chunk)
            size = copy.stat().st_size
            if not 0 < size <= LIMIT or size != st.st_size:
                raise InvalidApk("APK size changed or exceeds limit")
            malware_screen(copy)
            metadata = verified_metadata(copy, apksigner, aapt)
            if metadata["package_name"] != expected_package:
                raise InvalidApk("Package does not match independent publisher record")
            if metadata["signer_sha256"] != expected:
                raise InvalidApk("Signer does not match independent publisher record")
            return {"integrity_check": "passed", "size_bytes": size,
                    "sha256": digest_file(copy), "package_name": metadata["package_name"],
                    "signer_sha256": expected, "malware_screening": "no_known_threat_detected",
                    "distribution_authorized": False}
    except OSError as exc:
        raise InvalidApk("Cannot read a regular local APK") from exc

def review_record(path, expected_package, expected_signer):
    """A private review record, explicitly not a release clearance."""
    try:
        result = review(path, expected_package, expected_signer)
    except InvalidApk:
        # Don't expose scanner detection signatures or private filesystem paths.
        result = {"integrity_check": "failed", "malware_screening": "not_cleared",
                  "distribution_authorized": False}
    return {"record_type": "private_security_review",
            "reviewed_at": datetime.now(timezone.utc).isoformat(),
            "publisher_authorization": "not_established",
            **result}


def write_record(path, record):
    """Never overwrite prior evidence; create owner-only files."""
    path = Path(path)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("--expected-package", required=True)
    parser.add_argument("--expected-signer", required=True)
    parser.add_argument("--report", type=Path, help="New private JSON review record")
    args = parser.parse_args()
    result = review_record(args.apk, args.expected_package, args.expected_signer)
    if args.report:
        try:
            write_record(args.report, result)
        except OSError:
            print(json.dumps({"error": "Cannot create a new private review record",
                              "distribution_authorized": False}))
            return 2
    print(json.dumps(result, indent=2))
    return 0 if result["integrity_check"] == "passed" else 1

if __name__ == "__main__":
    raise SystemExit(main())
