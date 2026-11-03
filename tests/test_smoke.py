"""App start smoke test (prompt section 20.2): a real uvicorn server, fake credentials."""

import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from adaptive_planner.project_env import base_environment
from tests.test_main import env_file

START_TIMEOUT_SECONDS = 180


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_the_app_starts_and_serves_health_openapi_and_the_ui(tmp_path: Path) -> None:
    port = free_port()
    env_file(tmp_path, api_port=port, openai_api_key="fake-key-for-smoke-test")
    import os

    env = {**base_environment(os.environ), "PYTHONIOENCODING": "utf-8"}
    server = subprocess.Popen(  # argument list, no shell
        [sys.executable, "-m", "adaptive_planner.main"],
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + START_TIMEOUT_SECONDS
        while True:
            assert server.poll() is None, (
                f"the server exited early:\n{server.stdout.read() if server.stdout else ''}"
            )
            try:
                if httpx.get(f"{base}/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            assert time.monotonic() < deadline, "the server did not start in time"
            time.sleep(1)
        assert httpx.get(f"{base}/openapi.json", timeout=10).status_code == 200
        assert (
            httpx.get(f"{base}/ui", timeout=30, follow_redirects=True).status_code
            == 200
        )
    finally:
        server.terminate()
        try:
            server.wait(timeout=30)
        except subprocess.TimeoutExpired:
            server.kill()
