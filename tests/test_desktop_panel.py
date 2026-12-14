"""Tests for Phase 5.1 Unified Desktop Control Panel, shortcuts, and PS integration."""

from __future__ import annotations

import socket
import ssl
import subprocess
import threading
import time
import tkinter as tk
from pathlib import Path

import pytest

import journal_sync_panel as panel_mod
from backend.certs import generate_local_certificates
from backend.config import BASE_DIR
from tests.conftest import make_synthetic_mp4


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _pump_tk_until(root: tk.Tk, predicate, timeout_seconds: float = 20.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        root.update()
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("Timed out waiting for Tkinter UI condition")


def test_view_model_distinguishes_process_states_health_and_scrubs_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "super-secret-panel-token-xyz"
    monkeypatch.setenv("JOURNAL_SYNC_UPLOAD_TOKEN", secret)

    stopped = panel_mod.ServerStatusSnapshot(
        process_state="stopped",
        pid=None,
        host="0.0.0.0",
        scheme="https",
        port=5000,
        lan_ip="192.168.1.50",
        lan_url="https://192.168.1.50:5000",
        local_url="https://127.0.0.1:5000",
        health_ok=False,
        health_status="not_running",
        health_error=None,
        health_body=None,
        checked_at="2026-12-14T16:30:00Z",
    )
    vm_stopped = panel_mod.compute_panel_view_model(stopped)
    assert vm_stopped.status_label == "Stopped"
    assert vm_stopped.can_start is True
    assert vm_stopped.can_stop is False
    assert vm_stopped.can_open is False

    # Running process with healthy endpoint
    healthy = panel_mod.ServerStatusSnapshot(
        process_state="running",
        pid=4321,
        host="0.0.0.0",
        scheme="https",
        port=5000,
        lan_ip="192.168.1.50",
        lan_url="https://192.168.1.50:5000",
        local_url="https://127.0.0.1:5000",
        health_ok=True,
        health_status="ok",
        health_error=None,
        health_body={"application": "Journal Sync", "version": "0.2.0", "status": "ok"},
        checked_at="2026-12-14T16:30:05Z",
    )
    vm_running = panel_mod.compute_panel_view_model(healthy)
    assert vm_running.status_label == "Running"
    assert vm_running.pid_display == "4321"
    assert vm_running.can_start is False
    assert vm_running.can_stop is True
    assert vm_running.can_open is True
    assert vm_running.open_url == "https://192.168.1.50:5000"

    # Running process whose strict TLS health endpoint failed must NOT look stopped or allow open/duplicate start
    unhealthy = panel_mod.ServerStatusSnapshot(
        process_state="running",
        pid=4321,
        host="0.0.0.0",
        scheme="https",
        port=5000,
        lan_ip="192.168.1.50",
        lan_url="https://192.168.1.50:5000",
        local_url="https://127.0.0.1:5000",
        health_ok=False,
        health_status="unreachable",
        health_error="SSLCertVerificationError: certificate verify failed",
        health_body=None,
        checked_at="2026-12-14T16:30:10Z",
    )
    vm_unhealthy = panel_mod.compute_panel_view_model(unhealthy)
    assert vm_unhealthy.status_label == "Error"
    assert vm_unhealthy.process_display == "Running"
    assert "Unreachable" in vm_unhealthy.health_display
    assert vm_unhealthy.can_start is False
    assert vm_unhealthy.can_stop is True
    assert vm_unhealthy.can_open is False

    # Starting / Stopping transient states lock controls
    assert panel_mod.compute_panel_view_model(stopped, active_operation="starting").status_label == "Starting"
    assert panel_mod.compute_panel_view_model(healthy, active_operation="stopping").status_label == "Stopping"

    # Foreign PID must never enable stop
    foreign = panel_mod.ServerStatusSnapshot(
        process_state="foreign_pid",
        pid=9999,
        host="0.0.0.0",
        scheme="https",
        port=5000,
        lan_ip="192.168.1.50",
        lan_url="https://192.168.1.50:5000",
        local_url="https://127.0.0.1:5000",
        health_ok=False,
        health_status="not_running",
        health_error=None,
        health_body=None,
        checked_at="2026-12-14T16:30:12Z",
    )
    vm_foreign = panel_mod.compute_panel_view_model(foreign)
    assert vm_foreign.status_label == "Error"
    assert vm_foreign.can_stop is False
    assert vm_foreign.can_open is False

    # Upload token never leaks in error messages
    vm_err = panel_mod.compute_panel_view_model(
        stopped,
        operation_error=f"Failure mentioning {secret} should be scrubbed",
    )
    assert secret not in vm_err.status_detail
    assert "[REDACTED]" in vm_err.status_detail


def test_install_shortcuts_replaces_legacy_three_with_single_desktop_shortcut(
    tmp_path: Path,
) -> None:
    desktop = tmp_path / "Desktop"
    desktop.mkdir()

    legacy_names = [
        "Start Journal Sync.lnk",
        "Stop Journal Sync.lnk",
        "Journal Sync Status.lnk",
    ]
    for name in legacy_names:
        (desktop / name).write_text("legacy", encoding="utf-8")

    unrelated = desktop / "My Personal Notes.lnk"
    unrelated.write_text("keep-me", encoding="utf-8")

    ps_exe = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    proc = subprocess.run(
        [
            ps_exe,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(BASE_DIR / "install_shortcuts.ps1"),
            "-TargetDir",
            str(desktop),
        ],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout

    remaining_names = sorted(p.name for p in desktop.iterdir())
    assert remaining_names == ["Journal Sync.lnk", "My Personal Notes.lnk"]
    assert unrelated.read_text(encoding="utf-8") == "keep-me"

    inspect_cmd = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut("
        f"'{desktop / 'Journal Sync.lnk'}'); "
        "Write-Output ($s.TargetPath + '|' + $s.Arguments + '|' + $s.WorkingDirectory + '|' + $s.IconLocation)"
    )
    inspected = subprocess.run(
        [ps_exe, "-NoProfile", "-Command", inspect_cmd],
        capture_output=True,
        text=True,
        check=True,
    )
    target_path, args, work_dir, icon_loc = inspected.stdout.strip().split("|")
    assert target_path.lower().endswith(r"\.venv\scripts\pythonw.exe")
    assert "journal_sync_panel.py" in args
    assert Path(work_dir).resolve() == BASE_DIR.resolve()
    assert "journal-sync.ico" in icon_loc.lower()


def test_gui_full_lifecycle_against_temp_https_powershell_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive_dir = tmp_path / "archive"
    certs_dir = tmp_path / "certs"
    runtime_dir = tmp_path / "runtime"
    logs_dir = tmp_path / "logs"
    archive_dir.mkdir()
    runtime_dir.mkdir()
    logs_dir.mkdir()

    cert_paths = generate_local_certificates(out_dir=certs_dir, lan_ip="127.0.0.1")
    port = _find_free_port()
    token = "panel-e2e-secret-token-98765"

    monkeypatch.setenv("JOURNAL_SYNC_ARCHIVE_DIR", str(archive_dir))
    monkeypatch.setenv("JOURNAL_SYNC_UPLOAD_TOKEN", token)
    monkeypatch.setenv("JOURNAL_SYNC_HOST", "0.0.0.0")
    monkeypatch.setenv("JOURNAL_SYNC_PORT", str(port))
    monkeypatch.setenv("JOURNAL_SYNC_SSL_CERT", str(cert_paths.server_cert_path))
    monkeypatch.setenv("JOURNAL_SYNC_SSL_KEY", str(cert_paths.server_key_path))
    monkeypatch.setenv("JOURNAL_SYNC_SSL_CA", str(cert_paths.ca_cert_path))
    monkeypatch.setenv("JOURNAL_SYNC_RUNTIME_DIR", str(runtime_dir))
    monkeypatch.setenv("JOURNAL_SYNC_LOGS_DIR", str(logs_dir))

    controller = panel_mod.PowerShellBackendController(project_root=BASE_DIR)
    opened_urls: list[str] = []

    root1 = tk.Tk()
    root1.withdraw()
    root2: tk.Tk | None = None
    try:
        panel1 = panel_mod.JournalSyncControlPanel(
            root1,
            controller=controller,
            poll_interval_ms=3500,
            open_browser_fn=lambda url: (opened_urls.append(url), True)[1],
        )

        # 1. Launches cleanly and detects Stopped state after initial poll
        _pump_tk_until(
            root1,
            lambda: panel1._latest_snapshot is not None
            and panel1._latest_vm.status_label == "Stopped",
            timeout_seconds=15.0,
        )
        assert panel1._latest_vm.can_start is True
        assert panel1._latest_vm.can_stop is False
        assert panel1._latest_vm.can_open is False
        assert str(port) in panel1._latest_vm.port_display

        # 2. Start transitions Starting -> Running and prevents duplicate starts
        panel1.handle_start_click()
        assert panel1._latest_vm.status_label == "Starting"
        assert panel1._latest_vm.can_start is False
        _pump_tk_until(root1, lambda: panel1._latest_vm.status_label == "Running", timeout_seconds=25.0)

        pid_first = panel1._latest_snapshot.pid
        assert pid_first is not None
        assert panel1._latest_vm.can_start is False
        assert panel1._latest_vm.can_stop is True
        assert panel1._latest_vm.can_open is True
        assert token not in panel1._latest_vm.status_detail
        assert token not in panel1._latest_vm.health_display

        # Calling start_server again via PowerShell must report already running without changing PID
        dup_ok, dup_out = controller.start_server()
        assert dup_ok is True
        assert "already running" in dup_out.lower()
        assert controller.query_status().pid == pid_first

        # 3. Open Journal Sync triggers expected LAN HTTPS URL
        panel1.handle_open_click()
        assert len(opened_urls) == 1
        assert opened_urls[0].startswith("https://") and f":{port}" in opened_urls[0]

        # 4. Closing GUI stops polling cleanly and leaves backend running independently
        panel1.on_close()
        assert panel1._closing.is_set() is True
        after_close_status = controller.query_status()
        assert after_close_status.process_state == "running"
        assert after_close_status.health_ok is True
        assert after_close_status.pid == pid_first

        # 5. Reopening GUI immediately detects already-running backend
        root2 = tk.Tk()
        root2.withdraw()
        panel2 = panel_mod.JournalSyncControlPanel(
            root2,
            controller=controller,
            poll_interval_ms=3500,
        )
        _pump_tk_until(root2, lambda: panel2._latest_vm.status_label == "Running", timeout_seconds=15.0)
        assert panel2._latest_snapshot.pid == pid_first
        assert panel2._latest_vm.can_open is True

        # 6. Hold an active HTTPS upload in-flight while Stop Server is clicked -> must drain cleanly
        mp4_bytes = make_synthetic_mp4(b"gui-stop-active-upload-drain-payload")
        boundary = "----JournalSyncPanelDrainBoundary"
        body_part1 = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="video"; filename="drain.mp4"\r\n'
            "Content-Type: video/mp4\r\n\r\n"
        ).encode("utf-8") + mp4_bytes[:20]
        body_part2 = mp4_bytes[20:] + f"\r\n--{boundary}--\r\n".encode("utf-8")
        total_len = len(body_part1) + len(body_part2)
        headers_raw = (
            f"POST /api/upload HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            f"Authorization: Bearer {token}\r\n"
            f"Content-Type: multipart/form-data; boundary={boundary}\r\n"
            f"Content-Length: {total_len}\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("utf-8")

        upload_started = threading.Event()
        release_upload = threading.Event()
        upload_response: list[bytes] = []

        def _slow_https_upload() -> None:
            ctx = ssl.create_default_context(cafile=str(cert_paths.ca_cert_path))
            with socket.create_connection(("127.0.0.1", port), timeout=10) as raw_sock:
                with ctx.wrap_socket(raw_sock, server_hostname="127.0.0.1") as tls_sock:
                    tls_sock.sendall(headers_raw + body_part1)
                    upload_started.set()
                    release_upload.wait(timeout=10)
                    tls_sock.sendall(body_part2)
                    chunks: list[bytes] = []
                    while True:
                        data = tls_sock.recv(4096)
                        if not data:
                            break
                        chunks.append(data)
                    upload_response.append(b"".join(chunks))

        upload_thread = threading.Thread(target=_slow_https_upload, daemon=True)
        upload_thread.start()
        assert upload_started.wait(timeout=5)
        time.sleep(0.25)

        panel2.handle_stop_click()
        assert panel2._latest_vm.status_label == "Stopping"
        time.sleep(0.6)
        release_upload.set()
        upload_thread.join(timeout=10)

        assert upload_response and b"201 CREATED" in upload_response[0].upper()
        assert (archive_dir / "Day1.mp4").read_bytes() == mp4_bytes

        _pump_tk_until(root2, lambda: panel2._latest_vm.status_label == "Stopped", timeout_seconds=25.0)
        assert panel2._latest_vm.can_start is True
        assert panel2._latest_vm.can_stop is False
        assert panel2._latest_vm.can_open is False
        assert not (runtime_dir / "journal_sync.pid").exists()
        panel2.on_close()
    finally:
        for win in (root1, root2):
            if win is not None:
                try:
                    win.destroy()
                except tk.TclError:
                    pass
        # Safety guarantee: ensure no temp test worker survives on test failure
        if (runtime_dir / "journal_sync.pid").exists():
            controller.stop_server()
