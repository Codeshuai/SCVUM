"""FastAPI entry point: import main:app, or click Run on this file."""

# Used when you click Run on this file. An ASGI server can override these values.
HOST = '127.0.0.1'
PORT = 8000


if __name__ == '__main__':
    # The launcher checks the port before importing main:app. This avoids
    # initializing a second project store when a server is already running.
    from app.core.launcher import main as start_server

    start_server(host=HOST, port=PORT)
else:
    from fastapi import FastAPI
    from app.main import create_app

    # create_app returns the FastAPI instance with all existing routes,
    # middleware, static files and lifespan hooks registered.
    app: FastAPI = create_app()