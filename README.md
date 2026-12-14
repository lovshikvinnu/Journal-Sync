# Journal Sync

**A local-first, offline-capable Android-to-Windows video journal sync system.**

![Python](https://img.shields.io/badge/Python-3.x-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Backend-Flask%203.x-000000?logo=flask&logoColor=white)
![PWA](https://img.shields.io/badge/Frontend-Offline--First%20PWA-0284C7)
![Platform](https://img.shields.io/badge/Platform-Android%20%2B%20Windows-0F766E)

Journal Sync lets you select a daily MP4 recording on your Android phone, upload it directly over local Wi-Fi to your Windows laptop, and safely save it as `Day<N>.mp4` in your challenge folder—or queue videos locally in IndexedDB when your laptop is switched off and synchronize automatically the next time both devices are online.

**No cloud storage. No third-party relay. No always-running laptop server.**

---

## Why Journal Sync?

Transferring daily videos for a 100-day challenge by hand creates repetitive friction every single day: waiting on peer-to-peer share tools, hunting down downloads, checking what day number you are on, renaming files consistently, and making sure nothing gets overwritten.

Journal Sync automates steps after recording while staying completely under your control:

- **Local-first storage:** Your phone temporarily holds queued videos in IndexedDB only until your Windows laptop confirms saving them.
- **Works when your laptop is off:** Open the installed PWA anywhere, select your video, and queue it locally with its recording date and optional day number.
- **Strict data safety:** Uploads are validated as MP4 files, deduplicated by SHA-256 hash, staged to temporary files, and committed atomically under an archive lock.

---

## Features

- **Installable Android PWA:** Standalone mobile-first web app with an offline cached shell via Service Worker (`sw.js`).
- **Direct local Wi-Fi uploads:** Stream `.mp4` recordings over HTTPS with real-time `XMLHttpRequest` progress and clean cancellation.
- **Offline video queue (IndexedDB):** Queue recordings (`Waiting for laptop`) when the backend is unreachable, with storage quota estimation and persistent storage checks.
- **Automatic foreground synchronization:** Connectivity checks (`GET /api/health` polling, browser `online`, and app visibility changes) trigger sequential uploads automatically when the laptop returns online.
- **Separated offline auth & day availability states:** Distinguishes `Authenticated`, `Verification pending`, `No saved token`, and explicit `401 Locked`, while labeling offline day picks as `Unverified` rather than pretending unconfirmed days are available.
- **Idempotent uploads & safe retries:** Each queued item carries a `queue_id` reconciled against `GET /api/upload/status/<queue_id>` before retrying so lost responses never create duplicates or overwrite files.
- **Manual day selection & conflict resolution:** Choose `Day 1`–`Day 100` manually or let the server assign the next day; `409 DAY_OCCUPIED` collisions are separated from duplicate-content rejections and resolved cleanly with **Change Day** → **Save Day** → explicit **Retry**.
- **100-Day Journey dashboard & timeline:** Visual progress overview, interactive 100-day grid (`Completed`, `Missing`, `Upcoming`, `Test`, `Excluded`), day details inspector, and chronological timeline.
- **Separate recording-date metadata:** Optional `YYYY-MM-DD` recording date stored alongside UTC upload timestamps in `.journal_sync/history.json`.
- **HTTPS with a local development CA:** Generates a local CA and Subject Alternative Name (SAN) leaf certificate for `127.0.0.1`, `localhost`, and your laptop's LAN IPv4 address.
- **Windows desktop control panel:** Dark-themed native Tkinter GUI (`journal_sync_panel.py`) via a single **Journal Sync** desktop shortcut showing live process state, PID, HTTPS port, LAN IP/URL, and strict-TLS health checks with **Start Server**, **Stop Server** (graceful active-upload draining), and **Open Journal Sync**.

---

## How It Works

```mermaid
flowchart TD
    Phone["Android Chrome (Installed PWA)"] --> OnlineCheck{"Is Windows Laptop reachable?"}

    OnlineCheck -- "Yes (Laptop ON)" --> DirectOrSync["Direct HTTPS Upload or Auto-Sync<br/>POST /api/upload + Bearer Auth"]
    OnlineCheck -- "No (Laptop OFF)" --> SW["Service Worker Serves Cached Shell"]
    SW --> IDB["IndexedDB Queue (Video Blob + Metadata)<br/>Status: Waiting for laptop"]
    IDB -. "Laptop turns ON while PWA open" .-> Reconcile["Idempotent Reconcile<br/>GET /api/upload/status/<queue_id>"]
    Reconcile -- "Not yet committed" --> DirectOrSync
    Reconcile -- "Already committed" --> Synced["Mark Synced & Free Local Blob"]

    DirectOrSync --> Flask["Flask Backend (run.py + HTTPS)"]
    Flask --> AuthGuard["Bearer Auth + Non-Local HTTPS Guard"]
    AuthGuard --> Validate["MP4 ftyp Signature & Size Validation + SHA-256"]
    Validate --> ArchiveMgr["Archive Manager (Lock + Collision Check)"]
    ArchiveMgr --> WindowsArchive["Atomic Commit: Day&lt;N&gt;.mp4 + History Manifest"]
```

---

## Screenshots

| Upload Screen (Mobile PWA) | Offline Queue & Conflict Resolution |
| --- | --- |
| _Placeholder: Add screenshot of mobile Upload view showing connection state, day selector, and upload progress._ | _Placeholder: Add screenshot of Offline Queue showing pending items, status pills, and Change Day / Retry controls._ |

| 100-Day Journey Dashboard | Windows Desktop Control Panel |
| --- | --- |
| _Placeholder: Add screenshot of Journey tab showing progress bar, 100-day grid, day details, and timeline._ | _Placeholder: Add screenshot of `journal_sync_panel.py` showing Running status, PID, LAN HTTPS URL, and controls._ |

---

## Technology Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** | HTML5, CSS3, Vanilla JavaScript, Service Worker, IndexedDB, PWA Web App Manifest |
| **Backend** | Python 3, Flask 3 (`create_app` factory), Werkzeug threaded server (`make_server` with graceful request-draining wrapper) |
| **Security & Networking** | `cryptography` (local CA & SAN X.509 certificate generation), constant-time `hmac` Bearer token verification, loopback-only `ProxyFix` |
| **Desktop & Operations** | Python Tkinter (`journal_sync_panel.py`), Windows PowerShell (`start_journal_sync.ps1`, `stop_journal_sync.ps1`, `status_journal_sync.ps1`, `install_shortcuts.ps1`) |
| **Storage** | Windows filesystem (`Day<N>.mp4` archive), JSON history manifest (`.journal_sync/history.json`), IndexedDB (`journal_sync_offline_db`) on Android |
| **Testing** | `pytest` with temporary `tmp_path` archives, isolated certificates, and automated Tkinter/PowerShell integration tests |

---

## Getting Started

### Prerequisites

- Windows 10/11 laptop and Android phone on the **same Wi-Fi network** (client/AP isolation disabled)
- Python 3 installed on Windows (with `tkinter` included in standard Windows Python)
- Windows PowerShell

### 1. Clone and Set Up Python Environment

```powershell
git clone https://github.com/lovshikvinnu/Journal-Sync.git
cd Journal-Sync
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure Environment Variables

Copy `.env.example` to `.env` and generate a strong upload token:

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Paste the generated value into `JOURNAL_SYNC_UPLOAD_TOKEN` inside `.env` and set your archive folder (`JOURNAL_SYNC_ARCHIVE_DIR`, defaulting to `C:\100 days`).

| Variable | Default | Purpose |
| --- | --- | --- |
| `JOURNAL_SYNC_UPLOAD_TOKEN` | *(required, no default)* | Bearer token required for all archive/upload/history endpoints |
| `JOURNAL_SYNC_ARCHIVE_DIR` | `C:\100 days` | Destination folder for `Day<N>.mp4` files and `.journal_sync/history.json` |
| `JOURNAL_SYNC_HOST` | `127.0.0.1` (`0.0.0.0` in scripts) | Bind interface (`0.0.0.0` exposes LAN Wi-Fi over HTTPS) |
| `JOURNAL_SYNC_PORT` | `5000` | HTTPS server TCP port |
| `JOURNAL_SYNC_MAX_UPLOAD_MB` | `2048` | Maximum MP4 size in MiB (2048 MiB / 2 GiB) |
| `JOURNAL_SYNC_SSL_CERT` | `certs\server.crt` (via scripts) | Path to PEM server certificate |
| `JOURNAL_SYNC_SSL_KEY` | `certs\server.key` (via scripts) | Path to PEM private key |
| `JOURNAL_SYNC_TRUST_PROXY` | `false` | Trust `X-Forwarded-*` headers only from loopback proxies |
| `JOURNAL_SYNC_DEBUG` | `false` | Enable Flask debug mode (`true`/`false`) |

> `run.py` refuses to bind plain HTTP to any non-loopback address unless TLS certificates or a trusted loopback proxy are configured.

### 3. Generate Local HTTPS Certificates

```powershell
python -m backend.certs
```

This creates files inside the gitignored `certs\` directory:
- `certs\journal-sync-ca.crt` — Local CA public certificate (copy **only this file** to Android)
- `certs\journal-sync-ca.key` — CA private key (keep on laptop only)
- `certs\server.crt` — Server leaf certificate with SAN entries for `127.0.0.1`, `localhost`, and your active LAN IPv4
- `certs\server.key` — Server private key (keep on laptop only)

*(If your router assigns a new LAN IP later, re-run `python -m backend.certs` to refresh `server.crt`; the existing CA is reused automatically.)*

### 4. Install the CA Certificate on Android

1. Transfer **only** `certs\journal-sync-ca.crt` to your Android phone. **Never copy `.key` files.**
2. Open **Settings → Security & privacy → More security settings → Encryption & credentials → Install a certificate → CA certificate** *(menu names vary slightly by device)*.
3. Confirm the prompt and select `journal-sync-ca.crt`.
4. Force-close and reopen **Android Chrome** so it reloads the user CA trust store.

> Note: User-installed CA certificates are trusted by Android Chrome and system WebView, while third-party browsers such as Firefox may ignore user CAs unless enterprise root trust is enabled.

### 5. Approve Windows Firewall (First LAN Launch)

When binding to `0.0.0.0` for the first time, Windows Defender Firewall may prompt you to allow `python.exe`. Approve **Private networks** (your home Wi-Fi) and leave **Public networks** unchecked.

### 6. Install Desktop Shortcut & Launch

Create the single **Journal Sync** desktop shortcut (this also removes any older individual Start/Stop/Status shortcuts if present without touching unrelated shortcuts):

```powershell
.\install_shortcuts.ps1
```

Double-click **Journal Sync** on your Desktop (or run `.\.venv\Scripts\pythonw.exe .\journal_sync_panel.py`):

1. Click **Start Server** in the desktop control panel.
2. Wait for the status badge to turn **Running** (`Start Server` disables to prevent duplicates, and the LAN HTTPS URL `https://<your-lan-ip>:5000` is shown).
3. On Android Chrome, open `https://<your-lan-ip>:5000`, enter your upload token once in **Upload Access**, and tap **Verify**.
4. Use Chrome's menu → **Add to Home screen** / **Install app** to install Journal Sync as a standalone PWA.
5. Closing the desktop control panel stops GUI status polling while leaving the backend running in the background; reopen **Journal Sync** anytime to check status or click **Stop Server** for graceful upload-draining shutdown.

*(CLI equivalents `.\start_journal_sync.ps1`, `.\stop_journal_sync.ps1`, and `.\status_journal_sync.ps1 [-Json]` remain available for terminal use.)*

---

## Backend API Overview

| Method & Path | Auth | Purpose |
| --- | --- | --- |
| `GET /api/health` | Public | Returns application name, status, version, and `max_upload_mb` |
| `GET /api/archive/next` | Bearer + HTTPS | Returns suggested `next_day`, available days (`1`–`100`), and limits |
| `POST /api/upload` | Bearer + HTTPS | Validates MP4 (`ftyp`), checks SHA-256 & collisions, supports `queue_id`, commits `Day<N>.mp4` |
| `GET /api/upload/status/<queue_id>` | Bearer + HTTPS | Checks whether a `queue_id` was already committed for idempotent sync recovery |
| `GET /api/history` | Bearer + HTTPS | Reconciles `.journal_sync/history.json` with disk and returns stats, grid, and timeline |
| `PATCH /api/history/<day>` | Bearer + HTTPS | Updates `entry_type` (`challenge`, `test`, `excluded`) and/or `recording_date` |

---

## Security and Privacy

- **Local Wi-Fi boundary:** Designed strictly for local network access; no cloud relay, external telemetry, or router port forwarding is used.
- **HTTPS enforcement:** Non-loopback API requests sent over plain HTTP are rejected with HTTP `403`. Both desktop status checks (`status_journal_sync.ps1`) and Android Chrome verify TLS certificates strictly against the local CA.
- **Bearer authentication:** `POST /api/upload`, `GET /api/archive/next`, `GET /api/history`, `PATCH /api/history/<day>`, and `GET /api/upload/status/<queue_id>` validate `Authorization: Bearer <token>` using constant-time comparison (`hmac.compare_digest`) and fail closed when `JOURNAL_SYNC_UPLOAD_TOKEN` is unset.
- **Token storage & backups:** On Android, the upload token is stored in browser `localStorage` so it persists across PWA launches and offline periods. On Windows, `.env`, `AUTH_KEY.txt`, `certs/` (all private keys and certificates), `logs/`, and `runtime/` are excluded via [.gitignore](.gitignore) and unreachable through Flask static routes.
- **Manual backup boundary:** `AUTH_KEY.txt` (if created locally as a manual backup) is **never** automatically read, parsed, or loaded by Journal Sync scripts, backend code, or the desktop control panel.
- **No tokens in output:** Tokens are never placed in URLs, PowerShell command-line arguments, application logs, or control panel status labels.

---

## Project Structure

```text
Journal-sync/
├── backend/
│   ├── __init__.py
│   ├── app.py                     # Flask factory, loopback-only ProxyFix, logging, route wiring
│   ├── certs.py                   # Local Development CA and SAN certificate generator CLI
│   ├── config.py                  # Environment-driven configuration
│   ├── network.py                 # LAN IPv4 detection, loopback checks, SSL context builder
│   ├── routes/
│   │   ├── __init__.py
│   │   ├── _auth.py               # Constant-time Bearer auth and non-local HTTPS enforcement
│   │   ├── health.py              # GET /api/health
│   │   ├── history.py             # GET /api/history and PATCH /api/history/<day>
│   │   └── upload.py              # POST /api/upload, GET /api/archive/next, queue status lookup
│   └── services/
│       ├── __init__.py
│       ├── archive_manager.py     # Archive locking, Day<N>.mp4 numbering, collision protection
│       ├── history_manager.py     # .journal_sync/history.json reconciliation and persistence
│       └── upload_service.py      # MP4 ftyp validation, SHA-256 deduplication, atomic os.replace
├── frontend/
│   ├── index.html                 # Mobile-first Upload, Queue, and 100-Day Journey views
│   ├── manifest.json              # Standalone PWA manifest
│   ├── sw.js                      # Service worker offline shell caching (excludes /api/* and auth)
│   ├── css/style.css
│   ├── js/
│   │   ├── app.js                 # Upload XHR progress, offline auth states, sync engine, Journey UI
│   │   └── db.js                  # IndexedDB queue_videos & queue_metadata transactions
│   └── assets/                    # App icons (.svg, .png, .ico)
├── scripts/
│   └── _journal_sync_common.ps1   # Shared PID ownership verification, env loading, TLS health helpers
├── tests/                         # Automated pytest unit, security, offline queue, and GUI tests
├── .env.example                   # Placeholder environment configuration template
├── .gitignore
├── install_shortcuts.ps1          # Installs the single Journal Sync desktop shortcut
├── journal_sync_panel.py          # Tkinter desktop control panel
├── requirements.txt
├── run.py                         # Werkzeug server runner with graceful active-request draining
├── start_journal_sync.ps1         # Background server startup + /api/health verification
├── status_journal_sync.ps1        # Live server status (text and -Json modes)
└── stop_journal_sync.ps1          # Graceful stop-file shutdown
```

---

## Running Tests

Run the full test suite from PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

All automated tests run against isolated `tmp_path` directories, ephemeral ports, and temporary test certificates—the real video archive (`C:\100 days`) and user desktop shortcuts are never modified during testing.

---

## Limitations

- **Foreground / open-app synchronization only:** Standard Android browser PWAs cannot guarantee reliable background uploads of large video files while the app is completely closed or force-stopped. Queued videos synchronize automatically whenever Journal Sync is open or brought back to the foreground while your laptop is reachable.
- **Single-process archive locking:** `ArchiveManager` uses an in-process thread lock designed for one running Flask server instance.
- **Same Wi-Fi subnet required:** Direct LAN communication assumes both devices share the same local Wi-Fi network without client isolation, and dynamic router IP changes require regenerating `server.crt` with `python -m backend.certs`.

---

## Future Improvements *(Planned — Not Yet Implemented)*

- **Resumable chunked uploads:** Resume large multi-gigabyte uploads mid-transfer after brief Wi-Fi drops.
- **Automatic MP4 creation-time extraction:** Pre-fill recording dates from container metadata when available.
- **LAN IP change detection in desktop panel:** Detect Wi-Fi IPv4 changes compared to `server.crt` SAN entries and prompt to regenerate certificates in one click.
- **Optional multi-archive profiles:** Switch between multiple challenge folders from the desktop control panel.

---

## License

This repository does not currently include an open-source license. Unless a license file is added, standard copyright applies and permissions are not granted for redistribution or reuse.
