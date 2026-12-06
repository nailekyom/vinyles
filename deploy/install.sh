#!/usr/bin/env bash
# Installe le site dans un conteneur LXC Debian 12. À lancer en root depuis le dépôt cloné :
#   bash /opt/vinyles/deploy/install.sh
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_USER=vinyles
PORT="${PORT:-8000}"

echo "==> Paquets système"
apt-get update
apt-get install -y python3 python3-venv git

echo "==> Utilisateur système $APP_USER"
if ! id "$APP_USER" >/dev/null 2>&1; then
  useradd --system --home-dir "$APP_DIR" --no-create-home --shell /usr/sbin/nologin "$APP_USER"
fi

echo "==> Environnement Python"
python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install --quiet --upgrade pip
"$APP_DIR/venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"

echo "==> Configuration (.env)"
if [ ! -f "$APP_DIR/.env" ]; then
  SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  sed "s/^SECRET_KEY=.*/SECRET_KEY=$SECRET/" "$APP_DIR/.env.example" > "$APP_DIR/.env"
fi
chown root:"$APP_USER" "$APP_DIR/.env"
chmod 640 "$APP_DIR/.env"

echo "==> Dossier de données"
mkdir -p "$APP_DIR/data/covers"
chown -R "$APP_USER:$APP_USER" "$APP_DIR/data"
chmod 750 "$APP_DIR/data"

echo "==> Service systemd"
sed "s#/opt/vinyles#$APP_DIR#g; s#0.0.0.0:8000#0.0.0.0:$PORT#" \
  "$APP_DIR/deploy/vinyles.service" > /etc/systemd/system/vinyles.service
systemctl daemon-reload
systemctl enable vinyles
systemctl restart vinyles

IP="$(hostname -I | awk '{print $1}')"
cat <<EOF

Installation terminée, le site tourne sur http://$IP:$PORT

Étapes suivantes :
 1. Créer le compte admin :
      runuser -u $APP_USER -- $APP_DIR/venv/bin/flask --app $APP_DIR/app.py set-password
 2. (Optionnel) Ajouter ton jeton Discogs dans $APP_DIR/.env, puis :
      systemctl restart vinyles
 3. Cloudflare Zero Trust > Networks > Tunnels > chezmoy > Public Hostname :
      vinyles.chezmoy.com  ->  HTTP  ->  $IP:$PORT
EOF
