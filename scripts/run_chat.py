"""Launch SHL FastAPI and the optional Streamlit UI in one console."""

import importlib.util
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main():
    if importlib.util.find_spec("streamlit") is None:
        print("Install the UI first: .venv/Scripts/python.exe -m pip install -r requirements-ui.txt")
        return 1
    for port in (8001, 8501):
        try:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", port))
        except OSError:
            print(f"Port {port} is already in use. Stop the previous chat launcher before starting another.")
            return 1
    children = []
    hidden = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        commands = [
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8001"],
            [sys.executable, "-m", "streamlit", "run", "frontend/chat.py", "--server.address", "127.0.0.1",
             "--server.port", "8501", "--server.headless", "true", "--browser.gatherUsageStats", "false"],
        ]
        for command in commands:
            children.append(subprocess.Popen(command, cwd=ROOT, creationflags=hidden))
        print("Chat: http://localhost:8501 | API docs: http://localhost:8001/docs", flush=True)
        print("Press Ctrl+C to stop both services.", flush=True)
        while all(child.poll() is None for child in children):
            time.sleep(0.5)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for child in children:
            if child.poll() is None:
                if sys.platform == "win32":
                    # Windows venv launchers can spawn another interpreter process.
                    # Stop the owned tree so it cannot keep the ports occupied.
                    subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=hidden, check=False)
                else:
                    child.terminate()
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
