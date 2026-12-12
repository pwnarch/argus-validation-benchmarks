#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 5 ]]; then
    printf 'Usage: sudo %s BENCHMARK_REPO VPN_IP HTTPS_URL CERT_PEM KEY_PEM\n' "$0" >&2
    exit 2
fi
if [[ "$EUID" -ne 0 ]]; then
    printf 'Run this installer with sudo or as root.\n' >&2
    exit 1
fi
if [[ ! -d /run/systemd/system || ! -x /usr/bin/python3 ]]; then
    printf 'This installer requires Linux with systemd and /usr/bin/python3.\n' >&2
    exit 1
fi
read -r _ systemd_version _ < <(systemctl --version)
if [[ ! "$systemd_version" =~ ^[0-9]+$ ]] || (( systemd_version < 247 )); then
    printf 'This installer requires systemd 247 or later.\n' >&2
    exit 1
fi

repo=$(cd -- "$1" && pwd -P)
vpn_ip=$2
url=$3
cert=$4
key=$5
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
app_dir=/opt/argus-console
config_dir=/etc/argus-console

exec 9>/run/argus-console-deploy.lock
flock 9

umask 077
stage=$(mktemp -d)
password_tmp=
trap 'rm -f -- "$stage/"{network.json,catalog.json,tls.crt,tls.key}; rmdir -- "$stage"; if [[ -n "$password_tmp" ]]; then rm -f -- "$password_tmp"; fi' EXIT
install -m 0600 -- "$cert" "$stage/tls.crt"
install -m 0600 -- "$key" "$stage/tls.key"
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 - "$source_dir" "$vpn_ip" "$url" "$stage" > "$stage/network.json" <<'PY'
import json
import sys
from pathlib import Path

source_dir, vpn_ip, url, stage = sys.argv[1:]
sys.path.insert(0, source_dir)
from app import load_tls, parse_network

try:
    address, _, authority = parse_network(vpn_ip, url)
    load_tls(Path(stage) / "tls.crt", Path(stage) / "tls.key")
except (ValueError, OSError) as error:
    sys.exit(str(error))
print(json.dumps({"bind": str(address), "url": f"https://{authority}"}))
PY
/usr/bin/python3 "$source_dir/catalog.py" "$repo" > "$stage/catalog.json"

install -d -m 0755 "$app_dir" "$app_dir/web" "$config_dir"
install -m 0644 "$source_dir/app.py" "$app_dir/app.py"
install -m 0644 "$source_dir/web/"{index.html,app.css,app.js} "$app_dir/web/"
install -m 0644 "$stage/catalog.json" "$stage/network.json" "$config_dir/"
install -m 0600 "$stage/tls.crt" "$stage/tls.key" "$config_dir/"
if [[ ! -f "$config_dir/password" ]]; then
    password_tmp=$(mktemp "$config_dir/.password.XXXXXX")
    /usr/bin/python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$password_tmp"
    mv -- "$password_tmp" "$config_dir/password"
    password_tmp=
fi

cat > /etc/systemd/system/argus-console.service <<'EOF'
[Unit]
Description=Argus benchmark submission console
Wants=network-online.target
After=network-online.target

[Service]
Type=notify
ExecStart=/usr/bin/python3 /opt/argus-console/app.py --catalog /etc/argus-console/catalog.json --database /var/lib/argus-console/submissions.sqlite3 --network /etc/argus-console/network.json
DynamicUser=yes
StateDirectory=argus-console
StateDirectoryMode=0700
LoadCredential=console-password:/etc/argus-console/password
LoadCredential=console-cert:/etc/argus-console/tls.crt
LoadCredential=console-key:/etc/argus-console/tls.key
UMask=0077
ProtectHome=yes
ProtectSystem=strict
PrivateTmp=yes
NoNewPrivileges=yes
TimeoutStartSec=15
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
chmod 0644 /etc/systemd/system/argus-console.service

systemctl daemon-reload
if ! systemctl restart argus-console.service; then
    journalctl -u argus-console.service -n 20 --no-pager >&2
    exit 1
fi
systemctl enable argus-console.service
printf '\nConsole ready at %s on the VPN.\n' "$url"
printf 'Username: operator\nPassword: sudo cat %s/password\n' "$config_dir"
