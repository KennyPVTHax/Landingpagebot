import tempfile
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from release_manager.apk import InvalidApk
from release_manager.private_apk_review import review, LIMIT, malware_screen

class PrivateReviewTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.apk"
        self.path.write_bytes(b"synthetic data")
        scanner = patch("release_manager.private_apk_review.malware_screen")
        self.scanner = scanner.start()
        self.addCleanup(scanner.stop)
        self.metadata = {"package_name":"com.example.owned", "signer_sha256":"a"*64}

    def test_validated_identity_does_not_authorize_distribution(self):
        with patch("release_manager.private_apk_review.verified_metadata", return_value=self.metadata):
            result = review(self.path, "com.example.owned", "a"*64)
        self.assertEqual(result["integrity_check"], "passed")
        self.assertFalse(result["distribution_authorized"])
        self.assertEqual(result["malware_screening"], "no_known_threat_detected")

    def test_malware_blocks_before_signature_verification(self):
        self.scanner.side_effect = InvalidApk("File blocked by malware screening")
        with patch("release_manager.private_apk_review.verified_metadata") as verifier:
            with self.assertRaises(InvalidApk):
                review(self.path, "com.example.owned", "a"*64)
            verifier.assert_not_called()

    def test_size_limit(self):
        with self.path.open("wb") as f:
            f.truncate(LIMIT+1)
        with patch("release_manager.private_apk_review.verified_metadata") as verifier:
            with self.assertRaises(InvalidApk):
                review(self.path, "com.example.owned", "a"*64)
            verifier.assert_not_called()

    def test_wrong_signer_or_package(self):
        with patch("release_manager.private_apk_review.verified_metadata", return_value=self.metadata):
            for package, signer in (("com.example.other", "a"*64), ("com.example.owned", "b"*64)):
                with self.assertRaises(InvalidApk):
                    review(self.path, package, signer)

    def test_unsigned_or_verifier_failure(self):
        with patch("release_manager.private_apk_review.verified_metadata", side_effect=InvalidApk("signature verification failed")):
            with self.assertRaises(InvalidApk):
                review(self.path, "com.example.owned", "a"*64)

    def test_symlink_refused(self):
        link = self.path.with_name("link.apk")
        link.symlink_to(self.path)
        with self.assertRaises(InvalidApk):
            review(link, "com.example.owned", "a"*64)

    def test_bad_expected_fingerprint(self):
        with self.assertRaises(InvalidApk):
            review(self.path, "com.example.owned", "invalid")

class ScannerTests(unittest.TestCase):
    def test_clean_result(self):
        path = Path("/tmp/private-review.apk")
        with patch("release_manager.private_apk_review.subprocess.run",
                   return_value=subprocess.CompletedProcess([], 0, f"{path}: OK\\n", "")) as run:
            malware_screen(path)
            self.assertIn("--alert-exceeds-max=yes", run.call_args.args[0])

    def test_alert_error_or_incomplete_blocks(self):
        path = Path("/tmp/private-review.apk")
        for result in (
            subprocess.CompletedProcess([], 1, "alert", ""),
            subprocess.CompletedProcess([], 2, "", "error"),
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 0, f"{path}: OK\\n", "warning"),
        ):
            with patch("release_manager.private_apk_review.subprocess.run", return_value=result):
                with self.assertRaises(InvalidApk):
                    malware_screen(path)

    def test_missing_or_timeout_blocks(self):
        for exc in (FileNotFoundError(), subprocess.TimeoutExpired("clamscan",120)):
            with patch("release_manager.private_apk_review.subprocess.run",side_effect=exc):
                with self.assertRaises(InvalidApk):
                    malware_screen(Path("/tmp/private-review.apk"))

if __name__ == "__main__":
    unittest.main()
