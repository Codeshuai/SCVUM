"""Resolve deployment settings once per application, independent of IDE cwd."""
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Tuple

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = PROJECT_ROOT / 'app' / 'static'
KNOWLEDGE_DIR = PROJECT_ROOT / 'data' / 'knowledge base'
EXAMPLE_FILE = PROJECT_ROOT / 'data' / 'example' / 'camera.ets'
TEST_CASE_DIR = PROJECT_ROOT / 'data' / 'test_cases'


def project_path(value):
    path = Path(value).expanduser()
    return (path if path.is_absolute() else PROJECT_ROOT / path).resolve()


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    production: bool
    cookie_secure: bool
    local_roots: Tuple[Path, ...]
    access_token: str = field(repr=False)

    @classmethod
    def from_env(cls, data_dir=None):
        env_file = project_path(os.environ.get('APIPILOT_ENV_FILE', '.env'))
        load_dotenv(env_file, override=False)
        production = os.environ.get('APIPILOT_ENV') == 'production'
        token = os.environ.get('APIPILOT_ACCESS_TOKEN', '')
        if production and len(token) < 24:
            raise RuntimeError('Production requires APIPILOT_ACCESS_TOKEN to be at least 24 characters long.')
        roots = () if production else tuple(project_path(p) for p in
            os.environ.get('APIPILOT_LOCAL_ROOTS', '').split(os.pathsep) if p)
        return cls(data_dir=project_path(data_dir or os.environ.get('APIPILOT_DATA_DIR', '.apipilot')),
                   production=production, access_token=token, local_roots=roots,
                   cookie_secure=production or os.environ.get('APIPILOT_COOKIE_SECURE') == 'true')
