"""Dependency injection accessors; each app owns its service instances."""
from fastapi import Request

from app.core.config import Settings
from app.services.adaptation import AdaptationService
from app.services.auth import AuthService
from app.services.projects import ProjectService


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_projects(request: Request) -> ProjectService:
    return request.app.state.projects


def get_adaptations(request: Request) -> AdaptationService:
    return request.app.state.adaptations


def get_auth(request: Request) -> AuthService:
    return request.app.state.auth
