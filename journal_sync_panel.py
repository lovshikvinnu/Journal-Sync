"""Journal Sync Phase 5.1 — Unified Windows Desktop Control Panel (Tkinter)."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import webbrowser
import weakref
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

PROJECT_ROOT = Path(__file__).resolve().parent
POLL_INTERVAL_MS = 4000
START_SCRIPT = PROJECT_ROOT / "start_journal_sync.ps1"
STOP_SCRIPT = PROJECT_ROOT / "stop_journal_sync.ps1"
STATUS_SCRIPT = PROJECT_ROOT / "status_journal_sync.ps1"
ICON_ICO_PATH = PROJECT_ROOT / "frontend" / "assets" / "journal-sync.ico"
ICON_PNG_PATH = PROJECT_ROOT / "frontend" / "assets" / "icon-192.png"

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Palette aligned with the Journal Sync dark PWA theme
BG_ROOT = "#0f172a"
BG_CARD = "#1e293b"
BG_SURFACE = "#0b1220"
BORDER_SUBTLE = "#334155"
TEXT_PRIMARY = "#f8fafc"
TEXT_MUTED = "#94a3b8"
ACCENT_BLUE = "#38bdf8"

BTN_PRIMARY_BG = "#0284c7"
BTN_PRIMARY_ACTIVE = "#0369a1"
BTN_DANGER_BG = "#991b1b"
BTN_DANGER_ACTIVE = "#b91c1c"
BTN_OPEN_BG = "#0f766e"
BTN_OPEN_ACTIVE = "#115e59"
BTN_DISABLED_BG = "#1e293b"
BTN_DISABLED_FG = "#64748b"

BADGE_STYLES: dict[str, tuple[str, str]] = {
    "Running": ("#14532d", "#bbf7d0"),
    "Stopped": ("#334155", "#e2e8f0"),
    "Starting": ("#78350f", "#fde68a"),
    "Stopping": ("#78350f", "#fde68a"),
    "Error": ("#7f1d1d", "#fecaca"),
}


def scrub_sensitive_text(message: str | None) -> str:
    """Remove any active upload token value from user-visible strings."""
    if not message:
        return ""
    cleaned = message
    token = os.environ.get("JOURNAL_SYNC_UPLOAD_TOKEN", "")
    if token:
        cleaned = cleaned.replace(token, "[REDACTED]")
    return cleaned.strip()


@dataclass(frozen=True)
class ServerStatusSnapshot:
    """Structured snapshot returned by status_journal_sync.ps1 -Json."""

    process_state: str
    pid: int | None
    host: str
    scheme: str
    port: int | None
    lan_ip: str | None
    lan_url: str | None
    local_url: str | None
    health_ok: bool
    health_status: str
    health_error: str | None
    health_body: dict[str, Any] | None
    checked_at: str

    @classmethod
    def from_json_dict(cls, payload: dict[str, Any]) -> "ServerStatusSnapshot":
        raw_port = payload.get("port")
        port_val = int(raw_port) if isinstance(raw_port, (int, float)) else None
        raw_pid = payload.get("pid")
        pid_val = int(raw_pid) if isinstance(raw_pid, (int, float)) else None
        raw_body = payload.get("health_body")
        body_val = raw_body if isinstance(raw_body, dict) else None
        return cls(
            process_state=str(payload.get("process_state") or "stopped"),
            pid=pid_val,
            host=str(payload.get("host") or "0.0.0.0"),
            scheme=str(payload.get("scheme") or "https"),
            port=port_val,
            lan_ip=str(payload["lan_ip"]) if payload.get("lan_ip") else None,
            lan_url=str(payload["lan_url"]) if payload.get("lan_url") else None,
            local_url=str(payload["local_url"]) if payload.get("local_url") else None,
            health_ok=bool(payload.get("health_ok")),
            health_status=str(payload.get("health_status") or "not_running"),
            health_error=(
                scrub_sensitive_text(str(payload["health_error"]))
                if payload.get("health_error")
                else None
            ),
            health_body=body_val,
            checked_at=str(payload.get("checked_at") or ""),
        )


@dataclass(frozen=True)
class PanelViewModel:
    """Pure UI presentation model derived from process + health state."""

    status_label: str  # Running | Stopped | Starting | Stopping | Error
    status_detail: str
    process_display: str
    pid_display: str
    port_display: str
    lan_ip_display: str
    url_display: str
    open_url: str | None
    health_display: str
    checked_display: str
    can_start: bool
    can_stop: bool
    can_open: bool


def format_checked_timestamp(raw_checked_at: str | None = None) -> str:
    """Format status check time cleanly in local wall-clock time."""
    if raw_checked_at:
        try:
            iso = raw_checked_at.replace("Z", "+00:00")
            parsed = datetime.fromisoformat(iso).astimezone()
            return parsed.strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            pass
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def compute_panel_view_model(
    snapshot: ServerStatusSnapshot | None,
    active_operation: str | None = None,
    operation_error: str | None = None,
    checked_at_override: str | None = None,
) -> PanelViewModel:
    """Derive control-panel status, field text, and safe button enablement."""
    safe_error = scrub_sensitive_text(operation_error)

    if snapshot is None:
        port_display = "—"
        lan_ip_display = "Checking..."
        url_display = "Checking..."
        open_url: str | None = None
        process_display = "Checking..."
        pid_display = "—"
        health_display = "Checking..."
        checked_display = checked_at_override or "Never"
    else:
        port_display = (
            f"{snapshot.port} ({snapshot.scheme.upper()})"
            if snapshot.port is not None
            else "—"
        )
        lan_ip_display = snapshot.lan_ip or "Not detected"
        preferred_url = snapshot.lan_url or snapshot.local_url
        url_display = preferred_url or "Unavailable"
        open_url = preferred_url
        checked_display = checked_at_override or format_checked_timestamp(
            snapshot.checked_at
        )

        if snapshot.process_state == "running":
            process_display = "Running"
            pid_display = str(snapshot.pid) if snapshot.pid is not None else "Active"
        elif snapshot.process_state == "foreign_pid":
            process_display = "Ownership mismatch"
            pid_display = (
                f"{snapshot.pid} (foreign process)" if snapshot.pid else "Unknown"
            )
        elif snapshot.process_state == "stale_pid":
            process_display = "Stopped (stale PID cleaned on next start)"
            pid_display = "—"
        else:
            process_display = "Stopped"
            pid_display = "—"

        if snapshot.process_state == "running":
            if snapshot.health_ok and snapshot.health_body:
                app_name = snapshot.health_body.get("application", "Journal Sync")
                version = snapshot.health_body.get("version", "")
                st = snapshot.health_body.get("status", "ok")
                ver_part = f" v{version}" if version else ""
                health_display = f"OK · {app_name}{ver_part} (status={st})"
            elif snapshot.health_ok:
                health_display = "OK (HTTP 200)"
            else:
                reason = snapshot.health_error or "TLS/connection check failed"
                health_display = f"Unreachable ({reason})"
        elif snapshot.process_state == "foreign_pid":
            health_display = "Skipped (PID does not belong to Journal Sync)"
        else:
            health_display = "Server stopped (not queried)"

    if active_operation == "starting":
        return PanelViewModel(
            status_label="Starting",
            status_detail="Launching Journal Sync in background and verifying HTTPS /api/health...",
            process_display=process_display,
            pid_display=pid_display,
            port_display=port_display,
            lan_ip_display=lan_ip_display,
            url_display=url_display,
            open_url=open_url,
            health_display="Waiting for startup health check...",
            checked_display=checked_display,
            can_start=False,
            can_stop=False,
            can_open=False,
        )

    if active_operation == "stopping":
        return PanelViewModel(
            status_label="Stopping",
            status_detail="Requesting graceful shutdown and waiting for active uploads to drain...",
            process_display=process_display,
            pid_display=pid_display,
            port_display=port_display,
            lan_ip_display=lan_ip_display,
            url_display=url_display,
            open_url=open_url,
            health_display="Shutting down...",
            checked_display=checked_display,
            can_start=False,
            can_stop=False,
            can_open=False,
        )

    if snapshot is None:
        if safe_error:
            return PanelViewModel(
                status_label="Error",
                status_detail=safe_error,
                process_display=process_display,
                pid_display=pid_display,
                port_display=port_display,
                lan_ip_display=lan_ip_display,
                url_display=url_display,
                open_url=None,
                health_display="Status check failed",
                checked_display=checked_display,
                can_start=True,
                can_stop=False,
                can_open=False,
            )
        return PanelViewModel(
            status_label="Stopped",
            status_detail="Checking local Journal Sync server status...",
            process_display=process_display,
            pid_display=pid_display,
            port_display=port_display,
            lan_ip_display=lan_ip_display,
            url_display=url_display,
            open_url=None,
            health_display=health_display,
            checked_display=checked_display,
            can_start=False,
            can_stop=False,
            can_open=False,
        )

    if snapshot.process_state == "foreign_pid":
        return PanelViewModel(
            status_label="Error",
            status_detail=safe_error
            or "PID file points to a non-Journal-Sync process. Refusing to stop unrelated Python processes.",
            process_display=process_display,
            pid_display=pid_display,
            port_display=port_display,
            lan_ip_display=lan_ip_display,
            url_display=url_display,
            open_url=None,
            health_display=health_display,
            checked_display=checked_display,
            can_start=False,
            can_stop=False,
            can_open=False,
        )

    if snapshot.process_state == "running":
        if snapshot.health_ok:
            return PanelViewModel(
                status_label="Running",
                status_detail="Backend process is running and HTTPS /api/health passed strict TLS validation.",
                process_display=process_display,
                pid_display=pid_display,
                port_display=port_display,
                lan_ip_display=lan_ip_display,
                url_display=url_display,
                open_url=open_url,
                health_display=health_display,
                checked_display=checked_display,
                can_start=False,
                can_stop=True,
                can_open=bool(open_url),
            )
        detail = safe_error or (
            f"Server process is running (PID {pid_display}), "
            "but HTTPS /api/health verification failed."
        )
        return PanelViewModel(
            status_label="Error",
            status_detail=detail,
            process_display=process_display,
            pid_display=pid_display,
            port_display=port_display,
            lan_ip_display=lan_ip_display,
            url_display=url_display,
            open_url=open_url,
            health_display=health_display,
            checked_display=checked_display,
            can_start=False,
            can_stop=True,
            can_open=False,
        )

    if safe_error:
        return PanelViewModel(
            status_label="Error",
            status_detail=safe_error,
            process_display=process_display,
            pid_display=pid_display,
            port_display=port_display,
            lan_ip_display=lan_ip_display,
            url_display=url_display,
            open_url=None,
            health_display=health_display,
            checked_display=checked_display,
            can_start=True,
            can_stop=False,
            can_open=False,
        )

    return PanelViewModel(
        status_label="Stopped",
        status_detail="Server is stopped. Click Start Server when ready to sync.",
        process_display=process_display,
        pid_display=pid_display,
        port_display=port_display,
        lan_ip_display=lan_ip_display,
        url_display=url_display,
        open_url=None,
        health_display=health_display,
        checked_display=checked_display,
        can_start=True,
        can_stop=False,
        can_open=False,
    )


class PowerShellBackendController:
    """Thin bridge invoking the existing Phase 5 PowerShell management scripts."""

    def __init__(self, project_root: Path = PROJECT_ROOT) -> None:
        self.project_root = project_root.resolve()
        self.start_script = self.project_root / "start_journal_sync.ps1"
        self.stop_script = self.project_root / "stop_journal_sync.ps1"
        self.status_script = self.project_root / "status_journal_sync.ps1"
        self.powershell_exe = (
            Path(os.environ.get("WINDIR", r"C:\Windows"))
            / "System32"
            / "WindowsPowerShell"
            / "v1.0"
            / "powershell.exe"
        )

    def _build_command(self, script_path: Path, extra_args: list[str] | None = None) -> list[str]:
        exe = str(self.powershell_exe) if self.powershell_exe.exists() else "powershell.exe"
        cmd = [
            exe,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
        ]
        if extra_args:
            cmd.extend(extra_args)
        return cmd

    def _run_script(
        self,
        script_path: Path,
        extra_args: list[str] | None = None,
        timeout_seconds: float = 30.0,
    ) -> tuple[int, str, str]:
        if not script_path.is_file():
            raise FileNotFoundError(f"Management script not found: {script_path.name}")

        # Use file-backed stdout/stderr rather than anonymous OS pipes so a detached
        # background process spawned by start_journal_sync.ps1 cannot hold pipes open.
        tmp_dir = Path(tempfile.mkdtemp(prefix="jsync_ps_"))
        out_path = tmp_dir / "stdout.txt"
        err_path = tmp_dir / "stderr.txt"
        try:
            with (
                out_path.open("w+", encoding="utf-8", errors="replace") as out_f,
                err_path.open("w+", encoding="utf-8", errors="replace") as err_f,
            ):
                proc = subprocess.run(
                    self._build_command(script_path, extra_args),
                    cwd=str(self.project_root),
                    stdin=subprocess.DEVNULL,
                    stdout=out_f,
                    stderr=err_f,
                    timeout=timeout_seconds,
                    creationflags=_CREATE_NO_WINDOW,
                    check=False,
                )
            stdout_text = out_path.read_text(encoding="utf-8", errors="replace")
            stderr_text = err_path.read_text(encoding="utf-8", errors="replace")
            return (
                proc.returncode,
                scrub_sensitive_text(stdout_text),
                scrub_sensitive_text(stderr_text),
            )
        finally:
            for p in (out_path, err_path):
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
            try:
                tmp_dir.rmdir()
            except OSError:
                pass

    def query_status(self) -> ServerStatusSnapshot:
        """Query live process and strict TLS health status via status_journal_sync.ps1 -Json."""
        code, stdout, stderr = self._run_script(
            self.status_script,
            extra_args=["-Json"],
            timeout_seconds=15.0,
        )
        if code != 0:
            raise RuntimeError(stderr or stdout or f"Status script failed (exit {code}).")

        lines = [line.strip() for line in stdout.splitlines() if line.strip()]
        if not lines:
            raise RuntimeError("Status script returned no output.")

        payload = json.loads(lines[-1])
        return ServerStatusSnapshot.from_json_dict(payload)

    def start_server(self) -> tuple[bool, str]:
        """Invoke start_journal_sync.ps1 cleanly and report outcome."""
        code, stdout, stderr = self._run_script(
            self.start_script,
            timeout_seconds=30.0,
        )
        combined = "\n".join(part for part in (stdout, stderr) if part).strip()
        return code == 0, combined

    def stop_server(self) -> tuple[bool, str]:
        """Invoke stop_journal_sync.ps1 cleanly and report outcome."""
        code, stdout, stderr = self._run_script(
            self.stop_script,
            timeout_seconds=35.0,
        )
        combined = "\n".join(part for part in (stdout, stderr) if part).strip()
        return code == 0, combined


class JournalSyncControlPanel:
    """Native Tkinter desktop control panel for Journal Sync."""

    def __init__(
        self,
        root: tk.Tk,
        controller: PowerShellBackendController | None = None,
        poll_interval_ms: int = POLL_INTERVAL_MS,
        open_browser_fn: Callable[[str], bool] | None = None,
    ) -> None:
        self.root = root
        self.controller = controller or PowerShellBackendController()
        self.poll_interval_ms = poll_interval_ms
        self._open_browser = open_browser_fn or webbrowser.open

        self._closing = threading.Event()
        self._ui_queue: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self._drain_after_id: str | None = None
        self._poll_after_id: str | None = None
        self._poll_in_flight = False
        self._operation_lock = threading.Lock()
        self._active_operation: str | None = None
        self._operation_error: str | None = None
        self._latest_snapshot: ServerStatusSnapshot | None = None
        self._latest_vm: PanelViewModel = compute_panel_view_model(None)
        self._header_logo_image: tk.PhotoImage | None = None

        self._configure_window()
        self._build_ui()
        self._apply_view_model(self._latest_vm)
        self._drain_ui_queue()
        self.trigger_status_refresh()

    def _configure_window(self) -> None:
        self.root.title("Journal Sync — Control Panel")
        self.root.configure(bg=BG_ROOT)
        self.root.resizable(False, False)
        self.root.minsize(520, 440)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        if ICON_ICO_PATH.is_file():
            try:
                self.root.iconbitmap(str(ICON_ICO_PATH))
            except tk.TclError:
                pass

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=BG_ROOT, padx=20, pady=18)
        outer.pack(fill="both", expand=True)

        # Header row: icon + title + status badge
        header = tk.Frame(outer, bg=BG_ROOT)
        header.pack(fill="x", pady=(0, 14))

        title_group = tk.Frame(header, bg=BG_ROOT)
        title_group.pack(side="left", fill="x", expand=True)

        if ICON_PNG_PATH.is_file():
            try:
                raw_logo = tk.PhotoImage(file=str(ICON_PNG_PATH))
                self._header_logo_image = raw_logo.subsample(4, 4)
                logo_lbl = tk.Label(
                    title_group,
                    image=self._header_logo_image,
                    bg=BG_ROOT,
                )
                logo_lbl.pack(side="left", padx=(0, 12))
            except tk.TclError:
                self._header_logo_image = None

        title_text_frame = tk.Frame(title_group, bg=BG_ROOT)
        title_text_frame.pack(side="left")

        tk.Label(
            title_text_frame,
            text="JOURNAL SYNC",
            bg=BG_ROOT,
            fg=TEXT_PRIMARY,
            font=("Segoe UI", 16, "bold"),
            anchor="w",
        ).pack(anchor="w")

        tk.Label(
            title_text_frame,
            text="Local Wi-Fi HTTPS Server Control",
            bg=BG_ROOT,
            fg=TEXT_MUTED,
            font=("Segoe UI", 9),
            anchor="w",
        ).pack(anchor="w")

        self.status_badge = tk.Label(
            header,
            text="Stopped",
            font=("Segoe UI", 10, "bold"),
            padx=12,
            pady=5,
        )
        self.status_badge.pack(side="right", anchor="ne", pady=4)

        # Status details card
        card = tk.Frame(
            outer,
            bg=BG_CARD,
            highlightbackground=BORDER_SUBTLE,
            highlightthickness=1,
            padx=16,
            pady=14,
        )
        card.pack(fill="x", pady=(0, 14))

        self.status_detail_label = tk.Label(
            card,
            text="",
            bg=BG_CARD,
            fg=TEXT_MUTED,
            font=("Segoe UI", 9),
            justify="left",
            wraplength=460,
            anchor="w",
        )
        self.status_detail_label.pack(fill="x", pady=(0, 12))

        grid = tk.Frame(card, bg=BG_CARD)
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)

        self._value_labels: dict[str, tk.Label] = {}
        rows = [
            ("process", "Process State"),
            ("pid", "Process ID"),
            ("port", "HTTPS Port"),
            ("lan_ip", "LAN IP"),
            ("url", "HTTPS URL"),
            ("health", "Health Endpoint"),
            ("checked", "Last Status Check"),
        ]
        for row_idx, (key, label_text) in enumerate(rows):
            tk.Label(
                grid,
                text=label_text,
                bg=BG_CARD,
                fg=TEXT_MUTED,
                font=("Segoe UI", 9, "bold"),
                anchor="w",
                width=17,
            ).grid(row=row_idx, column=0, sticky="nw", pady=4, padx=(0, 10))

            val_fg = ACCENT_BLUE if key == "url" else TEXT_PRIMARY
            val_label = tk.Label(
                grid,
                text="—",
                bg=BG_CARD,
                fg=val_fg,
                font=("Consolas" if key in {"pid", "port", "lan_ip", "url"} else "Segoe UI", 9),
                anchor="w",
                justify="left",
                wraplength=310,
            )
            val_label.grid(row=row_idx, column=1, sticky="ew", pady=4)
            self._value_labels[key] = val_label

        # Action controls
        btn_row = tk.Frame(outer, bg=BG_ROOT)
        btn_row.pack(fill="x", pady=(0, 10))
        btn_row.columnconfigure(0, weight=1)
        btn_row.columnconfigure(1, weight=1)
        btn_row.columnconfigure(2, weight=1)

        self.start_btn = tk.Button(
            btn_row,
            text="Start Server",
            command=self.handle_start_click,
            font=("Segoe UI", 10, "bold"),
            bd=0,
            relief="flat",
            padx=12,
            pady=9,
            cursor="hand2",
        )
        self.start_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self.stop_btn = tk.Button(
            btn_row,
            text="Stop Server",
            command=self.handle_stop_click,
            font=("Segoe UI", 10, "bold"),
            bd=0,
            relief="flat",
            padx=12,
            pady=9,
            cursor="hand2",
        )
        self.stop_btn.grid(row=0, column=1, sticky="ew", padx=3)

        self.open_btn = tk.Button(
            btn_row,
            text="Open Journal Sync",
            command=self.handle_open_click,
            font=("Segoe UI", 10, "bold"),
            bd=0,
            relief="flat",
            padx=12,
            pady=9,
            cursor="hand2",
        )
        self.open_btn.grid(row=0, column=2, sticky="ew", padx=(6, 0))

        # Footer note
        tk.Label(
            outer,
            text="Auto-refreshing every 4s · Closing this window keeps the backend running.",
            bg=BG_ROOT,
            fg=TEXT_MUTED,
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(fill="x")

    def _style_button(
        self,
        btn: tk.Button,
        enabled: bool,
        active_bg: str,
        pressed_bg: str,
    ) -> None:
        if enabled:
            btn.configure(
                state="normal",
                bg=active_bg,
                fg=TEXT_PRIMARY,
                activebackground=pressed_bg,
                activeforeground=TEXT_PRIMARY,
                cursor="hand2",
            )
        else:
            btn.configure(
                state="disabled",
                bg=BTN_DISABLED_BG,
                fg=BTN_DISABLED_FG,
                activebackground=BTN_DISABLED_BG,
                activeforeground=BTN_DISABLED_FG,
                disabledforeground=BTN_DISABLED_FG,
                cursor="arrow",
            )

    def _apply_view_model(self, vm: PanelViewModel) -> None:
        self._latest_vm = vm
        badge_bg, badge_fg = BADGE_STYLES.get(vm.status_label, BADGE_STYLES["Stopped"])
        self.status_badge.configure(text=vm.status_label, bg=badge_bg, fg=badge_fg)
        self.status_detail_label.configure(
            text=vm.status_detail,
            fg="#fecaca" if vm.status_label == "Error" else TEXT_MUTED,
        )

        self._value_labels["process"].configure(text=vm.process_display)
        self._value_labels["pid"].configure(text=vm.pid_display)
        self._value_labels["port"].configure(text=vm.port_display)
        self._value_labels["lan_ip"].configure(text=vm.lan_ip_display)
        self._value_labels["url"].configure(text=vm.url_display)
        self._value_labels["health"].configure(
            text=vm.health_display,
            fg="#86efac"
            if vm.status_label == "Running"
            else ("#fca5a5" if vm.status_label == "Error" else TEXT_PRIMARY),
        )
        self._value_labels["checked"].configure(text=vm.checked_display)

        self._style_button(self.start_btn, vm.can_start, BTN_PRIMARY_BG, BTN_PRIMARY_ACTIVE)
        self._style_button(self.stop_btn, vm.can_stop, BTN_DANGER_BG, BTN_DANGER_ACTIVE)
        self._style_button(self.open_btn, vm.can_open, BTN_OPEN_BG, BTN_OPEN_ACTIVE)

    def _refresh_ui(self) -> None:
        if self._closing.is_set():
            return
        vm = compute_panel_view_model(
            self._latest_snapshot,
            active_operation=self._active_operation,
            operation_error=self._operation_error,
        )
        self._apply_view_model(vm)

    def _drain_ui_queue(self) -> None:
        if self._closing.is_set():
            return
        while True:
            try:
                callback = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except tk.TclError:
                pass
        if not self._closing.is_set():
            try:
                self._drain_after_id = self.root.after(50, self._drain_ui_queue)
            except (tk.TclError, RuntimeError):
                self._drain_after_id = None

    def _schedule_next_poll(self) -> None:
        if self._closing.is_set():
            return
        if self._poll_after_id is not None:
            try:
                self.root.after_cancel(self._poll_after_id)
            except (tk.TclError, RuntimeError):
                pass
            self._poll_after_id = None
        try:
            self._poll_after_id = self.root.after(
                self.poll_interval_ms, self.trigger_status_refresh
            )
        except (tk.TclError, RuntimeError):
            pass

    def trigger_status_refresh(self) -> None:
        """Start an asynchronous status refresh without freezing the Tkinter loop."""
        if self._closing.is_set():
            return
        if self._poll_in_flight:
            self._schedule_next_poll()
            return
        self._poll_in_flight = True

        self_ref = weakref.ref(self)
        controller = self.controller
        closing = self._closing
        ui_q = self._ui_queue

        def _worker() -> None:
            snapshot: ServerStatusSnapshot | None = None
            err: str | None = None
            try:
                snapshot = controller.query_status()
            except Exception as exc:
                err = scrub_sensitive_text(str(exc))

            def _apply_on_ui() -> None:
                panel = self_ref()
                if panel is None:
                    return
                panel._poll_in_flight = False
                if panel._closing.is_set():
                    return
                if snapshot is not None:
                    panel._latest_snapshot = snapshot
                    if snapshot.process_state == "running" and snapshot.health_ok:
                        panel._operation_error = None
                elif err:
                    panel._operation_error = err
                panel._refresh_ui()
                panel._schedule_next_poll()

            if not closing.is_set():
                ui_q.put(_apply_on_ui)

        threading.Thread(target=_worker, daemon=True).start()

    def handle_start_click(self) -> None:
        """Start the backend via start_journal_sync.ps1 on a worker thread."""
        if self._closing.is_set() or not self._operation_lock.acquire(blocking=False):
            return
        if not self._latest_vm.can_start:
            self._operation_lock.release()
            return

        self._active_operation = "starting"
        self._operation_error = None
        self._refresh_ui()

        self_ref = weakref.ref(self)
        controller = self.controller
        closing = self._closing
        ui_q = self._ui_queue
        op_lock = self._operation_lock

        def _worker() -> None:
            ok = False
            output = ""
            try:
                ok, output = controller.start_server()
            except Exception as exc:
                ok = False
                output = scrub_sensitive_text(str(exc))

            snapshot: ServerStatusSnapshot | None = None
            if not closing.is_set():
                try:
                    snapshot = controller.query_status()
                except Exception:
                    snapshot = None

            def _finish() -> None:
                panel = self_ref()
                try:
                    if panel is None or panel._closing.is_set():
                        return
                    if snapshot is not None:
                        panel._latest_snapshot = snapshot
                    panel._active_operation = None
                    if not ok:
                        panel._operation_error = (
                            output or "Failed to start Journal Sync server."
                        )
                    elif snapshot is not None and not snapshot.health_ok:
                        panel._operation_error = (
                            snapshot.health_error
                            or "Server started, but /api/health did not pass TLS validation."
                        )
                    else:
                        panel._operation_error = None
                    panel._refresh_ui()
                finally:
                    op_lock.release()

            if not closing.is_set():
                ui_q.put(_finish)
            else:
                op_lock.release()

        threading.Thread(target=_worker, daemon=True).start()

    def handle_stop_click(self) -> None:
        """Gracefully stop the backend via stop_journal_sync.ps1 on a worker thread."""
        if self._closing.is_set() or not self._operation_lock.acquire(blocking=False):
            return
        if not self._latest_vm.can_stop:
            self._operation_lock.release()
            return

        self._active_operation = "stopping"
        self._operation_error = None
        self._refresh_ui()

        self_ref = weakref.ref(self)
        controller = self.controller
        closing = self._closing
        ui_q = self._ui_queue
        op_lock = self._operation_lock

        def _worker() -> None:
            ok = False
            output = ""
            try:
                ok, output = controller.stop_server()
            except Exception as exc:
                ok = False
                output = scrub_sensitive_text(str(exc))

            snapshot: ServerStatusSnapshot | None = None
            if not closing.is_set():
                try:
                    snapshot = controller.query_status()
                except Exception:
                    snapshot = None

            def _finish() -> None:
                panel = self_ref()
                try:
                    if panel is None or panel._closing.is_set():
                        return
                    if snapshot is not None:
                        panel._latest_snapshot = snapshot
                    panel._active_operation = None
                    if not ok:
                        panel._operation_error = (
                            output or "Failed to stop Journal Sync server cleanly."
                        )
                    else:
                        panel._operation_error = None
                    panel._refresh_ui()
                finally:
                    op_lock.release()

            if not closing.is_set():
                ui_q.put(_finish)
            else:
                op_lock.release()

        threading.Thread(target=_worker, daemon=True).start()

    def handle_open_click(self) -> None:
        """Open the healthy Journal Sync URL in the default web browser."""
        if not self._latest_vm.can_open or not self._latest_vm.open_url:
            return
        self._open_browser(self._latest_vm.open_url)

    def on_close(self) -> None:
        """Stop GUI polling immediately and close the window without stopping the backend."""
        self._closing.set()
        for timer_id in (self._poll_after_id, self._drain_after_id):
            if timer_id is not None:
                try:
                    self.root.after_cancel(timer_id)
                except (tk.TclError, RuntimeError):
                    pass
        self._poll_after_id = None
        self._drain_after_id = None
        self._header_logo_image = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def main() -> int:
    root = tk.Tk()
    JournalSyncControlPanel(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
