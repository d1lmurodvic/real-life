#!/usr/bin/env bash
# Real life zam-zam botini Ubuntu serverga o'rnatish (Ubuntu 22.04 / 24.04, x86_64 va ARM/aarch64).
# Ishlatish: bot papkasi ichida:   sudo bash deploy/install.sh
# Qayta ishga tushirish xavfsiz: yangilash uchun ham shu skriptni ishlating.
set -euo pipefail

APP_DIR=/opt/zamzam-bot
APP_USER=zamzam
SERVICE=zamzam-bot
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ "$(id -u)" -ne 0 ]; then
  echo "❗️ sudo bilan ishga tushiring: sudo bash deploy/install.sh"; exit 1
fi

echo "==> 1/6 Kerakli dasturlar o'rnatilmoqda"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip rsync >/dev/null

# Kam xotirali serverlar (masalan Oracle AMD micro, 1 GB) uchun swap
MEM_MB=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
if [ "$MEM_MB" -lt 2000 ] && ! swapon --show | grep -q .; then
  echo "    xotira kam (${MEM_MB} MB): 1 GB swap qo'shilmoqda"
  if fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile; then
    grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  else
    echo "    swap qo'shilmadi, davom etamiz"
  fi
fi

echo "==> 2/6 '$APP_USER' foydalanuvchisi"
id -u "$APP_USER" >/dev/null 2>&1 || useradd --system --home "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
mkdir -p "$APP_DIR" "$APP_DIR/backups"

echo "==> 3/6 Fayllar $APP_DIR ga ko'chirilmoqda"
if [ "$SRC_DIR" != "$APP_DIR" ]; then
  # kod har doim yangilanadi; .env va baza serverda bo'lmasa, birinchi marta ko'chiriladi
  rsync -a --exclude '.env' --exclude 'zamzam.db*' --exclude 'bot.log' --exclude 'backups/' \
        --exclude 'venv/' --exclude '__pycache__/' --exclude '.git/' "$SRC_DIR"/ "$APP_DIR"/
  if [ ! -f "$APP_DIR/.env" ] && [ -f "$SRC_DIR/.env" ]; then cp "$SRC_DIR/.env" "$APP_DIR/.env"; fi
  if [ ! -f "$APP_DIR/zamzam.db" ] && [ -f "$SRC_DIR/zamzam.db" ]; then
    echo "    eski baza (zamzam.db) ko'chirildi"
    cp "$SRC_DIR/zamzam.db" "$APP_DIR/zamzam.db"
  fi
fi

if [ ! -f "$APP_DIR/.env" ]; then
  cp "$APP_DIR/.env.example" "$APP_DIR/.env"
  echo "❗️ $APP_DIR/.env yaratildi, lekin bo'sh. To'ldiring:  nano $APP_DIR/.env"
  echo "   keyin skriptni qayta ishga tushiring."
  chown -R "$APP_USER:$APP_USER" "$APP_DIR"; chmod 600 "$APP_DIR/.env"
  exit 1
fi
if ! grep -qE '^BOT_TOKEN=.+' "$APP_DIR/.env"; then
  echo "❗️ .env da BOT_TOKEN bo'sh. To'ldiring:  nano $APP_DIR/.env"; exit 1
fi

echo "==> 4/6 Python kutubxonalari"
[ -d "$APP_DIR/venv" ] || python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q --upgrade pip
"$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

chown -R "$APP_USER:$APP_USER" "$APP_DIR"
chmod 600 "$APP_DIR/.env"
chmod +x "$APP_DIR/deploy/backup.sh" "$APP_DIR/deploy/install.sh"

echo "==> 5/6 Avtomatik ishga tushish (systemd)"
cp "$APP_DIR/deploy/zamzam-bot.service" /etc/systemd/system/$SERVICE.service
systemctl daemon-reload
systemctl enable $SERVICE >/dev/null 2>&1
systemctl restart $SERVICE

echo "==> 6/6 Har kuni 03:00 (Toshkent) da bazaning zaxira nusxasi: serverda 14 kun + adminga Telegram'da"
# server vaqti UTC: 22:00 UTC = 03:00 Toshkent
echo "0 22 * * * $APP_USER $APP_DIR/deploy/backup.sh >/dev/null 2>&1" > /etc/cron.d/zamzam-bot-backup
chmod 644 /etc/cron.d/zamzam-bot-backup

sleep 3
if systemctl is-active --quiet $SERVICE; then
  echo ""
  echo "✅ Bot ishlayapti!"
  echo "   Holati:   systemctl status $SERVICE"
  echo "   Jurnal:   journalctl -u $SERVICE -f"
  echo "   Qayta yoqish: systemctl restart $SERVICE"
else
  echo "❌ Bot ishga tushmadi. Xatoni ko'ring:  journalctl -u $SERVICE -n 50 --no-pager"
  exit 1
fi
