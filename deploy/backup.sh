#!/usr/bin/env bash
# Kunlik zaxira nusxa (cron). Batafsil: deploy/backup.py
# Telegramga yuborishni bot o'zi qiladi (har kuni 03:00), bu yerda faqat serverda nusxa
exec /opt/zamzam-bot/venv/bin/python /opt/zamzam-bot/deploy/backup.py --no-send "$@"
