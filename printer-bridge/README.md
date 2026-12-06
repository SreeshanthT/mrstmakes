# Mr. ST Makes printer bridge

The Bambu Lab printers report their state only on the shop network. The bridge runs on a PC or Raspberry Pi on that network. It reads each printer and sends the state to the Ops core, so the admin panel shows the printers live, and batches can later finish themselves from the printer's report (#84).

```
printers (LAN, MQTT over TLS :8883, FTPS :990)  <--  msm-bridge  -->  Ops core API (HTTPS, outbound only)
```

Every connection starts from the shop. No port needs to be opened on the router.

## What it reads

- **State:** idle, preparing, printing, paused, finished or failed.
- **The job:** name and file, progress %, layer, remaining minutes, nozzle and bed temperature, and the printer's error code.
- **The slicer's estimate**, when a job starts. Grams are given per *filament number* in the sliced project (1, 2, ...), not per AMS tray; when a batch is started, each filament number is matched to a spool. The bridge downloads the job's `.3mf` from the printer and reads the predicted print time and the grams of each filament slot. This is the slicer's estimate, not a weighed amount. If the file can't be fetched, the job is still reported, just without an estimate.
- **The objects on the plate**, from the same file: one entry per piece (copies included) with its object name and id. The Ops core matches each name to a part of the batch's product (for example `DINO-01_Leg` is the part Leg), so name the objects in Bambu Studio after the part. Objects skipped on the printer ("skip object") are reported by id and are not counted as printed.

The bridge only reads. It never starts, pauses or stops a print.

## 1. Prepare each printer

On the printer's screen (A1: **Settings → WLAN / Network**):

1. Note its **IP address**. A fixed IP or a DHCP reservation on the router is best, so it does not change.
2. Note its **serial number** (Settings → Device).
3. Turn on **LAN mode** (LAN Only Mode) and note the 8-character **access code**.
4. On newer firmware, also turn on **Developer mode** if it is offered. Without it, the printer may refuse third-party connections, and `msm-bridge check` shows "login refused".

Turning LAN mode off and on again can give a new access code. If that happens, enter it again in the panel.

## 2. Enter the printers in the panel

In the admin panel, open **Printers → edit printer → Connection**. Choose "Bambu Lab (LAN)" and enter the IP, the serial and the access code. The code is stored encrypted and is never shown again; only the bridge receives it.

## 3. Make a bridge token

On the Ops core server:

```
python manage.py create_bridge shop-pc
```

It prints a token once. Keep it on the shop PC only: anyone holding it can read the printers' access codes. Commands to manage the token:

- `--rotate` makes a new token;
- `--deactivate` switches the token off;
- `--activate` switches it on again.

## 4. Install and configure the bridge

Python 3.11 or newer is needed.

```
python -m venv .venv
.venv\Scripts\activate            # Windows   (Linux / Pi: source .venv/bin/activate)
pip install ./printer-bridge
```

Put a `bridge.toml` file in the folder where the bridge runs, or set the same values as environment variables:

```toml
api_url = "https://ops.example.com/api/v1"   # MSM_API_URL
bridge_token = "the token from step 3"       # MSM_BRIDGE_TOKEN
push_seconds = 10                            # MSM_PUSH_SECONDS: heartbeat (a change is sent at once)
refresh_seconds = 300                        # MSM_REFRESH_SECONDS: how often the printer list is read again
log_file = "msm-bridge.log"                  # MSM_LOG_FILE: optional, rotates at 2 MB
```

`http://` is only allowed for `localhost`. Anything else must use `https://`, because the token and the printer codes travel over it.

Test everything once:

```
msm-bridge check
```

The check prints `API: ok` and, for each printer, whether it is connected, the login was refused, or there was no answer.

Then run it:

```
msm-bridge run          # --verbose for debug logs
```

## 5. Keep it running

- **Windows:** use Task Scheduler to start it at log-on.
  - Program: `C:\path\.venv\Scripts\msm-bridge.exe`
  - Arguments: `run`
  - Start in: the folder with `bridge.toml`
  - Tick "Run whether user is logged on or not" and "Restart on failure".
- **Raspberry Pi / Linux:** create `/etc/systemd/system/msm-bridge.service`:

  ```ini
  [Unit]
  Description=Mr. ST Makes printer bridge
  After=network-online.target

  [Service]
  WorkingDirectory=/home/pi/msm-bridge
  ExecStart=/home/pi/msm-bridge/.venv/bin/msm-bridge run
  Restart=always
  RestartSec=10

  [Install]
  WantedBy=multi-user.target
  ```

  Then `sudo systemctl enable --now msm-bridge`.

## How it behaves

- **Printers:** each printer has its own connection. A dropped printer is retried every 2 s, doubling up to 60 s.
- **Printer list:** changes made in the panel are picked up at the next refresh. Added printers start, removed ones stop, and a changed IP or code reconnects.
- **Pushing status:** a change is sent within a second. Every printer is sent at least every `push_seconds`, so the panel can tell an idle printer from an offline one.
- **When the Ops core is down:** only each printer's newest state is kept and sent when the API is back. Nothing piles up.
- **Logs:** the access codes and the token are never written to the logs.
- **Encryption:** the link to the printer is encrypted, but the printer's self-signed certificate is not checked. This is fine on the shop LAN; never point the bridge at printers over the internet.

## Development

```
pip install -e "printer-bridge[dev]"
python -m pytest printer-bridge -q
```

The tests need no network. They use recorded A1 report shapes (`tests/data/`), a generated `.3mf`, a fake MQTT client, a fake FTP server and a fake API. `scripts/ci.sh` runs them.
