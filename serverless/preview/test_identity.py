import hashlib
import hmac
import unittest
from urllib.parse import urlencode
from identity import verify_identity

TOKEN = "123456:synthetic-test-token"
NOW = 1800000000

def fixture(timestamp=NOW):
    fields = {"auth_date": str(timestamp), "user": '{"id":12345}', "query_id": "demo"}
    message = "\n".join(f"{k}={v}" for k,v in sorted(fields.items()))
    key = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    fields["hash"] = hmac.new(key, message.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)

class IdentityTests(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(verify_identity(fixture(), TOKEN, now=NOW), 12345)
    def test_tampered(self):
        with self.assertRaises(ValueError):
            verify_identity(fixture().replace("12345", "99999"), TOKEN, now=NOW)
    def test_expired(self):
        with self.assertRaises(ValueError):
            verify_identity(fixture(NOW-301), TOKEN, now=NOW)
    def test_future(self):
        with self.assertRaises(ValueError):
            verify_identity(fixture(NOW+31), TOKEN, now=NOW)
    def test_duplicate(self):
        with self.assertRaises(ValueError):
            verify_identity(fixture()+"&auth_date=1", TOKEN, now=NOW)
    def test_wrong_token(self):
        with self.assertRaises(ValueError):
            verify_identity(fixture(), "wrong", now=NOW)
    def test_empty(self):
        with self.assertRaises(ValueError):
            verify_identity("", TOKEN, now=NOW)

if __name__ == "__main__":
    unittest.main()
