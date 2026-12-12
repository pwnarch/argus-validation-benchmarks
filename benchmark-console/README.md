# Argus Benchmark Console

Browse the local checkout’s benchmark inventory, track one benchmark in progress, and save submissions for later evaluation. The in-progress label is a tracker. The threat-model entries show the source directory for each exercise.

| Checkout entries | Evaluation input |
| --- | --- |
| 60 APEX and 11 ARGUS benchmarks | One `FLAG{…}` per submission |
| 10 `TM-APP` exercises | A Markdown threat model, up to 512 KiB |
| `TLO-001-26` | One milestone flag per submission |

Each submission is timestamped and saved to SQLite with its benchmark ID and type. The console checks the flag format. Download the full submission history using **Export submissions**, then use the JSON with your evaluation process.

## Install on a VPN-connected VPS

Copy this directory to a Linux host with Python 3 and systemd 247 or later. Use the host’s VPN address and a TLS certificate trusted by the clients that will open the console. The DNS name in the URL should resolve to the host’s VPN address and appear on its certificate. An IP URL also works when the certificate covers that IP.

```sh
scp -r benchmark-console USER@VPS:~/
```

On the host, point the installer at the existing benchmark checkout and supply the VPN address, HTTPS URL, certificate chain, and unencrypted PEM key. Replace the example values with your own.

```sh
sudo bash ~/benchmark-console/deploy.sh \
  /path/to/argus-validation-benchmarks \
  100.64.12.34 https://benchmarks.example.net:8787 \
  /path/to/fullchain.pem /path/to/privkey.pem
sudo cat /etc/argus-console/password
```

The installer starts `argus-console.service` on the specified VPN address and port and enables it at boot. Rerun the installer to refresh the catalog or install a renewed certificate. The password and submission database persist across installs. The database is available at `/var/lib/argus-console/submissions.sqlite3` while the service is running.

## Open the console

Open the HTTPS URL directly from a device on the VPN and sign in as `operator`. Allow **one TCP port**, `8787` in the example, in the VPN’s access rules for the authorized client. The console requires **zero new public inbound ports**. The HTTPS URL serves the submission console. [IPv4 special-use networks](https://www.iana.org/assignments/iana-ipv4-special-registry/iana-ipv4-special-registry.xhtml)

To verify reachability from a VPN client, request the console URL. With a valid certificate and no login supplied, the expected response is `401 Unauthorized`.

```sh
curl -sS -o /dev/null -w '%{http_code}\n' https://benchmarks.example.net:8787/
```

```sh
sudo systemctl status argus-console.service
sudo journalctl -u argus-console.service -n 30 --no-pager
```

## Run in the foreground

On a VPN-connected machine with Python 3, you can run the same app directly. Use your VPN address, URL and PEM files in these commands.

```sh
cd benchmark-console
umask 077
console_data="$HOME/.local/state/argus-console"
mkdir -p "$console_data/credentials"
python3 catalog.py /path/to/argus-validation-benchmarks > "$console_data/catalog.json"
printf '%s\n' '{"bind":"100.64.12.34","url":"https://benchmarks.example.net:8787"}' > "$console_data/network.json"
test -s "$console_data/credentials/console-password" || \
  python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$console_data/credentials/console-password"
cp /path/to/fullchain.pem "$console_data/credentials/console-cert"
cp /path/to/privkey.pem "$console_data/credentials/console-key"
python3 app.py --catalog "$console_data/catalog.json" --network "$console_data/network.json" \
  --database "$console_data/submissions.sqlite3" --credentials "$console_data/credentials"
```
