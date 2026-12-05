"""Local account-control regression tests, using only synthetic credentials."""
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from release_manager.settings import Settings
from release_manager.web import create_app

class AccessControlTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cfg = Settings(_env_file=None, database_url="sqlite:///" + str(root / "test.db"),
                       internal_api_token="X"*40, key_pepper="Y"*40,
                       bot_token="", admin_telegram_ids="100",
                       private_upload_dir=str(root/"private"), owner_template_dir=str(root/"templates"),
                       public_base_url="")
        self.client = TestClient(create_app(cfg))
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
    def post(self, route, **data):
        return self.client.post("/internal/"+route, headers={"X-Internal-Token":"X"*40}, json=data)
    def issue(self, uses=1):
        r=self.post("issue", telegram_id=100, days=30, slots=2, uses=uses)
        self.assertEqual(r.status_code,200)
        return r.json()["key"]
    def redeem(self, uid, key):
        return self.post("redeem",telegram_id=uid,key=key)
    def test_issue_owner_only(self):
        self.assertEqual(self.post("issue",telegram_id=200,days=30,slots=2,uses=1).status_code,403)
    def test_internal_token_required(self):
        self.assertEqual(self.client.post("/internal/status",json={"telegram_id":200}).status_code,401)
    def test_single_use(self):
        key=self.issue()
        self.assertEqual(self.redeem(200,key).status_code,200)
        self.assertEqual(self.redeem(201,key).status_code,400)
    def test_duplicate_does_not_consume_another_use(self):
        key=self.issue(2)
        self.assertEqual(self.redeem(200,key).status_code,200)
        self.assertEqual(self.redeem(200,key).status_code,409)
        self.assertEqual(self.redeem(201,key).status_code,200)
        self.assertEqual(self.redeem(202,key).status_code,400)
    def test_renewal_extends_expiry(self):
        first=self.redeem(200,self.issue()).json()["expires_at"]
        second=self.redeem(200,self.issue()).json()["expires_at"]
        self.assertEqual(second-first,30*86400)
    def test_suspension_and_reactivation(self):
        self.assertEqual(self.redeem(200,self.issue()).status_code,200)
        self.assertEqual(self.post("suspend",telegram_id=100,target_id=200,value=True).status_code,200)
        key=self.issue()
        self.assertEqual(self.redeem(200,key).status_code,403)
        self.assertFalse(self.post("status",telegram_id=200).json()["active"])
        self.assertEqual(self.post("suspend",telegram_id=100,target_id=200,value=False).status_code,200)
        self.assertEqual(self.redeem(200,key).status_code,200)
    def test_expiry_and_owner_boundary(self):
        self.assertEqual(self.redeem(200,self.issue()).status_code,200)
        self.assertEqual(self.post("setexpiry",telegram_id=200,target_id=200,days_from_now=365).status_code,403)
        self.assertEqual(self.post("setexpiry",telegram_id=100,target_id=200,days_from_now=0).status_code,200)
        self.assertFalse(self.post("status",telegram_id=200).json()["active"])
