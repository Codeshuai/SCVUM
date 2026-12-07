"""Project import, ownership, review and export use cases (no FastAPI imports)."""
import csv
import io
import ipaddress
import os
import time
import uuid
import zipfile
from pathlib import Path

from app.core.config import EXAMPLE_FILE
from app.core.errors import ServiceError
from app.repositories.projects import TTL, digest
from app.schemas.responses import public_project
from app.services.diff import diff_lines
from app.services.detection import mask_comments
from app.services.file_imports import MAX_FILE, MAX_FILES, MAX_TOTAL, excluded, prepare_files
from app.services.excel import build_xlsx
from app.services.test_cases import catalog, load_case, restore_template, save_template, template_snapshot
from app.services.versions import adaptation_plan

BUSY = ('queued', 'running')


class ProjectService:
    def __init__(self, store, settings):
        self.store = store
        self.settings = settings

    def owned(self, pid, owner):
        try:
            return self.store.get(pid, owner)
        except KeyError:
            raise ServiceError('Project does not exist, has expired, or does not belong to the current session.', 404) from None

    @staticmethod
    def require_idle(project):
        if project.get('job', {}).get('status') in BUSY:
            raise ServiceError('Project scan is currently in progress; please wait until it finishes.', 409)

    @staticmethod
    def require_completed_file(project, path):
        """Allow file-level work during a batch only after that file is finalized."""
        if (project.get('job', {}).get('status') in BUSY and
                path not in project.get('file_results', {})):
            raise ServiceError('This file is still being processed; please wait until it finishes.', 409)

    def create(self, entries, owner, name, client_ignored=0):
        self.store.cleanup()
        files, manifest, ignored = prepare_files(entries)
        project = {'id': uuid.uuid4().hex, 'name': name[:100], 'files': manifest,
                   'ignored': ignored + client_ignored, 'findings': [], 'proposals': {}, 'job': {},
                   'plan': None, 'file_plans': {}, 'target_system': 'harmonyos',
                   'expires_at': time.time() + TTL}
        self.store.create(project, owner, files)
        return public_project(project)

    def list(self, owner):
        self.store.cleanup()
        return [public_project(project) for project in self.store.projects(owner)]

    def example(self, owner):
        return self.create([('HarmonyDemo/entry/src/main/ets/Camera.ets', EXAMPLE_FILE.read_bytes())],
                           owner, 'HarmonyDemo')

    def open_cases(self, owner, reset=False):
        self.store.cleanup()
        with self.store.lock:
            existing = next((project for project in self.store.projects(owner)
                             if project.get('builtin_case', {}).get('id') == 'builtin-test-cases'), None)
            if existing and not reset:
                return public_project(existing)
            if existing:
                self.require_idle(existing)
            cases, entries = [], []
            for item in catalog():
                entry, content = load_case(item['id'])
                entry['path'] = f"{entry['id']}/{entry['filename']}"
                cases.append(entry)
                entries.append((entry['path'], content))
            files, manifest, ignored = prepare_files(entries)
            project = {'id': existing['id'] if existing else uuid.uuid4().hex,
                       'name': 'Built-in Test Cases', 'files': manifest, 'ignored': ignored,
                       'findings': [], 'proposals': {}, 'file_results': {}, 'job': {},
                       'builtin_case': {'id': 'builtin-test-cases', 'title': 'Built-in Test Cases',
                                        'cases': cases},
                       'plan': None, 'file_plans': {}, 'target_system': 'harmonyos',
                       'expires_at': existing['expires_at'] if existing else time.time() + TTL}
            if existing:
                self.store.replace_files(project, files)
            else:
                self.store.create(project, owner, files)
            return public_project(project)

    @staticmethod
    def builtin_for_path(project, path):
        builtin = project.get('builtin_case') or {}
        return next((case for case in builtin.get('cases', []) if case.get('path') == path), None)

    def import_local(self, path_text, owner, client_host):
        try:
            loopback = ipaddress.ip_address(client_host).is_loopback
        except (ValueError, TypeError):
            loopback = False
        if not self.settings.local_roots or not loopback:
            raise ServiceError('Local path import is restricted to administrator-enabled loopback hosts; upload files for remote use.', 403)
        raw = Path(path_text)
        if not raw.is_absolute():
            raise ServiceError('Please provide an absolute file path.')
        root = raw.resolve()
        if not any(root == allowed or allowed in root.parents for allowed in self.settings.local_roots):
            raise ServiceError('Path is outside the administrator-allowed import directories.', 403)
        if not root.exists():
            raise ServiceError('Path does not exist.', 404)
        entries, total = [], 0
        if root.is_file():
            paths = [(root.name, root)]
        else:
            paths = []
            for parent, dirs, files in os.walk(root, followlinks=False):
                dirs[:] = [name for name in dirs if not excluded(name + '/placeholder') and
                           not (Path(parent) / name).is_symlink() and
                           (Path(parent) / name).resolve().is_relative_to(root)]
                for name in files:
                    path = Path(parent) / name
                    relative = root.name + '/' + path.relative_to(root).as_posix()
                    if excluded(relative):
                        continue
                    paths.append((relative, path))
                    if len(paths) > MAX_FILES:
                        raise ServiceError('File count exceeds 1,000.', 413)
        for relative, path in paths:
            resolved = path.resolve()
            if path.is_symlink() or (resolved != root and root not in resolved.parents) or not resolved.is_file():
                raise ServiceError('Symbolic links and out-of-bounds paths are not supported.')
            if resolved.stat().st_size > MAX_FILE:
                raise ServiceError('File exceeds 5 MB.', 413)
            data = resolved.read_bytes()
            total += len(data)
            if total > MAX_TOTAL:
                raise ServiceError('Project size exceeds 50 MB.', 413)
            entries.append((relative, data))
        return self.create(entries, owner, root.name)

    def file(self, pid, path, owner):
        with self.store.lock:
            project = self.owned(pid, owner)
            entry = next((entry for entry in project['files'] if entry['path'] == path), None)
            if entry is None:
                raise ServiceError('File does not exist.', 404)
            if not entry['text']:
                return {'path': path, 'binary': True, 'content': '', 'proposal': None}
            raw = self.store.content(pid, path)
            content = raw.decode('utf-8-sig')
            proposal = project['proposals'].get(path)
            if (proposal and (not proposal.get('id')
                              or proposal.get('status') not in ('pending', 'unchanged', 'accepted', 'rejected')
                              or 'original' not in proposal or 'modified' not in proposal)):
                proposal = None
            # Snapshot the review state while locked. Accepted files already contain
            # modified text, so comparison must always use the saved original.
            proposal = dict(proposal) if proposal else None
            builtin = self.builtin_for_path(project, path)
            if proposal and builtin:
                # Older cached built-in runs may still contain regression data.
                # Never expose it through the built-in test-case workflow.
                proposal.pop('regression_test', None)
            template_hash = template_dirty = None
            if builtin:
                template, template_hash = template_snapshot(builtin['id'])
                template_dirty = digest(template) != digest(raw)
        lines = (diff_lines(proposal['original'], proposal['modified'])
                 if proposal and proposal['status'] in ('pending', 'accepted', 'rejected') else None)
        return {'path': path, 'binary': False, 'content': content, 'base_hash': digest(raw),
                'template_hash': template_hash, 'template_dirty': template_dirty,
                'proposal': proposal, 'diff': lines}

    def save_file(self, pid, owner, path, content, base_hash, template_hash=None):
        with self.store.lock:
            project = self.owned(pid, owner)
            self.require_completed_file(project, path)
            entry = next((item for item in project['files'] if item['path'] == path), None)
            if entry is None:
                raise ServiceError('File does not exist.', 404)
            if not entry['text']:
                raise ServiceError('Binary resource files do not support text editing.')
            if '\x00' in content:
                raise ServiceError('Source code cannot contain null bytes.')
            previous = self.store.content(pid, path)
            if digest(previous) != base_hash:
                raise ServiceError('File was updated by another action; preserve your edits and reload before saving.', 409)
            previous_text = previous.decode('utf-8-sig')
            newline = '\r\n' if '\r\n' in previous_text else ('\r' if '\r' in previous_text else '\n')
            normalized = content.replace('\r\n', '\n').replace('\r', '\n').replace('\n', newline)
            bom = b'\xef\xbb\xbf' if previous.startswith(b'\xef\xbb\xbf') else b''
            updated = bom + normalized.encode('utf-8')
            if len(updated) > MAX_FILE:
                raise ServiceError('Edited file exceeds 5 MB and cannot be saved.', 413)
            project_total = sum(item['size'] for item in project['files']) - entry['size'] + len(updated)
            if project_total > MAX_TOTAL:
                raise ServiceError('Project total would exceed 50 MB and cannot be saved.', 413)
            changed = updated != previous
            builtin = self.builtin_for_path(project, path)
            local_template = bool(builtin)
            if local_template and template_hash is None:
                raise ServiceError('Please reload the built-in template version before saving.', 409)
            if changed:
                entry['size'] = len(updated)
                project['findings'] = [item for item in project['findings'] if item['file'] != path]
                project['proposals'].pop(path, None)
                project.setdefault('file_plans', {}).pop(path, None)
                project.setdefault('file_results', {})[path] = {
                    'status': 'edited', 'message': 'Source manually edited; please re-run detection on this file.'}
                if project.get('job'):
                    project['job']['errors'] = [error for error in project['job'].get('errors', [])
                                                if error.get('file') != path]
                    if project['job'].get('status') in BUSY:
                        invalidated = set(project['job'].get('invalidated_paths', []))
                        invalidated.add(path)
                        project['job']['invalidated_paths'] = sorted(invalidated)
                    else:
                        remaining_failed = any(result.get('status') == 'failed' for other, result
                                               in project['file_results'].items() if other != path)
                        if (project['job'].get('status') in ('failed', 'partial') and
                                not project['job']['errors'] and not remaining_failed):
                            project['job']['status'] = 'completed'
                        project['job'].update(no_changes=False, reason='source_edited', edited_path=path,
                                              message='Source manually edited; cached detection results for this file were cleared.')
                if local_template:
                    builtin['placeholder'] = not mask_comments(normalized).strip()
            previous_template = None
            template_changed = False
            if local_template:
                previous_template, template_changed = save_template(
                    builtin['id'], updated, template_hash)
            try:
                if changed:
                    self.store.update_content(project, path, base_hash, updated)
            except Exception as error:
                if template_changed:
                    try:
                        restore_template(builtin['id'], previous_template, digest(updated))
                    except ServiceError:
                        pass
                if isinstance(error, ValueError):
                    raise ServiceError('File was updated by another action; preserve your edits and reload before saving.', 409) from None
                raise
            saved_file = {'path': path, 'changed': changed}
            if local_template:
                saved_file.update(local_template=True, template_changed=template_changed)
            return dict(public_project(project), saved_file=saved_file)

    def clear_result_cache(self, pid, owner, path=None):
        """Remove derived detection/adaptation state without changing file content."""
        with self.store.lock:
            project = self.owned(pid, owner)
            if path is None:
                self.require_idle(project)
                project['findings'] = []
                project['proposals'] = {}
                project['file_results'] = {}
                project['file_plans'] = {}
                project['plan'] = None
                project['job'] = {}
            else:
                self.require_completed_file(project, path)
                if not any(item['path'] == path for item in project['files']):
                    raise ServiceError('File does not exist.', 404)
                project['findings'] = [item for item in project['findings'] if item['file'] != path]
                project['proposals'].pop(path, None)
                project.setdefault('file_results', {}).pop(path, None)
                project.setdefault('file_plans', {}).pop(path, None)
                job = project.get('job') or {}
                if job.get('status') in BUSY:
                    invalidated = set(job.get('invalidated_paths', []))
                    invalidated.add(path)
                    job['invalidated_paths'] = sorted(invalidated)
                    job['errors'] = [error for error in job.get('errors', [])
                                     if error.get('file') != path]
                    self.store.save(project)
                    return public_project(project)
                remaining = [item for item in job.get('paths', []) if item != path]
                if remaining:
                    job['paths'] = remaining
                    job['total'] = len(remaining)
                    job['completed'] = min(job.get('completed', 0), len(remaining))
                    job['errors'] = [error for error in job.get('errors', [])
                                     if error.get('file') != path]
                    job['no_changes'] = bool(remaining) and all(
                        project['file_results'].get(item, {}).get('status') == 'no_changes'
                        for item in remaining)
                    old_accuracy = job.get('accuracy')
                    builtin_remaining = [item for item in remaining
                                         if self.builtin_for_path(project, item)]
                    if old_accuracy and builtin_remaining:
                        correct = sum(bool(project['file_results'].get(item, {})
                                           .get('reference_validation', {}).get('passed'))
                                      for item in builtin_remaining)
                        total = len(builtin_remaining)
                        job['accuracy'] = dict(
                            old_accuracy, correct=correct, incorrect=total - correct, total=total,
                            rate=correct / total, percentage=correct / total * 100,
                            target_percentage=80, target_reached=correct / total * 100 >= 80)
                    elif old_accuracy and old_accuracy.get('kind') == 'regression':
                        generated = [project.get('proposals', {}).get(item, {})
                                     for item in remaining]
                        generated = [proposal for proposal in generated if proposal.get('changed')]
                        if generated:
                            correct = sum(proposal.get('regression_test', {}).get('passed') is True
                                          for proposal in generated)
                            total = len(generated)
                            job['accuracy'] = dict(
                                old_accuracy, correct=correct, incorrect=total - correct, total=total,
                                rate=correct / total, percentage=correct / total * 100)
                        else:
                            job['accuracy'] = None
                    elif old_accuracy:
                        job['accuracy'] = None
                    job['message'] = 'Cleared cached results for the current file; other file results remain unchanged.'
                else:
                    project['job'] = {}
                    project['plan'] = None
            self.store.save(project)
            return public_project(project)

    def review(self, pid, owner, path, proposal_id, action):
        with self.store.lock:
            project = self.owned(pid, owner)
            self.require_completed_file(project, path)
            proposal = project['proposals'].get(path)
            if not proposal or proposal.get('id') != proposal_id or proposal.get('status') != 'pending':
                raise ServiceError('Proposal has already been reviewed or expired; refresh and retry.', 409)
            if action == 'accept':
                builtin = self.builtin_for_path(project, path)
                if builtin:
                    validation = proposal.get('reference_validation') or {}
                    if not validation.get('passed'):
                        raise ServiceError('Semantic equivalence check against the frozen reference failed; proposal cannot be accepted.', 409)
                else:
                    regression = proposal.get('regression_test') or {}
                    if not regression.get('passed'):
                        raise ServiceError('Pre/post-patch I/O regression test failed; proposal cannot be accepted.', 409)
                self.store.accept(project, path, proposal)
            elif action == 'reject':
                proposal['status'] = 'rejected'
                for item in project['findings']:
                    if item['file'] == path:
                        item['status'] = 'rejected'
                self.store.save(project)
            else:
                raise ServiceError('Invalid review action.')
            return public_project(project)

    def delete(self, pid, owner):
        with self.store.lock:
            self.require_idle(self.owned(pid, owner))
            self.store.delete(pid)
        return {'ok': True}

    def archive(self, pid, owner):
        with self.store.lock:
            self.require_idle(self.owned(pid, owner))
            files = self.store.all_files(pid)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
            for path, data in files:
                archive.writestr(path, data)
        return buffer.getvalue()

    def download_file(self, pid, path, owner):
        with self.store.lock:
            project = self.owned(pid, owner)
            if not any(entry['path'] == path for entry in project['files']):
                raise ServiceError('File does not exist.', 404)
            return self.store.content(pid, path)

    def report_xlsx(self, pid, owner):
        project = self.owned(pid, owner)
        builtin = bool(project.get('builtin_case'))
        common_headers = ['API', 'File', 'Target SDK', 'Line', 'Column', 'Status', 'Change Summary', 'Adaptation Advice']
        headers = common_headers + (
            ['Reference Judgment', 'Confidence', 'Semantic Analysis', 'Evaluation Dimensions',
             'Correct Samples', 'Total Built-in Samples', 'Optimization Accuracy', 'Accuracy Formula', 'Criterion']
            if builtin else
            ['Regression Test', 'Regression Passed', 'Matched Scenarios', 'Total Scenarios', 'Match Rate', 'Regression Formula'])
        status_names = {
            'candidate': 'Candidate', 'detected': 'Detected', 'pending': 'Pending Review',
            'accepted': 'Accepted', 'rejected': 'Rejected', 'no_changes': 'No Adaptation Needed',
            'test_failed': 'Reference Evaluation Failed' if builtin else 'Regression Test Failed',
            'edited': 'Edited',
        }
        rows = []
        finding_files = set()
        for item in project['findings']:
            path = item.get('file', '')
            finding_files.add(path)
            regression = project.get('proposals', {}).get(path, {}).get('regression_test', {})
            validation = (project.get('file_results', {}).get(path, {}).get('reference_validation')
                          or project.get('proposals', {}).get(path, {}).get('reference_validation', {}))
            accuracy = project.get('job', {}).get('accuracy') or {}
            common = [
                item.get('api', ''), path, f"API {item.get('level', '')}",
                item.get('line', ''), item.get('column', ''),
                status_names.get(item.get('status'), item.get('status', '')),
                item.get('title', ''), item.get('advice', '')]
            if builtin:
                extra = [
                    ('Correct' if validation.get('passed') else 'Incorrect') if validation else '',
                    validation.get('confidence', ''), validation.get('analysis', ''),
                    '\n'.join(f"{'PASS' if dimension.get('passed') else 'FAIL'}: {dimension.get('name', '')} - {dimension.get('evidence', '')}"
                              for dimension in validation.get('dimensions', [])),
                    accuracy.get('correct', ''), accuracy.get('total', ''),
                    (f"{accuracy['rate']:.2%}" if 'rate' in accuracy else ''),
                    accuracy.get('calculation', ''), accuracy.get('criterion', ''),
                ]
            else:
                extra = [regression.get('name', ''), regression.get('passed', ''),
                         regression.get('matched', ''), regression.get('total', ''),
                         (f"{regression['match_rate']:.2%}" if 'match_rate' in regression else ''),
                         regression.get('calculation', '')]
            rows.append(common + extra)
        for path, result in project.get('file_results', {}).items():
            if path in finding_files:
                continue
            plan = project.get('file_plans', {}).get(path) or project.get('plan') or {}
            no_changes = result.get('status') == 'no_changes'
            common = [
                ('No Incompatible Changes' if no_changes else 'No Finding or Patch Generated'), path,
                f"API {plan.get('source', '')} -> API {plan.get('target', '')}",
                '', '', status_names.get(result.get('status'), result.get('status', '')),
                ('No incompatible API usages detected; no adaptation required.' if no_changes else result.get('message', '')),
                ('No modification needed' if no_changes else 'See final judgment analysis'),
            ]
            if builtin:
                validation = result.get('reference_validation') or {}
                accuracy = project.get('job', {}).get('accuracy') or {}
                extra = [
                    ('Correct' if validation.get('passed') else 'Incorrect') if validation else '',
                    validation.get('confidence', ''), validation.get('analysis', ''),
                    '\n'.join(f"{'PASS' if dimension.get('passed') else 'FAIL'}: {dimension.get('name', '')} - {dimension.get('evidence', '')}"
                              for dimension in validation.get('dimensions', [])),
                    accuracy.get('correct', ''), accuracy.get('total', ''),
                    (f"{accuracy['rate']:.2%}" if 'rate' in accuracy else ''),
                    accuracy.get('calculation', ''), accuracy.get('criterion', ''),
                ]
            else:
                extra = [''] * (len(headers) - len(common_headers))
            rows.append(common + extra)
        return build_xlsx(headers, rows)

    def report(self, pid, owner):
        project = self.owned(pid, owner)
        buffer = io.StringIO(newline='')
        writer = csv.writer(buffer)
        builtin = bool(project.get('builtin_case'))
        common_fields = ['api', 'file', 'level', 'line', 'column', 'status', 'title', 'advice']
        fields = common_fields + (
            ['reference_judgment', 'reference_confidence', 'reference_analysis',
             'correct_samples', 'total_builtin_samples', 'optimization_accuracy',
             'accuracy_calculation', 'reference_criterion']
            if builtin else
            ['regression_test', 'regression_passed', 'matched_scenarios',
             'total_scenarios', 'match_rate', 'regression_calculation'])
        writer.writerow(fields)
        for item in project['findings']:
            regression = project.get('proposals', {}).get(item.get('file'), {}).get('regression_test', {})
            validation = (project.get('file_results', {}).get(item.get('file'), {}).get('reference_validation')
                          or project.get('proposals', {}).get(item.get('file'), {}).get('reference_validation', {}))
            accuracy = project.get('job', {}).get('accuracy') or {}
            row = dict(item)
            if builtin:
                row.update(
                    reference_judgment=(('correct' if validation.get('passed') else 'incorrect')
                                        if validation else ''),
                    reference_confidence=validation.get('confidence', ''),
                    reference_analysis=validation.get('analysis', ''),
                    correct_samples=accuracy.get('correct', ''),
                    total_builtin_samples=accuracy.get('total', ''),
                    optimization_accuracy=(f"{accuracy['rate']:.2%}" if 'rate' in accuracy else ''),
                    accuracy_calculation=accuracy.get('calculation', ''),
                    reference_criterion=accuracy.get('criterion', ''))
            else:
                row.update(
                    regression_test=regression.get('name', ''),
                    regression_passed=regression.get('passed', ''),
                    matched_scenarios=regression.get('matched', ''),
                    total_scenarios=regression.get('total', ''),
                    match_rate=(f"{regression['match_rate']:.2%}" if 'match_rate' in regression else ''),
                    regression_calculation=regression.get('calculation', ''))
            values = [str(row.get(field, '')) for field in fields]
            writer.writerow(["'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value for value in values])
        return buffer.getvalue().encode('utf-8-sig')
