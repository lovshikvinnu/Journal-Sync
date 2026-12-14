# Journal Sync

Personal local-network Android-to-Windows video uploader for the 100-day video journal challenge.

> **Current Stage:** Phase 5 — One-Click Windows Server Management.  
> Background PowerShell startup/shutdown/status scripts, `.env` configuration loading, graceful request-draining shutdown, and Desktop shortcut installation are active alongside the offline-first PWA and 100-Day Journey dashboard.

## Architecture

```text
Android Chrome (Installed PWA over HTTPS)
   ├── Offline (Laptop OFF) -> Service Worker (shell-v6) serves cached UI
   │                           IndexedDB (journal_sync_offline_db) stores video Blobs locally
   └── Online  (Laptop ON)  -> /api/health detected -> Auto-sync reconciles queue_id -> POST /api/upload
                                 ▼
Flask Server (run.py + backend/app.py)
   ├── GET /                         -> Mobile-first PWA upload, offline queue & 100-Day Journey UI
   ├── GET /api/health               -> Connectivity & max upload metadata (JSON)
   ├── GET /api/archive/next         -> Bearer-authenticated next Day<N>.mp4 + available days (JSON)
   ├── GET /api/upload/status/<id>   -> Idempotent queue_id commit lookup (JSON)
   ├── GET /api/history              -> Bearer-authenticated progress, 100-day grid & timeline (JSON)
   ├── PATCH /api/history/<day>      -> Explicit entry classification / recording date updates (JSON)
   └── POST /api/upload              -> Bearer Auth + HTTPS guard -> UploadService -> ArchiveManager -> C:\100 days
```

## Project Structure

```text
Journal-sync/
├── backend/
│   ├── __init__.py
│   ├── app.py                  # Flask app factory, loopback-only ProxyFix, logging, error handlers
│   ├── certs.py                # Local Development CA + SAN leaf TLS certificate generator CLI
│   ├── config.py               # Centralized environment-driven configuration
│   ├── network.py              # LAN IPv4 auto-detection, loopback checks, SSLContext builder
│   ├── routes/
│   │   ├── __init__.py
│   │   ├── health.py           # GET /api/health endpoint
│   │   └── upload.py           # POST /api/upload (Bearer auth + non-local HTTPS guard)
│   └── services/
│       ├── __init__.py
│       ├── archive_manager.py  # Single-process archive lock, Day<N>.mp4 numbering, collision checks
│       └── upload_service.py   # MP4 ftyp validation, SHA-256 deduplication, atomic os.replace commit
├── frontend/
│   ├── index.html              # Phase 1 mobile-first PWA shell
│   ├── css/style.css
│   ├── js/app.js
│   ├── manifest.json
│   ├── sw.js
│   └── assets/
├── certs/                      # Local TLS certificates (gitignored; never commit *.key files)
├── tests/
│   ├── conftest.py
│   ├── test_archive_manager.py
│   ├── test_network_https.py
│   └── test_upload_api.py
├── requirements.txt
├── .gitignore
├── run.py
└── README.md
```

## Setup (Windows PowerShell)

1. Open PowerShell in the project directory:
   ```powershell
   cd C:\PROJECTS\Journal-sync
   ```
2. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
3. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```

## Configuration

All settings are configured via environment variables in `backend/config.py`:

| Variable | Default | Description |
| --- | --- | --- |
| `JOURNAL_SYNC_ARCHIVE_DIR` | `C:\100 days` | Directory where `Day<N>.mp4` recordings are stored |
| `JOURNAL_SYNC_UPLOAD_TOKEN` | *(none)* | Required Bearer token for `POST /api/upload` (fails closed if unset) |
| `JOURNAL_SYNC_MAX_UPLOAD_MB` | `2048` | Maximum allowed upload size in MiB (default 2048 MiB / 2 GiB) |
| `JOURNAL_SYNC_HOST` | `127.0.0.1` | Bind address (`127.0.0.1` localhost default; `0.0.0.0` for LAN) |
| `JOURNAL_SYNC_PORT` | `5000` | Server TCP port |
| `JOURNAL_SYNC_SSL_CERT` | *(none)* | Path to PEM server certificate (`certs\server.crt`) |
| `JOURNAL_SYNC_SSL_KEY` | *(none)* | Path to PEM private key (`certs\server.key`) |
| `JOURNAL_SYNC_TRUST_PROXY` | `false` | Honor `X-Forwarded-*` headers only from loopback (`127.0.0.1`/`::1`) proxy peers |
| `JOURNAL_SYNC_DEBUG` | `false` | Enable debug logging/mode (`true`/`false`) |
| `JOURNAL_SYNC_URL_SCHEME` | `http` (or `https` when TLS paths are set) | Preferred URL scheme |

> **Security guard:** `run.py` refuses to bind plain HTTP to a non-loopback address (`0.0.0.0` or LAN IP) unless TLS certificates (`JOURNAL_SYNC_SSL_CERT` + `JOURNAL_SYNC_SSL_KEY`) or a loopback reverse proxy (`JOURNAL_SYNC_TRUST_PROXY=true`) are configured.

### Generating a Secure Upload Token

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## HTTPS & Local LAN Setup

### 1. Generate the Local Development CA & SAN Certificate

Run the certificate generator on your Windows laptop:

```powershell
.\.venv\Scripts\Activate.ps1
python -m backend.certs
```

This detects your active LAN IPv4 address automatically and creates files under `certs\` (gitignored and never served by Flask):
- `certs\journal-sync-ca.crt` — Local CA public certificate (**transfer this file only** to Android).
- `certs\journal-sync-ca.key` — CA private key (**keep private on this laptop**).
- `certs\server.crt` — Server leaf certificate with SANs for `127.0.0.1`, `localhost`, and your LAN IP (valid 365 days).
- `certs\server.key` — Server private key (**keep private on this laptop**).

*(If you already use `mkcert`, you can point `JOURNAL_SYNC_SSL_CERT` and `JOURNAL_SYNC_SSL_KEY` to your `mkcert` files instead.)*

### 2. Install the CA Certificate on Android (Explicit User Action)

1. Copy **only** `C:\PROJECTS\Journal-sync\certs\journal-sync-ca.crt` to your Android phone (for example via USB cable or local transfer). **Never copy `.key` files.**
2. On Android, open **Settings → Security & privacy → More security settings → Encryption & credentials → Install a certificate → CA certificate**.
   *(Menu names vary slightly by Android vendor; search **CA certificate** in Settings if needed.)*
3. Tap **Install anyway** when Android warns about CA certificates, unlock with your PIN/biometrics, and select `journal-sync-ca.crt`.
4. Force-close and reopen **Android Chrome** so it reloads the user trust store.

> **Important Android trust note:** User-installed CA certificates are trusted by **Android Chrome** and system WebView, but many third-party Android apps (including Firefox unless `security.enterprise_roots.enabled` is turned on) ignore user-installed CAs by default.

### 3. Windows Firewall Permission (Manual Step)

When binding to `0.0.0.0` for the first time, Windows Defender Firewall may prompt you to allow `python.exe` on **Private networks** (your home Wi-Fi).
- Approve **Private networks** only (keep **Public networks** unchecked).
- If Android times out connecting and no prompt appeared, open **Windows Defender Firewall → Allow an app or feature through Windows Defender Firewall** (or create a Private-profile inbound TCP rule for port `5000`).

### 4. Start the Server over HTTPS on Local Wi-Fi

#### Option A: Unified Desktop Control Panel & One-Click Scripts (Recommended)

1. Copy `.env.example` to `.env` in `C:\PROJECTS\Journal-sync` and set your generated token in `JOURNAL_SYNC_UPLOAD_TOKEN`:
   ```powershell
   Copy-Item .env.example .env
   ```
2. Install the single **Journal Sync** Windows Desktop shortcut (automatically removes the legacy `Start Journal Sync`, `Stop Journal Sync`, and `Journal Sync Status` shortcuts without touching any unrelated shortcuts):
   ```powershell
   .\install_shortcuts.ps1
   ```
3. Double-click **Journal Sync** on your Desktop (or run `.\.venv\Scripts\pythonw.exe .\journal_sync_panel.py`).
   - Opens the dark-themed native Tkinter control panel using `.venv\Scripts\pythonw.exe` (no terminal window).
   - Displays live server state (`Running` / `Stopped` / `Starting` / `Stopping` / `Error`), PID, HTTPS port, detected LAN IP, LAN HTTPS URL, strict TLS `/api/health` verification result, and last check timestamp every 4 seconds.
   - Reuses `start_journal_sync.ps1`, `stop_journal_sync.ps1`, and `status_journal_sync.ps1 -Json` directly — closing the panel leaves the backend running independently, and reopening it reattaches to the live server status.
4. For CLI usage, `.\start_journal_sync.ps1`, `.\stop_journal_sync.ps1`, and `.\status_journal_sync.ps1` (`-Json` supported) continue to work directly.

#### Option B: Manual Foreground PowerShell Start

```powershell
.\.venv\Scripts\Activate.ps1
$env:JOURNAL_SYNC_HOST = "0.0.0.0"
$env:JOURNAL_SYNC_PORT = "5000"
$env:JOURNAL_SYNC_SSL_CERT = "certs\server.crt"
$env:JOURNAL_SYNC_SSL_KEY = "certs\server.key"
$env:JOURNAL_SYNC_UPLOAD_TOKEN = "<paste-generated-token>"
python run.py
```

The startup banner prints both your local URL and detected LAN URL:

```text
Journal Sync starting (HTTPS)...
  Local URL: https://127.0.0.1:5000
  LAN URL:   https://<your-lan-ip>:5000
