"""zamzam.db zaxira nusxasi: serverda saqlaydi (14 kun) va birinchi adminga Telegram orqali yuboradi.
Server o'chib ketsa ham, buyurtmalar bazasi Telegram'da qoladi. Cron har kuni ishga tushiradi."""
import json
import os
import sqlite3
import sys
import time
import urllib.request
import uuid
from datetime import date
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
BK = APP / "backups"
BK.mkdir(exist_ok=True)
dst_path = BK / f"zamzam-{date.today()}.db"

src = sqlite3.connect(str(APP / "zamzam.db"))
dst = sqlite3.connect(str(dst_path))
src.backup(dst)
dst.close()
src.close()

for f in BK.glob("zamzam-*.db"):
    if time.time() - f.stat().st_mtime > 14 * 86400:
        f.unlink()

# .env dan token va admin ID ni o'qiymiz
env = {}
for line in (APP / ".env").read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.strip().startswith("#"):
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
token = env.get("BOT_TOKEN")
admins = [a for a in env.get("ADMIN_IDS", "").replace(" ", "").split(",") if a]
if not token or not admins or "--no-send" in sys.argv:
    sys.exit(0)

boundary = uuid.uuid4().hex
body = (
    f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n{admins[0]}\r\n"
    f"--{boundary}\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n"
    f"🗄 Baza zaxira nusxasi {date.today()}\r\n"
    f"--{boundary}\r\nContent-Disposition: form-data; name=\"disable_notification\"\r\n\r\ntrue\r\n"
    f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; filename=\"{dst_path.name}\"\r\n"
    "Content-Type: application/octet-stream\r\n\r\n"
).encode() + dst_path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendDocument", data=body,
                             headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
with urllib.request.urlopen(req, timeout=60) as r:
    print(json.loads(r.read()).get("ok"))
