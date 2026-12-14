"""Tests for run.py active-request tracking and graceful stop-file shutdown."""

from __future__ import annotations

import os
import socket
import threading
import time
import urllib.request
from pathlib import Path

import pytest

import run as run_module


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_active_request_tracker_waits_for_in_flight_request() -> None:
    started = threading.Event()
    release = threading.Event()

    def slow_app(_environ, start_response):
        started.set()
        release.wait(timeout=3)
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [b"done"]

    tracker = run_module._ActiveRequestTracker(slow_app)
    result_chunks: list[bytes] = []

    def invoke():
        chunks = list(tracker({}, lambda *_args: None))
        result_chunks.extend(chunks)

    t = threading.Thread(target=invoke)
    t.start()
    assert started.wait(timeout=2)

    # While request is active, wait_until_idle(0.05) must return False
    assert tracker.wait_until_idle(0.05) is False

    release.set()
    assert tracker.wait_until_idle(2.0) is True
    t.join(timeout=2)
    assert result_chunks == [b"done"]


def test_run_server_graceful_stop_file_shutdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    port = _find_free_port()
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir()
    monkeypatch.setenv("JOURNAL_SYNC_RUNTIME_DIR", str(runtime_dir))

    server_thread = threading.Thread(
        target=run_module.run_server,
        args=("127.0.0.1", port, False, None),
        daemon=True,
    )
    server_thread.start()

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + 5.0
    health_ok = False
    while time.monotonic() < deadline:
        try:
            with opener.open(f"http://127.0.0.1:{port}/api/health", timeout=1) as resp:
                if resp.status == 200:
                    health_ok = True
                    break
        except OSError:
            time.sleep(0.1)

    assert health_ok is True

    stop_file = runtime_dir / f"journal_sync_{os.getpid()}.stop"
    stop_file.write_text("stop", encoding="utf-8")

    server_thread.join(timeout=5.0)
    assert not server_thread.is_alive()
    assert not stop_file.exists()
