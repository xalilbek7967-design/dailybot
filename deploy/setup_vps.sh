#!/usr/bin/env bash
# Ubuntu VPS (Oracle Cloud Always Free / Google Cloud e2-micro) ga botni o'rnatish.
# Ishlatish: bot papkasini serverga ~/bot ga yuklang (.env bilan birga), keyin:
#     bash ~/bot/deploy/setup_vps.sh
# Bot systemd xizmati sifatida doimiy ishlaydi, server qayta yonganda o'zi ishga tushadi.
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SERVICE=moliya-bot
RUN_USER="$(whoami)"

if [ ! -f "$APP_DIR/.env" ]; then
    echo "[XATO] $APP_DIR/.env topilmadi. BOT_TOKEN yozilgan .env faylini yuklang." >&2
    exit 1
fi

echo ">> Python o'rnatilmoqda..."
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip

echo ">> Virtual muhit va kutubxonalar..."
python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"
mkdir -p "$APP_DIR/data"

echo ">> systemd xizmati yaratilmoqda..."
sudo tee /etc/systemd/system/$SERVICE.service > /dev/null <<EOF
[Unit]
Description=Moliya va rejalar Telegram boti
After=network-online.target
Wants=network-online.target

[Service]
User=$RUN_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/.venv/bin/python main.py
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now $SERVICE

echo ">> Kunlik zaxira nusxa (har kuni 03:00, oxirgi 14 kun saqlanadi)..."
mkdir -p "$APP_DIR/backups"
( crontab -l 2>/dev/null | grep -v "$SERVICE-backup" ; \
  echo "0 3 * * * $APP_DIR/.venv/bin/python -c \"import sqlite3,datetime; s=sqlite3.connect('$APP_DIR/data/bot.db'); d=sqlite3.connect('$APP_DIR/backups/bot-'+datetime.date.today().isoformat()+'.db'); s.backup(d); d.close(); s.close()\" && find $APP_DIR/backups -name 'bot-*.db' -mtime +14 -delete # $SERVICE-backup" ) | crontab -

sleep 3
sudo systemctl --no-pager status $SERVICE | head -n 12
echo
echo "Tayyor! Loglar: sudo journalctl -u $SERVICE -f"
