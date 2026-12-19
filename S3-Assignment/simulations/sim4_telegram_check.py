"""Simulation 4 (Part A): Telegram Bot Connectivity Check (read-only getMe).

Loads TELEGRAM_BOT_TOKEN from S3-Assignment/.env. Never prints the token.
"""
import os
import time
import requests
from dotenv import load_dotenv

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(_ROOT, "backend", ".env")
load_dotenv(ENV_PATH if os.path.exists(ENV_PATH) else os.path.join(_ROOT, ".env"))

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN not found in .env")

t0 = time.perf_counter()
resp = requests.get(f"https://api.telegram.org/bot{TOKEN}/getMe", timeout=15)
dt = time.perf_counter() - t0
print(f"GET /getMe -> HTTP {resp.status_code} in {dt:.2f}s")
data = resp.json()
if data.get("ok"):
    bot = data["result"]
    print(f"  ok=True | id={bot.get('id')} | name={bot.get('first_name')} | username=@{bot.get('username')}")
    print(f"  can_join_groups={bot.get('can_join_groups')} | supports_inline={bot.get('supports_inline_queries')}")
else:
    print(f"  ok=False | description={data.get('description')}")
