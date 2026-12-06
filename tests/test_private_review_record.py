import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from release_manager.apk import InvalidApk
from release_manager.private_apk_review import review_record, write_record

class ReviewRecordTests(unittest.TestCase):
    def test_success_is_not_distribution_authorization(self):
        result={"integrity_check":"passed","distribution_authorized":False}
        with patch("release_manager.private_apk_review.review",return_value=result):
            record=review_record(Path("test.apk"),"com.example.test","a"*64)
        self.assertEqual(record["record_type"],"private_security_review")
        self.assertEqual(record["publisher_authorization"],"not_established")
        self.assertFalse(record["distribution_authorized"])
        self.assertTrue(record["reviewed_at"])

    def test_failure_hides_sensitive_details(self):
        with patch("release_manager.private_apk_review.review",side_effect=InvalidApk("private scanner detail")):
            record=review_record(Path("test.apk"),"com.example.test","a"*64)
        self.assertEqual(record["integrity_check"],"failed")
        self.assertNotIn("private scanner detail",json.dumps(record))
        self.assertFalse(record["distribution_authorized"])

    def test_private_record_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"review.json"
            write_record(path,{"distribution_authorized":False})
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            before=path.read_bytes()
            with self.assertRaises(FileExistsError):
                write_record(path,{"different":True})
            self.assertEqual(path.read_bytes(),before)

    def test_record_symlink_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/"target"
            target.write_text("unchanged")
            link=Path(tmp)/"link"
            link.symlink_to(target)
            with self.assertRaises(OSError):
                write_record(link,{})
            self.assertEqual(target.read_text(),"unchanged")
