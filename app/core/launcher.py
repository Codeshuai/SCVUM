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
            '当前 Python 环境没有安装项目依赖。\n'
            '请在 IDE 中选择项目的虚拟环境解释器：\n'
            '  Windows: .venv/Scripts/python.exe\n'
            '  Ubuntu:  .venv/bin/python\n'
            f'当前解释器：{sys.executable}\n'
            '首次使用需要在所选环境安装 requirements.txt 中的依赖。'
        ) from None

    # Check before loading create_app: a second instance must not reset job state.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((host, port))
    except OSError:
        raise SystemExit(
            f'无法使用 {host}:{port}，端口可能已被占用或当前地址不可用。\n'
            '若 ApiPilot 已经启动，可以直接在浏览器访问它。\n'
            '否则，请停止旧服务，或修改启动文件中的 HOST / PORT 后再运行。'
        ) from None

    # IDEs can choose a different working directory; keep relative data paths stable.
    os.chdir(ROOT)
    url_host = '127.0.0.1' if host == '0.0.0.0' else host
    print(f'ApiPilot（FastAPI）启动中，浏览器访问：http://{url_host}:{port}')
    print('停止服务：点击 IDE 的停止按钮，或在运行窗口按 Ctrl+C。')
    uvicorn.run('main:app', host=host, port=port, workers=1)


if __name__ == '__main__':
    main()
