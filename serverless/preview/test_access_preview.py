"""Account interface tests: synthetic identities and temporary storage only."""
import hashlib
import hmac
import json
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode
from fastapi.testclient import TestClient
from release_manager.settings import Settings
from release_manager.web import create_app
from access_preview import make_access_preview

TOKEN = "123456:synthetic-test-token"

def signed(uid):
    fields = {"auth_date": str(int(time.time())), "user": json.dumps({"id":uid})}
    msg = "\n".join(f"{k}={v}" for k,v in sorted(fields.items()))
    secret = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    fields["hash"] = hmac.new(secret, msg.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)

class AccountPreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cfg = Settings(_env_file=None, database_url="sqlite:///"+str(root/"test.db"),
                       internal_api_token="X"*40,key_pepper="Y"*40,bot_token="",
                       admin_telegram_ids="100",private_upload_dir=str(root/"private"),
                       owner_template_dir=str(root/"templates"),public_base_url="")
        internal = TestClient(create_app(cfg))
        internal.__enter__()
        self.addCleanup(internal.__exit__,None,None,None)
        def dispatch(route, **values):
            return internal.post("/internal/"+route,json=values,headers={"X-Internal-Token":"X"*40})
        self.client = TestClient(make_access_preview(TOKEN,frozenset({100}),dispatch))
        self.addCleanup(self.client.close)
    def post(self,route,uid,**fields):
        return self.client.post(route,json={"init_data":signed(uid),**fields})
    def test_issue_redeem_status(self):
        key=self.post("/keys/issue",100,days=30).json()["key"]
        self.assertEqual(self.post("/keys/redeem",200,key=key).status_code,200)
        self.assertTrue(self.post("/status",200).json()["active"])
    def test_non_owner_cannot_issue(self):
        self.assertEqual(self.post("/keys/issue",200,days=30).status_code,403)
    def test_actor_spoof_rejected(self):
        self.assertEqual(self.post("/keys/issue",200,days=30,telegram_id=100).status_code,422)
    def test_invalid_signature(self):
        self.assertEqual(self.client.post("/status",json={"init_data":"invalid"}).status_code,401)
    def test_owner_suspension(self):
        key=self.post("/keys/issue",100,days=30).json()["key"]
        self.assertEqual(self.post("/keys/redeem",200,key=key).status_code,200)
        self.assertEqual(self.post("/accounts/update",100,target_id=200,action="suspend").status_code,200)
        self.assertFalse(self.post("/status",200).json()["active"])
        self.assertEqual(self.post("/accounts/update",100,target_id=200,action="reactivate").status_code,200)
        self.assertTrue(self.post("/status",200).json()["active"])
    def test_owner_list_only(self):
        self.assertEqual(self.post("/users",200).status_code,403)
        self.assertEqual(self.post("/users",100).status_code,200)
    def test_release_routes_absent(self):
        self.assertEqual(self.post("/publish",100).status_code,404)
