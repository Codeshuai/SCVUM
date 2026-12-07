"""Request size limits, session isolation and browser security headers."""
import re
import secrets

from fastapi import HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from app.repositories.projects import digest
from app.services.file_imports import MAX_FILE, MAX_TOTAL


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        if scope['path'] == '/api/projects/upload':
            limit = MAX_TOTAL + 2 * 1024 * 1024
        elif scope['method'] == 'PUT' and re.fullmatch(r'/api/projects/[^/]+/file', scope['path']):
            # JSON escaping can be larger than the final UTF-8 source file.
            limit = MAX_FILE * 6 + 1024 * 1024
        else:
            limit = 1024 * 1024
        length = dict(scope['headers']).get(b'content-length', b'0')
        if not length.isdigit() or int(length) > limit:
            return await JSONResponse({'detail': 'Request body exceeds size limit.'}, status_code=413)(scope, receive, send)
        total = 0

        async def limited_receive():
            nonlocal total
            message = await receive()
            total += len(message.get('body', b''))
            if total > limit:
                raise HTTPException(413, 'Request body exceeds size limit.')
            return message
        await self.app(scope, limited_receive, send)


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        settings = request.app.state.settings
        store = request.app.state.store
        if settings.local_roots and request.url.hostname not in ('localhost', '127.0.0.1', '::1', 'testserver'):
            return JSONResponse({'detail': 'Only localhost addresses are allowed when local path import is enabled.'}, status_code=403)
        is_api = request.url.path.startswith('/api/')
        fresh = False
        if is_api:
            if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.headers.get('x-apipilot') != '1':
                return JSONResponse({'detail': 'Request is missing the security header; please refresh the page.'}, status_code=403)
            cookie = request.cookies.get('apipilot_session', '')
            fresh = not re.fullmatch(r'[A-Za-z0-9_-]{43}', cookie)
            token = secrets.token_urlsafe(32) if fresh else cookie
            request.state.owner = digest(token.encode())
            authorized = store.session(request.state.owner)
            if settings.access_token and not authorized and request.url.path not in ('/api/config', '/api/login', '/api/health'):
                return JSONResponse({'detail': 'Please enter the access token first.'}, status_code=401)
            request.state.authorized = authorized
        response = await call_next(request)
        if is_api:
            response.headers['Cache-Control'] = 'no-store'
            if fresh:
                response.set_cookie('apipilot_session', token, httponly=True, samesite='strict',
                                    secure=settings.cookie_secure, max_age=86400)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        return response
