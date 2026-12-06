"""Download transports for project archives, files and detection reports."""
import mimetypes
from pathlib import PurePosixPath
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from app.api.dependencies import get_projects
from app.services.projects import ProjectService

router = APIRouter(prefix='/api/projects', tags=['exports'])


@router.get('/{pid}/download')
def download(pid: str, request: Request, service: ProjectService = Depends(get_projects)):
    return Response(service.archive(pid, request.state.owner), media_type='application/zip',
                    headers={'Content-Disposition': 'attachment; filename="ApiPilot-project.zip"'})


@router.get('/{pid}/report')
def report(pid: str, request: Request, service: ProjectService = Depends(get_projects)):
    return Response(service.report(pid, request.state.owner), media_type='text/csv',
                    headers={'Content-Disposition': 'attachment; filename="ApiPilot-report.csv"'})


@router.get('/{pid}/report.xlsx')
def report_xlsx(pid: str, request: Request, service: ProjectService = Depends(get_projects)):
    return Response(
        service.report_xlsx(pid, request.state.owner),
        media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers={'Content-Disposition': 'attachment; filename="ApiPilot-report.xlsx"'},
    )


@router.get('/{pid}/download-file')
def download_file(pid: str, path: str, request: Request,
                  service: ProjectService = Depends(get_projects)):
    filename = PurePosixPath(path).name or 'download'
    media_type = mimetypes.guess_type(filename)[0] or 'application/octet-stream'
    return Response(
        service.download_file(pid, path, request.state.owner),
        media_type=media_type,
        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
