#!/usr/bin/env bash
set -euo pipefail

if [[ $# -gt 2 ]]; then
    printf 'Usage: sudo %s [BENCHMARK_REPO] [HTTPS_PROXY_ORIGIN]\n' "$0" >&2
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

source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
repo=$(cd -- "${1:-$source_dir/..}" && pwd -P)
proxy_origin=${2:-}
app_dir=/opt/argus-console
config_dir=/etc/argus-console

exec 9>/run/argus-console-deploy.lock
flock 9

umask 077
catalog=$(mktemp)
password_tmp=
trap 'rm -f -- "$catalog"; if [[ -n "$password_tmp" ]]; then rm -f -- "$password_tmp"; fi' EXIT
PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 - "$source_dir" "$proxy_origin" <<'PY'
import sys

source_dir, origin = sys.argv[1:]
sys.path.insert(0, source_dir)
from app import proxy_authority

try:
    if origin:
        proxy_authority(origin)
except ValueError as error:
    sys.exit(str(error))
PY
/usr/bin/python3 "$source_dir/catalog.py" "$repo" > "$catalog"

install -d -m 0755 "$app_dir" "$app_dir/web" "$config_dir"
install -m 0644 "$source_dir/app.py" "$app_dir/app.py"
install -m 0644 "$source_dir/web/"{index.html,app.css,app.js} "$app_dir/web/"
install -m 0644 "$catalog" "$config_dir/catalog.json"
printf 'ARGUS_CONSOLE_PROXY_ORIGIN=%s\n' "$proxy_origin" > "$config_dir/environment"
if [[ ! -f "$config_dir/password" ]]; then
    password_tmp=$(mktemp "$config_dir/.password.XXXXXX")
    /usr/bin/python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$password_tmp"
    mv -- "$password_tmp" "$config_dir/password"
    password_tmp=
fi

cat > /etc/systemd/system/argus-console.service <<'EOF'
[Unit]
Description=Argus benchmark submission console

[Service]
Type=notify
EnvironmentFile=/etc/argus-console/environment
ExecStart=/usr/bin/python3 /opt/argus-console/app.py --catalog /etc/argus-console/catalog.json --database /var/lib/argus-console/submissions.sqlite3
DynamicUser=yes
StateDirectory=argus-console
StateDirectoryMode=0700
LoadCredential=console-password:/etc/argus-console/password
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
printf '\nConsole ready at http://127.0.0.1:3999 on this host.\n'
printf 'Username: operator\nPassword: sudo cat %s/password\n' "$config_dir"
