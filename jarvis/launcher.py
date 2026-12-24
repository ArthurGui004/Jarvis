"""Windows-friendly local launcher for the Jarvis web application."""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from typing import Callable

import uvicorn

from jarvis.main import create_app

HOST = "127.0.0.1"
PORT = 8000
BASE_URL = f"http://{HOST}:{PORT}"


def is_jarvis_running(base_url: str = BASE_URL, timeout: float = 0.5) -> bool:
    """Return true only when the local health endpoint identifies Jarvis."""
    try:
        with urllib.request.urlopen(f"{base_url}/health", timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return isinstance(payload, dict) and payload.get("status") == "ok" and payload.get("service") == "jarvis"
    except (OSError, TimeoutError, ValueError, urllib.error.URLError):
        return False


def is_port_in_use(host: str = HOST, port: int = PORT, timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _open_when_ready(
    open_browser: Callable[[str], object],
    *,
    base_url: str = BASE_URL,
    timeout: float = 15.0,
    interval: float = 0.1,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_jarvis_running(base_url):
            open_browser(base_url)
            return
        time.sleep(interval)
    print("O servidor não respondeu a tempo; abra o navegador em " + base_url)


def run() -> int:
    """Start one server, open the browser after readiness, and keep the terminal attached."""
    if is_jarvis_running():
        print(f"Jarvis já está em execução. Abrindo {BASE_URL}.")
        webbrowser.open(BASE_URL)
        return 0
    if is_port_in_use():
        print(f"A porta {PORT} já está em uso por outro serviço. Feche-o ou libere a porta antes de iniciar o Jarvis.")
        return 1

    server_holder: dict[str, uvicorn.Server] = {}

    def request_shutdown() -> None:
        server = server_holder.get("server")
        if server is not None:
            server.should_exit = True

    app = create_app(shutdown_callback=request_shutdown)
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT, log_level="info"))
    server_holder["server"] = server
    threading.Thread(target=_open_when_ready, args=(webbrowser.open,), daemon=True).start()
    print(f"Jarvis iniciado em {BASE_URL}. Feche o navegador para manter o servidor ativo; use Ctrl+C aqui para encerrar.")
    server.run()
    print("Servidor Jarvis encerrado.")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
