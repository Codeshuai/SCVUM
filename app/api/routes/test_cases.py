"""List built-in cases and open one isolated catalog project."""
from fastapi import APIRouter, Depends, Request

from app.api.dependencies import get_projects
from app.services.projects import ProjectService
from app.services.test_cases import catalog

router = APIRouter(prefix='/api/test-cases', tags=['projects'])


@router.get('')
def cases():
    return catalog()


@router.post('/open')
def open_cases(request: Request, reset: bool = False,
               service: ProjectService = Depends(get_projects)):
    return service.open_cases(request.state.owner, reset=reset)
