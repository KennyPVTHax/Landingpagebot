"""
config.py — load settings from .env
"""
import os
import json
from dotenv import load_dotenv

load_dotenv()

# Telegram
BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_IDS = [int(x) for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip()]
MINI_APP_SECRET = os.environ.get("MINI_APP_SECRET", "")  # for validating Mini App init data

# Internal API
INTERNAL_TOKEN = os.environ["INTERNAL_TOKEN"]
API_PORT = int(os.environ.get("API_PORT", "8090"))

# DB
DB_PATH = os.environ.get("DB_PATH", "/root/landingmini/db.sqlite3")

# Cloudflare account pool — JSON array of objects
# [{"api_token":"...","account_id":"...","d1_id":"...","d1_name":"...","worker_name":"...","pages_project":"...","public_origin":"..."}]
CF_ACCOUNTS = json.loads(os.environ["CF_ACCOUNTS"])

# GitHub account pool — JSON array of objects
# [{"token":"...","owner":"...","repo":"..."}]
GH_ACCOUNTS = json.loads(os.environ["GH_ACCOUNTS"])

# Webhook (for download notify from CF Worker)
WEBHOOK_HOST = os.environ.get("WEBHOOK_HOST", "")  # e.g. 200.141.10.44
WEBHOOK_PORT = int(os.environ.get("WEBHOOK_PORT", "8090"))
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")
