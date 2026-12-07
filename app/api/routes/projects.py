"""Project/file HTTP endpoints; ownership and persistence stay in services."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.datastructures import UploadFile

from app.api.dependencies import get_projects
from app.schemas.requests import LocalImport, SaveFile
from app.schemas.responses import public_project
from app.services.file_imports import MAX_FILE, MAX_FILES, MAX_TOTAL, excluded, safe_name
from app.services.projects import ProjectService

router = APIRouter(prefix='/api/projects', tags=['projects'])


@router.get('')
def projects(request: Request, service: ProjectService = Depends(get_projects)):
    return service.list(request.state.owner)


@router.post('/upload')
async def upload(request: Request, service: ProjectService = Depends(get_projects)):
    entries, total = [], 0
    async with request.form(max_files=MAX_FILES, max_fields=10, max_part_size=1024 * 1024) as form:
        client_ignored = int(form.get('client_ignored', '0'))
        if not 0 <= client_ignored <= 1000000:
            raise HTTPException(400, 'Invalid skipped file count.')
        uploads = form.getlist('files')
        if not uploads or any(not isinstance(file, UploadFile) for file in uploads):
            raise HTTPException(400, 'Please select a file or folder.')
        for file in uploads:
            name = safe_name(file.filename or '')
            if excluded(name):
                entries.append((name, b''))
                continue
            data = await file.read(MAX_FILE + 1)
            total += len(data)
            if len(data) > MAX_FILE or total > MAX_TOTAL:
                raise HTTPException(413, 'File exceeds 5 MB or project exceeds 50 MB.')
            entries.append((name, data))
    first = entries[0][0]
    name = first.split('/')[0] if '/' in first else (first if len(entries) == 1 else 'Uploaded Source')
    return service.create(entries, request.state.owner, name, client_ignored)


@router.post('/local')
def local_import(body: LocalImport, request: Request, service: ProjectService = Depends(get_projects)):
    host = request.client.host if request.client else None
    return service.import_local(body.path, request.state.owner, host)


@router.post('/example')
def example(request: Request, service: ProjectService = Depends(get_projects)):
    return service.example(request.state.owner)


@router.get('/{pid}')
def project(pid: str, request: Request, service: ProjectService = Depends(get_projects)):
    return public_project(service.owned(pid, request.state.owner))


@router.get('/{pid}/file')
def file(pid: str, path: str, request: Request, service: ProjectService = Depends(get_projects)):
    return service.file(pid, path, request.state.owner)


@router.put('/{pid}/file')
def save_file(pid: str, body: SaveFile, request: Request, service: ProjectService = Depends(get_projects)):
    return service.save_file(pid, request.state.owner, body.path, body.content,
                             body.base_hash, body.template_hash)


@router.delete('/{pid}/results')
def clear_results(pid: str, request: Request, path: Optional[str] = None,
                  service: ProjectService = Depends(get_projects)):
    return service.clear_result_cache(pid, request.state.owner, path)


@router.delete('/{pid}')
def delete(pid: str, request: Request, service: ProjectService = Depends(get_projects)):
    return service.delete(pid, request.state.owner)
