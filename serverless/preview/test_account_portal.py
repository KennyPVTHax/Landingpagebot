import base64,json,sqlite3,tempfile,time,unittest
from pathlib import Path
from contextlib import closing
from urllib.parse import urlencode
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from fastapi.testclient import TestClient
from account_portal import make_app,verify

class AccountPortalTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.db=self.root/"accounts.db"
        self.prefs=self.root/"prefs.db"
        self.key=Ed25519PrivateKey.generate()
        self.public=self.key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
        self.bot=123456
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript("CREATE TABLE users(telegram_id INTEGER PRIMARY KEY,active_until INTEGER,suspended INTEGER);CREATE TABLE audit(id INTEGER PRIMARY KEY,action TEXT);CREATE TABLE access_keys(id INTEGER PRIMARY KEY,remaining INTEGER,expires_at INTEGER,duration_days INTEGER DEFAULT 30,key_hash TEXT);")
            db.execute("INSERT INTO users VALUES(200,?,0)",(int(time.time())+10000,))
        self.client=TestClient(make_app(self.bot,{100},self.db,self.prefs,public_key=self.public))
        self.addCleanup(self.client.close)
    def sign(self,uid=200,clock=None,bot=None):
        f={"user":json.dumps({"id":uid}),"auth_date":str(int(time.time()) if clock is None else clock)}
        message=str(self.bot if bot is None else bot)+":WebAppData\n"+"\n".join(f"{k}={v}" for k,v in sorted(f.items()))
        f["signature"]=base64.urlsafe_b64encode(self.key.sign(message.encode())).decode().rstrip("=")
        return urlencode(f)
    def post(self,path,uid=200,**values):
        return self.client.post(path,json={"init_data":self.sign(uid),**values})
    def test_personal_status(self):
        r=self.post("/api/account").json()
        self.assertEqual(r["role"],"user")
        self.assertTrue(r["account"]["active"])
        self.assertNotIn("overall_accounts",r)
    def test_owner_aggregates(self):
        self.assertEqual(self.post("/api/account",100).json()["overall_accounts"]["accounts"],1)
    def test_persistent_preferences(self):
        self.assertEqual(self.post("/api/preferences",own_activity_notifications=True,timezone="UTC").status_code,200)
        c=TestClient(make_app(self.bot,{100},self.db,self.prefs,public_key=self.public))
        with c:
            self.assertTrue(c.post("/api/account",json={"init_data":self.sign()}).json()["preferences"]["own_activity_notifications"])
        self.assertFalse(self.post("/api/account",100).json()["preferences"]["own_activity_notifications"])
    def test_invalid_signature(self):
        self.assertEqual(self.client.post("/api/account",json={"init_data":"invalid"}).status_code,401)
    def test_expiry_and_wrong_bot(self):
        for raw in (self.sign(clock=int(time.time())-301),self.sign(bot=987654)):
            with self.assertRaises(ValueError):
                verify(raw,self.bot,public_key=self.public)
    def test_spoof_rejected(self):
        self.assertEqual(self.post("/api/account",telegram_id=100).status_code,422)
    def test_no_publishing_or_key_mutation(self):
        for path in ("/publish","/api/keys/issue","/api/providers"):
            self.assertEqual(self.post(path).status_code,404)
    def test_html_served(self):
        self.assertIn("Branch",self.client.get("/").text)

    def test_readiness(self):
        self.assertEqual(self.client.get("/health").status_code,200)
        self.db.unlink()
        self.assertEqual(self.client.get("/health").status_code,503)
        self.assertFalse(self.db.exists())
    def test_operations_owner_only(self):
        self.assertEqual(self.post("/api/operations",200).status_code,403)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO audit VALUES(1,'issue')")
            db.execute("INSERT INTO access_keys(id,remaining,expires_at) VALUES(1,2,?)",(int(time.time())+1000,))
        r=self.post("/api/operations",100)
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()["audit_counts"]["issue"],1)
        self.assertEqual(r.json()["available_keys"],1)
    def test_validation_does_not_echo_signed_data(self):
        raw=self.sign()
        r=self.client.post("/api/preferences",json={"init_data":raw,"own_activity_notifications":"invalid","timezone":"UTC"})
        self.assertEqual(r.status_code,422)
        self.assertNotIn(raw,r.text)
        self.assertEqual(r.json(),{"detail":"Invalid request"})
    def test_no_store(self):
        self.assertEqual(self.post("/api/account").headers["cache-control"],"no-store")

    def test_inventory_owner_only(self):
        self.assertEqual(self.post("/api/security/inventory").status_code,403)
        self.assertEqual(self.client.post("/api/security/inventory",json={"init_data":"invalid"}).status_code,401)
    def test_inventory_masks_secrets(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO access_keys(id,remaining,expires_at,key_hash) VALUES(1,1,?,?)",(int(time.time())+1000,"never-return-this"))
        r=self.post("/api/security/inventory",100)
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()["accounts"][0]["telegram_id"],200)
        self.assertEqual(r.json()["keys"][0]["status"],"available")
        self.assertNotIn("key_hash",r.text)
        self.assertNotIn("never-return-this",r.text)
    def test_inventory_pagination(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executemany("INSERT INTO users VALUES(?,?,0)",[(i,0) for i in range(201,231)])
        a=self.post("/api/security/inventory",100,offset=0).json()
        b=self.post("/api/security/inventory",100,offset=25).json()
        self.assertEqual(len(a["accounts"]),25)
        self.assertTrue(a["has_more"])
        self.assertEqual(len(b["accounts"]),6)
        self.assertFalse(b["has_more"])
        self.assertEqual(self.post("/api/security/inventory",100,offset=-1).status_code,422)
    def test_inventory_read_only(self):
        before=self.db.read_bytes()
        self.assertEqual(self.post("/api/security/inventory",100).status_code,200)
        self.assertEqual(before,self.db.read_bytes())

    def test_release_review_owner_only(self):
        self.assertEqual(self.post("/api/security/release-review").status_code,403)
    def test_release_review_missing_schema_fails_closed(self):
        self.assertEqual(self.post("/api/security/release-review",100).status_code,503)
    def test_release_review_metadata_is_not_authorization(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript("""
                CREATE TABLE releases(id INTEGER,owner_id INTEGER,slot_id INTEGER,sha256 TEXT,package_name TEXT,signer_sha256 TEXT,size_bytes INTEGER);
                CREATE TABLE slots(id INTEGER,owner_id INTEGER,enabled INTEGER,approved_release_id INTEGER);
                ALTER TABLE users ADD COLUMN id INTEGER;
                UPDATE users SET id=1;
                INSERT INTO slots VALUES(1,1,1,1),(2,99,1,99);
            """)
            db.execute("INSERT INTO releases VALUES(1,1,1,?,?,?,1024)",("a"*64,"com.example.review","b"*64))
            db.execute("INSERT INTO releases VALUES(2,1,1,NULL,NULL,NULL,0)")
        r=self.post("/api/security/release-review",100)
        self.assertEqual(r.status_code,200)
        v=r.json()
        self.assertEqual(v["release_records"],2)
        self.assertEqual(v["incomplete_metadata"],1)
        self.assertEqual(v["inconsistent_approval_references"],1)
        self.assertEqual(v["enabled_slots_with_inactive_accounts"],1)
        self.assertEqual(v["independently_verified_releases"],0)
        self.assertFalse(v["publishing_enabled"])
    def test_release_review_does_not_expose_metadata(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript("CREATE TABLE releases(id INTEGER,owner_id INTEGER,slot_id INTEGER,sha256 TEXT,package_name TEXT,signer_sha256 TEXT,size_bytes INTEGER);CREATE TABLE slots(id INTEGER,owner_id INTEGER,enabled INTEGER,approved_release_id INTEGER);ALTER TABLE users ADD COLUMN id INTEGER;")
            db.execute("INSERT INTO releases VALUES(1,1,1,?,?,?,1)",("a"*64,"com.example.private","b"*64))
        before=self.db.read_bytes()
        r=self.post("/api/security/release-review",100)
        self.assertEqual(r.status_code,200)
        self.assertNotIn("com.example.private",r.text)
        self.assertEqual(before,self.db.read_bytes())

    def test_onboarding_scopes_and_decision(self):
        for scope in ("apk","link"):
            r=self.post("/api/onboarding/request",200,scope=scope)
            self.assertEqual(r.status_code,200)
            self.assertFalse(r.json()["release_authorization"])
        self.assertEqual(self.post("/api/onboarding/request",200,scope="apk").status_code,409)
        self.assertEqual(self.post("/api/onboarding/queue",200).status_code,403)
        self.assertEqual(self.post("/api/onboarding/decision",200,scope="apk",telegram_id=200,decision="approved").status_code,403)
        self.assertEqual(self.post("/api/onboarding/decision",100,scope="apk",telegram_id=200,decision="approved").status_code,200)
        r=self.post("/api/onboarding/status",200).json()
        self.assertEqual([x["status"] for x in r["requests"]],["approved","pending"])
        self.assertFalse(r["release_authorization"])
    def test_onboarding_expiration_and_revocation(self):
        self.post("/api/onboarding/request",200,scope="apk")
        self.post("/api/onboarding/decision",100,scope="apk",telegram_id=200,decision="approved")
        self.assertEqual(self.post("/api/onboarding/decision",100,scope="apk",telegram_id=200,decision="revoked").status_code,200)
        self.assertEqual(self.post("/api/onboarding/request",200,scope="apk").status_code,409)
        self.post("/api/onboarding/request",200,scope="link")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE users SET active_until=0 WHERE telegram_id=200")
        self.assertEqual(self.post("/api/onboarding/decision",100,scope="link",telegram_id=200,decision="approved").status_code,409)
        self.assertEqual(self.post("/api/onboarding/status",200).json()["requests"][1]["status"],"expired")
    def test_onboarding_persists_and_isolated(self):
        self.post("/api/onboarding/request",200,scope="apk")
        with TestClient(make_app(self.bot,{100},self.db,self.prefs,public_key=self.public)) as c:
            r=c.post("/api/onboarding/status",json={"init_data":self.sign(200)})
            self.assertEqual(r.json()["requests"][0]["status"],"pending")
            self.assertEqual(c.post("/api/onboarding/status",json={"init_data":self.sign(201)}).json()["requests"],[])
        self.assertEqual(self.post("/api/onboarding/request",201,scope="apk").status_code,403)
