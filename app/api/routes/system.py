"""Service readiness, supported versions and session login."""
from fastapi import APIRouter, Depends, Request

from app.api.dependencies import get_auth, get_settings
from app.core.config import Settings
from app.integrations.llm import is_configured
from app.schemas.requests import Login, Versions
from app.services.auth import AuthService
from app.services.file_imports import MAX_FILES
from app.services.versions import CHANGE_LEVELS, adaptation_plan

router = APIRouter(prefix='/api', tags=['system'])


@router.get('/health')
def health():
    return {'status': 'ok'}


@router.get('/config')
def config(request: Request, settings: Settings = Depends(get_settings)):
    return {'change_levels': CHANGE_LEVELS, 'model_configured': is_configured(),
            'local_import': bool(settings.local_roots),
            'auth_required': bool(settings.access_token and not request.state.authorized),
            'limits': {'files': MAX_FILES, 'total_mb': 50, 'file_mb': 5}, 'retention_hours': 24}


@router.post('/login')
def login(body: Login, request: Request, auth: AuthService = Depends(get_auth)):
    host = request.client.host if request.client else 'unknown'
    return auth.login(request.state.owner, host, body.token)


@router.post('/versions')
def versions(body: Versions):
    return adaptation_plan(body.source, body.target)
