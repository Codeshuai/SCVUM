"""Validated HTTP input contracts."""
from typing import Literal, Optional

from pydantic import BaseModel, Field, SecretStr, StrictInt


class Versions(BaseModel):
    source: StrictInt
    target: StrictInt


class UserModel(BaseModel):
    provider: Literal['deepseek', 'glm', 'kimi']
    model: Literal['deepseek-v4-flash', 'deepseek-v4-pro', 'glm-5.2', 'glm-5.3',
                   'kimi-k3', 'kimi-k2.7-code']
    api_key: SecretStr

class RunRequest(Versions):
    target_system: Literal['harmonyos', 'android'] = 'harmonyos'
    user_model: Optional[UserModel] = None
    scope: Literal['all', 'file'] = 'all'
    path: Optional[str] = None
    consent: bool = False


class Review(BaseModel):
    path: str
    proposal_id: str
    action: Literal['accept', 'reject']


class SaveFile(BaseModel):
    path: str
    content: str
    base_hash: str = Field(min_length=64, max_length=64, pattern=r'^[0-9a-f]{64}$')
    template_hash: Optional[str] = Field(
        default=None, min_length=64, max_length=64, pattern=r'^[0-9a-f]{64}$')


class LocalImport(BaseModel):
    path: str


class Login(BaseModel):
    token: str
