import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from release_manager.apk import InvalidApk
from release_manager.private_apk_review import review, LIMIT

class PrivateReviewTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.apk"
        self.path.write_bytes(b"synthetic data")
        self.metadata = {"package_name":"com.example.owned", "signer_sha256":"a"*64}

    def test_validated_identity_does_not_authorize_distribution(self):
        with patch("release_manager.private_apk_review.verified_metadata", return_value=self.metadata):
            result = review(self.path, "com.example.owned", "a"*64)
        self.assertEqual(result["integrity_check"], "passed")
        self.assertFalse(result["distribution_authorized"])
        self.assertEqual(result["malware_screening"], "not_performed")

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

if __name__ == "__main__":
    unittest.main()
