"""FastAPI application factory: compose configuration, services and routers."""
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import adaptations, exports, projects, system, test_cases
from app.core.config import STATIC_DIR, Settings
from app.core.errors import ServiceError
from app.core.middleware import BodyLimit, SecurityMiddleware
from app.repositories.projects import Store
from app.services.adaptation import AdaptationService
from app.services.auth import AuthService
from app.services.projects import ProjectService


def create_app(data_dir=None, *, settings=None):
    settings = settings or Settings.from_env(data_dir)
    store = Store(settings.data_dir)
    project_service = ProjectService(store, settings)
    adaptation_service = AdaptationService(store, project_service)

    @asynccontextmanager
    async def lifespan(app):
        stop = threading.Event()

        def clean_periodically():
            while not stop.wait(600):
                store.cleanup()

        cleaner = threading.Thread(target=clean_periodically, daemon=True, name='apipilot-cleanup')
        cleaner.start()
        try:
            yield
        finally:
            stop.set()
            cleaner.join(timeout=1)
            adaptation_service.shutdown()

    app = FastAPI(title='ApiPilot', version='0.1.0', docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.settings = settings
    app.state.store = store
    app.state.projects = project_service
    app.state.adaptations = adaptation_service
    app.state.auth = AuthService(store, settings)
    app.add_middleware(BodyLimit)
    app.add_middleware(SecurityMiddleware)

    @app.exception_handler(ServiceError)
    async def service_error(request, error):
        return JSONResponse({'detail': str(error)}, status_code=error.status_code)

    @app.exception_handler(ValueError)
    async def value_error(request, error):
        return JSONResponse({'detail': str(error)}, status_code=400)

    for router in (system.router, projects.router, adaptations.router, exports.router, test_cases.router):
        app.include_router(router)
    app.mount('/static', StaticFiles(directory=STATIC_DIR), name='static')

    @app.get('/', include_in_schema=False)
    def index():
        return FileResponse(STATIC_DIR / 'index.html')

    return app
