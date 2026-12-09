#!/usr/bin/env bash
# One-time VM setup (Debian/Ubuntu). Run as root from the folder holding the uploaded files:
#   deskpilot-backend, deskpilot.service, env, [deskpilot.db], [web/ = the browser client's build, web/dist]
# usage: sudo ./setup.sh <domain>
set -euo pipefail
DOMAIN="$1"

apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq caddy

id deskpilot >/dev/null 2>&1 || useradd --system --home /var/lib/deskpilot --shell /usr/sbin/nologin deskpilot
install -d -o deskpilot -g deskpilot -m 700 /var/lib/deskpilot
install -d -m 755 /opt/deskpilot
install -d -m 700 /etc/deskpilot

install -m 755 deskpilot-backend /opt/deskpilot/deskpilot-backend
install -m 600 env /etc/deskpilot/env
if [ -f deskpilot.db ] && [ ! -f /var/lib/deskpilot/deskpilot.db ]; then
  install -o deskpilot -g deskpilot -m 600 deskpilot.db /var/lib/deskpilot/deskpilot.db
fi
install -m 644 deskpilot.service /etc/systemd/system/deskpilot.service
if [ -d web ]; then  # the browser client, served at /app (DP_WEB_DIR)
  rm -rf /opt/deskpilot/web && cp -r web /opt/deskpilot/web && chmod -R a+rX /opt/deskpilot/web
  grep -q '^DP_WEB_DIR=' /etc/deskpilot/env || echo 'DP_WEB_DIR=/opt/deskpilot/web' >> /etc/deskpilot/env
fi

if [ -d site ]; then  # the marketing website (website/dist), served at / on lapwing.club
  rm -rf /opt/deskpilot/site && cp -r site /opt/deskpilot/site && chmod -R a+rX /opt/deskpilot/site
fi

if [ -f Caddyfile ]; then  # production: lapwing.club (site + backend paths), www redirect, old address
  install -m 644 Caddyfile /etc/caddy/Caddyfile
else
  cat > /etc/caddy/Caddyfile <<CADDY
$DOMAIN {
	reverse_proxy 127.0.0.1:8080
}
CADDY
fi

systemctl daemon-reload
systemctl enable --now deskpilot
systemctl restart deskpilot
systemctl enable caddy
systemctl restart caddy
sleep 2
systemctl is-active deskpilot caddy
curl -fsS http://127.0.0.1:8080/healthz && echo
