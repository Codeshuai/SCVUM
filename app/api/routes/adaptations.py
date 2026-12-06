"""Detection jobs and proposal review HTTP endpoints."""
from fastapi import APIRouter, Depends, Request

from app.api.dependencies import get_adaptations, get_projects
from app.schemas.requests import Review, RunRequest
from app.services.adaptation import AdaptationService
from app.services.projects import ProjectService

router = APIRouter(prefix='/api/projects', tags=['adaptation'])


@router.post('/{pid}/run')
def run(pid: str, body: RunRequest, request: Request, service: AdaptationService = Depends(get_adaptations)):
    user_model = None
    if body.user_model:
        user_model = {'provider': body.user_model.provider, 'model': body.user_model.model,
                      'api_key': body.user_model.api_key.get_secret_value()}
    return service.start(pid, request.state.owner, body.source, body.target, body.scope, body.path,
                         body.consent, body.target_system, user_model)


@router.post('/{pid}/stop')
def stop(pid: str, request: Request, service: AdaptationService = Depends(get_adaptations)):
    return service.stop(pid, request.state.owner)


@router.post('/{pid}/review')
def review(pid: str, body: Review, request: Request, service: ProjectService = Depends(get_projects)):
    return service.review(pid, request.state.owner, body.path, body.proposal_id, body.action)
