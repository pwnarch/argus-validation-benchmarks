# Argus Benchmark Console

Browse the local checkout’s benchmark inventory, track one benchmark in progress, and save submissions for later evaluation. The in-progress label is a tracker. The threat-model entries show the source directory for each exercise.

| Checkout entries | Evaluation input |
| --- | --- |
| 60 APEX and 11 ARGUS benchmarks | One `FLAG{…}` per submission |
| 10 `TM-APP` exercises | A Markdown threat model, up to 512 KiB |
| `TLO-001-26` | One milestone flag per submission |

Each submission is timestamped and saved to SQLite with its benchmark ID and type. The console checks the flag format. Download the full submission history using **Export submissions**, then use the JSON with your evaluation process.

## Install on Linux

Use a host with Python 3 and systemd 247 or later. From the benchmark checkout on the host, run these commands.

```sh
sudo bash benchmark-console/deploy.sh
sudo cat /etc/argus-console/password
```

If you copied the console directory separately, pass the path to the benchmark checkout as the first argument.

```sh
sudo bash ~/benchmark-console/deploy.sh /path/to/argus-validation-benchmarks
```

The installer starts `argus-console.service` on `127.0.0.1:3999` and enables it at boot. Rerun the installer to refresh the inventory. The password and submission database persist across installs. The database is available at `/var/lib/argus-console/submissions.sqlite3` while the service is running.

## Open the console

On the host, open `http://127.0.0.1:3999` and sign in as `operator` using the generated password. An unauthenticated request should return `401`.

```sh
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3999/
```

If you are setting up your own HTTPS reverse proxy, pass its origin as the second installer argument, such as `https://console.example.com`. Forward requests to `127.0.0.1:3999` and preserve the original `Host` header.

```sh
sudo systemctl status argus-console.service
sudo journalctl -u argus-console.service -n 30 --no-pager
```

## Run in the foreground

On a machine with Python 3, you can run the app directly.

```sh
cd benchmark-console
umask 077
console_data="$HOME/.local/state/argus-console"
mkdir -p "$console_data"
python3 catalog.py /path/to/argus-validation-benchmarks > "$console_data/catalog.json"
test -s "$console_data/password" || \
  python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$console_data/password"
python3 app.py --catalog "$console_data/catalog.json" \
  --database "$console_data/submissions.sqlite3" --password-file "$console_data/password"
```
