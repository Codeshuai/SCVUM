"""Session authorization and bounded login attempts."""
import secrets
import time

from app.core.errors import ServiceError


class AuthService:
    def __init__(self, store, settings):
        self.store = store
        self.settings = settings
        self.attempts = {}

    def login(self, owner, host, token):
        now = time.time()
        with self.store.lock:
            for key in list(self.attempts):
                if now - self.attempts[key][0] > 60:
                    del self.attempts[key]
            since, attempts = self.attempts.get(host, (now, 0))
            self.attempts[host] = (since, attempts + 1)
            if attempts >= 5:
                raise ServiceError('Too many login attempts. Please try again in one minute.', 429)
            expected = self.settings.access_token
            if expected and not secrets.compare_digest(token.encode(), expected.encode()):
                raise ServiceError('Invalid access token.', 401)
            self.store.session(owner, authorize=True)
        return {'ok': True}
