"""Shared server launcher; main.py is the primary FastAPI entry point."""
import os
import socket
import sys
from pathlib import Path


# Local use: keep 127.0.0.1. For access from other computers, use 0.0.0.0.
HOST = '127.0.0.1'
PORT = 8000
ROOT = Path(__file__).resolve().parents[2]


def main(host=HOST, port=PORT):
    try:
        import uvicorn
    except ModuleNotFoundError as error:
        if error.name != 'uvicorn':
            raise
        raise SystemExit(
            'Project dependencies are not installed in the current Python environment.\n'
            'Please select the project virtual environment interpreter in your IDE:\n'
            '  Windows: .venv/Scripts/python.exe\n'
            '  Ubuntu:  .venv/bin/python\n'
            f'Current interpreter: {sys.executable}\n'
            'For first-time setup, install the dependencies from requirements.txt in the selected environment.'
        ) from None

    # Check before loading create_app: a second instance must not reset job state.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((host, port))
    except OSError:
        raise SystemExit(
            f'Cannot bind to {host}:{port}; the port may already be in use or the address is unavailable.\n'
            'If AMOVE is already running, you can access it directly in your browser.\n'
            'Otherwise, stop the existing server or update HOST / PORT in the launcher before retrying.'
        ) from None

    # IDEs can choose a different working directory; keep relative data paths stable.
    os.chdir(ROOT)
    url_host = '127.0.0.1' if host == '0.0.0.0' else host
    print(f'Starting AMOVE (FastAPI); open in browser: http://{url_host}:{port}')
    print('To stop the server: click the Stop button in your IDE, or press Ctrl+C in the terminal.')
    uvicorn.run('main:app', host=host, port=port, workers=1)


if __name__ == '__main__':
    main()
