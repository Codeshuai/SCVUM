"""Compatibility shim for the original uvicorn webapp.main:create_app command."""
from app.main import create_app

__all__ = ['create_app']
