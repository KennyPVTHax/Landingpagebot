"""Local-only account workbench, using synthetic identities and disposable data.
Run with: python account_workbench.py
Never publish this test service or connect it to production data.
"""
import hashlib
import hmac
import json
import secrets
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field
from release_manager.settings import Settings
from release_manager.web import create_app
from access_preview import make_access_preview

OWNER, USER = 100, 200
HTML = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Account workbench</title>
<style>body{background:#101726;color:#e8edf7;font:16px system-ui;margin:0}main{max-width:620px;margin:auto;padding:24px}section{background:#1b2639;padding:18px;border-radius:14px;margin:14px 0}input,button{box-sizing:border-box;background:#263650;color:inherit;border:1px solid #52627a;border-radius:8px;padding:10px;font:inherit;margin:5px 0}button{cursor:pointer}input{width:100%}pre{white-space:pre-wrap;overflow-wrap:anywhere}small{color:#a9b8cc}h2{font-size:19px}</style>
<main><h1>Account workbench</h1><small>Local test only · synthetic identities · disposable database</small>
<section><h2>Owner — issue access key</h2><label>Validity in days<input id="days" type="number" min="1" max="3650" value="30"></label><button id="issue">Generate test key</button><pre id="key"></pre></section>
<section><h2>Sample user — redeem key</h2><input id="redeemkey" placeholder="Test key only"><button id="redeem">Redeem</button><button id="status">Refresh account status</button><pre id="user"></pre></section>
<section><h2>Owner — user controls</h2><button id="suspend">Suspend sample user</button><button id="reactivate">Reactivate sample user</button><button id="users">List test accounts</button><pre id="accounts"></pre></section>
<section><h2>Operation result</h2><pre id="result" role="status">Ready</pre></section></main>
<script>
const el=id=>document.getElementById(id);
async function request(path,body={}){const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});const data=await r.json();el("result").textContent="HTTP "+r.status+" — "+(r.ok?"Success":data.detail||"Rejected");return r.ok?data:null;}
function show(id,data){if(data)el(id).textContent=JSON.stringify(data,null,2)}
el("issue").onclick=async()=>{const r=await request("/test/issue",{days:Number(el("days").value)});if(r){el("key").textContent=r.key;el("redeemkey").value=r.key;}};
el("redeem").onclick=async()=>show("user",await request("/test/redeem",{key:el("redeemkey").value}));
el("status").onclick=async()=>show("user",await request("/test/status"));
el("users").onclick=async()=>show("accounts",await request("/test/users"));
for(const action of ["suspend","reactivate"])el(action).onclick=async()=>show("accounts",await request("/test/update",{action}));
</script></html>"""

class Issue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: int = Field(ge=1,le=3650)

class Redeem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=10,max_length=150)

class Update(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str

@asynccontextmanager
async def lifespan(app):
    with tempfile.TemporaryDirectory(prefix="account-workbench-") as folder:
        root=Path(folder)
        internal_secret=secrets.token_hex(32)
        token="123456:"+secrets.token_urlsafe(32)
        cfg=Settings(_env_file=None,database_url="sqlite:///"+str(root/"test.db"),
                     internal_api_token=internal_secret,key_pepper=secrets.token_hex(32),
                     bot_token="",admin_telegram_ids=str(OWNER),
                     private_upload_dir=str(root/"private"),owner_template_dir=str(root/"templates"),
                     public_base_url="")
        with TestClient(create_app(cfg)) as internal:
            def dispatch(route,**values):
                return internal.post("/internal/"+route,json=values,headers={"X-Internal-Token":internal_secret})
            with TestClient(make_access_preview(token,frozenset({OWNER}),dispatch)) as bridge:
                app.state.bridge=bridge
                app.state.token=token
                yield

app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)

def call(path,uid,**values):
    fields={"auth_date":str(int(time.time())),"user":json.dumps({"id":uid})}
    message="\n".join(f"{k}={v}" for k,v in sorted(fields.items()))
    secret=hmac.digest(b"WebAppData",app.state.token.encode(),"sha256")
    fields["hash"]=hmac.new(secret,message.encode(),hashlib.sha256).hexdigest()
    r=app.state.bridge.post(path,json={"init_data":urlencode(fields),**values})
    if not r.is_success:
        raise HTTPException(r.status_code,"Test operation rejected")
    return r.json()

@app.get("/",response_class=HTMLResponse)
def index():
    return HTML

@app.post("/test/issue")
def issue(data:Issue):
    return call("/keys/issue",OWNER,days=data.days)

@app.post("/test/redeem")
def redeem(data:Redeem):
    return call("/keys/redeem",USER,key=data.key)

@app.post("/test/status")
def status():
    return call("/status",USER)

@app.post("/test/users")
def users():
    return call("/users",OWNER)

@app.post("/test/update")
def update(data:Update):
    if data.action not in ("suspend","reactivate"):
        raise HTTPException(400,"Invalid action")
    return call("/accounts/update",OWNER,target_id=USER,action=data.action)

def smoke():
    with TestClient(app) as c:
        assert c.get("/").status_code==200
        key=c.post("/test/issue",json={"days":30}).json()["key"]
        assert c.post("/test/redeem",json={"key":key}).status_code==200
        assert c.post("/test/status",json={}).json()["active"]
        assert c.post("/test/update",json={"action":"suspend"}).status_code==200
        assert not c.post("/test/status",json={}).json()["active"]
        assert c.post("/test/update",json={"action":"reactivate"}).status_code==200
        assert c.post("/test/status",json={}).json()["active"]
        assert c.post("/test/users",json={}).status_code==200
        assert c.post("/publish",json={}).status_code==404
    print("Account workbench smoke checks passed.")

if __name__=="__main__":
    import sys
    if "--smoke" in sys.argv:
        smoke()
    else:
        import uvicorn
        uvicorn.run(app,host="127.0.0.1",port=8098,access_log=False)
