"""Application entrypoint for Journal Sync."""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from werkzeug.serving import make_server

from backend.app import create_app
from backend.network import build_ssl_context, detect_lan_ipv4, is_loopback_host

app = create_app()


class _ActiveRequestTracker:
    """WSGI wrapper tracking in-flight requests for graceful shutdown."""

    def __init__(self, wsgi_app: Any) -> None:
        self._wsgi_app = wsgi_app
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._active = 0

    def __call__(self, environ: dict[str, Any], start_response: Any) -> Any:
        with self._lock:
            self._active += 1

        try:
            response_iter = self._wsgi_app(environ, start_response)
        except Exception:
            self._decrement()
            raise

        return self._wrap_response(response_iter)

    def _wrap_response(self, response_iter: Any):
        try:
            for chunk in response_iter:
                yield chunk
        finally:
            if hasattr(response_iter, "close"):
                try:
                    response_iter.close()
                except Exception:
                    pass
            self._decrement()

    def _decrement(self) -> None:
        with self._lock:
            self._active = max(0, self._active - 1)
            if self._active == 0:
                self._cond.notify_all()

    def wait_until_idle(self, timeout_seconds: float) -> bool:
        deadline = time.monotonic() + timeout_seconds
        with self._lock:
            while self._active > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(timeout=remaining)
            return True


def resolve_server_settings(config: Mapping[str, Any]) -> tuple[str, int, bool, object | None]:
    host: str = str(config["HOST"])
    port: int = int(config["PORT"])
    debug: bool = bool(config["DEBUG"])
    cert_file = config.get("SSL_CERT_FILE")
    key_file = config.get("SSL_KEY_FILE")
    trust_proxy = bool(config.get("TRUST_PROXY"))

    if bool(cert_file) ^ bool(key_file):
        raise ValueError(
            "Both JOURNAL_SYNC_SSL_CERT and JOURNAL_SYNC_SSL_KEY must be set together."
        )

    ssl_context = None
    if cert_file and key_file:
        ssl_context = build_ssl_context(cert_file, key_file)

    if not is_loopback_host(host) and ssl_context is None and not trust_proxy:
        raise RuntimeError(
            "Refusing to bind plain HTTP to a non-loopback address without TLS. "
            "Generate local certificates with `python -m backend.certs` and set "
            "JOURNAL_SYNC_SSL_CERT and JOURNAL_SYNC_SSL_KEY."
        )

    return host, port, debug, ssl_context


def _print_startup_banner(host: str, port: int, has_tls: bool) -> None:
    scheme = "https" if has_tls else "http"
    print(f"Journal Sync starting ({scheme.upper()})...")
    print(f"  Local URL: {scheme}://127.0.0.1:{port}")

    if host == "0.0.0.0":
        lan_ip = detect_lan_ipv4()
        if lan_ip:
            print(f"  LAN URL:   {scheme}://{lan_ip}:{port}")
        else:
            print("  LAN URL:   Unable to detect an active LAN IPv4 address.")
        print(
            "  Firewall:  Ensure Windows Firewall allows inbound TCP on port "
            f"{port} for Private networks if Android cannot connect."
        )
    elif not is_loopback_host(host):
        print(f"  LAN URL:   {scheme}://{host}:{port}")


def _resolve_stop_file() -> Path | None:
    runtime_dir = os.environ.get("JOURNAL_SYNC_RUNTIME_DIR", "").strip()
    if not runtime_dir:
        return None
    return Path(runtime_dir).resolve() / f"journal_sync_{os.getpid()}.stop"


def run_server(
    bind_host: str,
    bind_port: int,
    debug_mode: bool,
    tls_context: Any,
) -> None:
    """Run Werkzeug threaded server with graceful stop-file and signal shutdown."""
    if debug_mode:
        app.run(
            host=bind_host,
            port=bind_port,
            debug=True,
            ssl_context=tls_context,
        )
        return

    tracker = _ActiveRequestTracker(app)
    server = make_server(
        bind_host,
        bind_port,
        tracker,
        threaded=True,
        ssl_context=tls_context,
    )
    shutdown_requested = threading.Event()
    stop_file = _resolve_stop_file()

    def trigger_shutdown(reason: str) -> None:
        if shutdown_requested.is_set():
            return
        shutdown_requested.set()
        print(f"Journal Sync graceful shutdown requested ({reason})...", flush=True)
        threading.Thread(target=server.shutdown, daemon=True).start()

    def _signal_handler(signum: int, _frame: Any) -> None:
        trigger_shutdown(f"signal={signum}")

    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _signal_handler)
            except (ValueError, OSError):
                pass

    if stop_file is not None:
        def _watch_stop_file() -> None:
            while not shutdown_requested.is_set():
                if stop_file.exists():
                    trigger_shutdown("stop_file")
                    return
                time.sleep(0.2)

        threading.Thread(target=_watch_stop_file, daemon=True).start()

    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        drain_timeout = float(os.environ.get("JOURNAL_SYNC_SHUTDOWN_TIMEOUT", "15"))
        drained = tracker.wait_until_idle(drain_timeout)
        if not drained:
            print("Graceful drain timeout reached; closing server socket.", file=sys.stderr, flush=True)
        server.server_close()
        if stop_file is not None:
            try:
                stop_file.unlink(missing_ok=True)
            except OSError:
                pass
        print("Journal Sync stopped cleanly.", flush=True)


if __name__ == "__main__":
    try:
        bind_host, bind_port, debug_mode, tls_context = resolve_server_settings(app.config)
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        print(f"Startup error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    _print_startup_banner(bind_host, bind_port, tls_context is not None)
    run_server(bind_host, bind_port, debug_mode, tls_context)