```

*(For localhost-only development without TLS, simply run `python run.py` with default `127.0.0.1`.)*

### 5. Access & Install on Android Chrome

1. Ensure your Android phone and Windows laptop are on the **same Wi-Fi network** (with AP/client isolation disabled on the router).
2. Open **Android Chrome** and visit `https://<your-lan-ip>:5000`.
3. Verify the padlock icon appears with no certificate warning and the **Server Connection** card displays `Connected (ok)`.
4. Open Chrome's `⋮` menu and tap **Add to Home screen** / **Install app** to install the Journal Sync PWA.

## API Endpoints

- **`GET /api/health`** — Returns JSON `{"application": "Journal Sync", "status": "ok", "version": "0.2.0", "max_upload_mb": 2048}`.
- **`GET /api/archive/next`** — Requires `Authorization: Bearer <token>` (and HTTPS for non-loopback requests); returns `{"status": "ok", "next_day": 10, "next_filename": "Day10.mp4", "available_days": [...], "min_day": 1, "max_day": 100, "max_upload_mb": 2048}` without exposing directory listings or paths.
- **`GET /api/history`** — Requires `Authorization: Bearer <token>` (and HTTPS for non-loopback requests); reconciles `.journal_sync/history.json` against the archive and returns progress stats, per-day metadata for `Day1`–`Day100`, missing days, and chronological timeline entries.
- **`PATCH /api/history/<day>`** — Requires `Authorization: Bearer <token>`; explicitly updates `entry_type` (`challenge`, `test`, `excluded`) and/or `recording_date` for an archived day.
- **`GET /api/upload/status/<queue_id>`** — Requires `Authorization: Bearer <token>` (and HTTPS for non-loopback requests); returns `{"status": "committed", "data": {...}}` or `{"status": "not_found"}` so retries safely reconcile lost upload responses.
- **`POST /api/upload`** — Accepts `multipart/form-data` (`video` field plus optional `journal_day` `1..100`, `recording_date` `YYYY-MM-DD`, and `queue_id`), requires `Authorization: Bearer <token>`, requires HTTPS for non-loopback clients, validates ISO BMFF `ftyp` header, checks SHA-256 duplicates, rejects occupied days with `409`, supports idempotent replay by `queue_id`, atomically writes `Day<N>.mp4`, and records history metadata.

## Offline Queue & Android PWA Sync Notes

- **Offline Launch:** Once opened at least once over HTTPS (`https://<LAN_IP>:5000`), Service Worker `journal-sync-shell-v6` uses network-first (with a 3.5s timeout fallback) for navigation and cache-first for static assets so the installed PWA opens even when your Windows laptop is completely powered off.
- **Local Queue Storage:** Queued videos are stored in IndexedDB (`journal_sync_offline_db`) on the phone (`navigator.storage.estimate()` + `navigator.storage.persist()` checked before queuing) and deleted/freed only after the laptop confirms saving them.
- **Background Sync Limitation:** Browser PWAs on Android cannot guarantee multi-hundred-MB uploads while the app is completely force-closed. Automatic synchronization starts whenever you open Journal Sync, bring it back to the foreground, or keep it open while your laptop powers on (`GET /api/health` polled every 20s).

### Example Authenticated Health & Upload Checks (PowerShell)

Use a temporary test archive (`$env:TEMP\journal-sync-test-archive`) for manual API tests so `C:\100 days` is untouched:

```powershell
curl.exe --cacert certs\journal-sync-ca.crt https://127.0.0.1:5000/api/health
```

```powershell
curl.exe --cacert certs\journal-sync-ca.crt -X POST https://127.0.0.1:5000/api/upload `
  -H "Authorization: Bearer <your-token>" `
  -F "video=@C:\path\to\sample.mp4"
```

## Troubleshooting

- **"Your connection is not private" on Android Chrome:**
  - Confirm `journal-sync-ca.crt` (not `server.crt`) was installed as a **CA certificate** in Android Settings, then restart Chrome.
  - Check if your laptop's Wi-Fi IP changed via DHCP. If so, run `python -m backend.certs` again to issue a new `server.crt` for the new IP (the existing CA is reused automatically, so you do **not** need to reinstall it on Android).
- **Android cannot reach `https://<lan-ip>:5000` (connection timeout):**
  - Confirm both devices are on the same Wi-Fi subnet and not on a guest network with client isolation.
  - Confirm Windows network profile is set to **Private** and Windows Firewall allows inbound TCP on port `5000` for Private networks.
- **PWA "Install app" option does not appear:**
  - Confirm you accessed the page over `https://` with a trusted CA (no certificate errors) and `/manifest.json` + `/sw.js` load cleanly.

## Running Automated Tests

Automated tests use pytest's `tmp_path` fixture and never touch `C:\100 days`:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
