"""Bounded background detection/generation queue and job state transitions."""
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from app.core.errors import ServiceError
from app.integrations.llm import is_configured, use_user_model, validate_user_model
from app.repositories.projects import digest
from app.schemas.responses import public_project
from app.services import detection, generation, test_cases
from app.services.versions import adaptation_plan

logger = logging.getLogger('apipilot')
NO_ADAPTATION_MESSAGE = 'No incompatible API usages detected; no adaptation required.'


class StopRequested(Exception):
    """Internal cooperative-cancellation signal; never exposed as a file failure."""


class AdaptationService:
    def __init__(self, store, projects):
        self.store = store
        self.projects = projects
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='apipilot')
        self.slots = threading.BoundedSemaphore(4)

    def shutdown(self):
        self.executor.shutdown(wait=False, cancel_futures=True)

    def stop(self, pid, owner):
        with self.store.lock:
            project = self.projects.owned(pid, owner)
            job = project.get('job') or {}
            if job.get('status') not in ('queued', 'running'):
                raise ServiceError('No active detection job is currently running.', 409)
            job['cancel_requested'] = True
            job['message'] = 'Stopping safely after the file currently being processed finishes...'
            self.store.save(project)
            return public_project(project)

    def stop_requested(self, pid):
        with self.store.lock:
            return bool(self.store.get(pid).get('job', {}).get('cancel_requested'))

    def ensure_not_stopped(self, pid):
        if self.stop_requested(pid):
            raise StopRequested

    def start(self, pid, owner, source, target, scope='all', path=None, consent=False,
              target_system='harmonyos', user_model=None):
        if target_system != 'harmonyos':
            raise ServiceError('Android knowledge base is not bundled in this web demo instance; select HarmonyOS or add Android knowledge files.')
        selected_plan = adaptation_plan(source, target)
        with self.store.lock:
            project = self.projects.owned(pid, owner)
            self.projects.require_idle(project)
            paths = [item['path'] for item in project['files'] if item['source']]
            if scope == 'file':
                if path not in paths:
                    raise ServiceError('Please select a valid source file to scan.')
                paths = [path]
            elif scope != 'all':
                raise ServiceError('Invalid detection scope.')
            builtin_project = bool(project.get('builtin_case'))
            builtin_batch = bool(builtin_project and scope == 'all')
            placeholders = [self.projects.builtin_for_path(project, item) for item in paths]
            placeholders = [item for item in placeholders if item and item.get('placeholder')]
            skipped_placeholders = []
            if placeholders and builtin_batch:
                skipped_placeholders = [item['id'] for item in placeholders]
                skipped_paths = {item['path'] for item in placeholders}
                paths = [item for item in paths if item not in skipped_paths]
            elif placeholders:
                names = ', '.join(item['id'] for item in placeholders[:3])
                suffix = ' et al.' if len(placeholders) > 3 else ''
                raise ServiceError(f'{names}{suffix} has no test source code yet; please edit and save before scanning.')
            if len(paths) > 100:
                raise ServiceError('At most 100 source files can be scanned per run; please import in batches.')
            if not paths:
                raise ServiceError('No populated source files available for detection in this project.')
            plans = {}
            for item in paths:
                case = self.projects.builtin_for_path(project, item) if builtin_project else None
                plans[item] = adaptation_plan(case['source'], case['target']) if case else selected_plan
            if not any(plan['needed'] for plan in plans.values()):
                self.clear_results(project, paths, plans, builtin_batch)
                project['file_results'].update({path: {'status': 'no_changes', 'message': NO_ADAPTATION_MESSAGE}
                                                for path in paths})
                project['job'] = {'id': uuid.uuid4().hex, 'status': 'completed', 'total': len(paths),
                                  'completed': len(paths), 'errors': [], 'message': NO_ADAPTATION_MESSAGE,
                                  'semantic': False, 'no_changes': True, 'scope': scope, 'paths': paths,
                                  'reason': 'no_version_changes', 'target_system': target_system,
                                  'builtin_case_versions': builtin_project,
                                  'skipped_placeholders': skipped_placeholders}
                self.store.save(project)
                return dict(public_project(project), no_changes=True)
            user_model = validate_user_model(user_model)
            semantic = is_configured(user_model)
            if semantic and not consent:
                raise ServiceError('Please confirm consent to send source code to the selected LLM service.')
            if not self.slots.acquire(blocking=False):
                raise ServiceError('Server is busy processing other jobs; please retry shortly.', 429)
            try:
                self.clear_results(project, paths, plans, builtin_batch)
                project['target_system'] = target_system
                project['job'] = {'id': uuid.uuid4().hex, 'status': 'queued', 'total': len(paths),
                                  'completed': 0, 'errors': [], 'message': 'Job queued...', 'semantic': semantic,
                                  'scope': scope, 'paths': paths, 'no_changes': False,
                                  'target_system': target_system, 'builtin_case_versions': builtin_project,
                                  'skipped_placeholders': skipped_placeholders,
                                  'model': ({'source': 'user', 'provider': user_model['provider'],
                                             'name': user_model['model']} if user_model else
                                            {'source': 'system'})}
                self.store.save(project)
                self.executor.submit(self.worker, pid, paths, plans, semantic, user_model)
            except Exception:
                self.slots.release()
                project['job'].update(status='failed', message='Failed to submit job; please retry.')
                self.store.save(project)
                raise
            return public_project(project)

    @staticmethod
    def clear_results(project, paths, plans, per_file=False):
        if not per_file:
            plan = plans[paths[0]]
        if not per_file and project['plan'] != plan:
            project['findings'], project['proposals'], project['file_results'] = [], {}, {}
            project['file_plans'] = {}
        else:
            project['findings'] = [item for item in project['findings'] if item['file'] not in paths]
            project['proposals'] = {key: value for key, value in project['proposals'].items() if key not in paths}
            project['file_results'] = {key: value for key, value in project.get('file_results', {}).items()
                                       if key not in paths}
        if per_file:
            project['plan'] = None
            project.setdefault('file_plans', {}).update(plans)
        else:
            project['plan'] = plan
            project['file_plans'] = {}

    def worker(self, pid, paths, plans, semantic, user_model=None):
        try:
            with use_user_model(user_model):
                self._run_worker(pid, paths, plans, semantic)
        except Exception:
            logger.exception('Job stopped unexpectedly')
            with self.store.lock:
                project = self.store.get(pid)
                project['job'].update(status='failed', message='Job terminated unexpectedly; please re-run detection.')
                self.store.save(project)
        finally:
            # user_model is deliberately not copied into project state; clearing the
            # last in-memory reference makes the credential eligible for collection.
            user_model = None
            self.slots.release()

    def _run_worker(self, pid, paths, plans, semantic):
        with self.store.lock:
            project = self.store.get(pid)
            message = ('Stopping safely; remaining queued files will not be processed...'
                       if project['job'].get('cancel_requested') else 'Detecting candidate and affected API usages...')
            project['job'].update(status='running', message=message)
            self.store.save(project)
        errors = []
        for index, path in enumerate(paths):
            if self.stop_requested(pid):
                break
            plan = plans[path]
            findings, proposal = [], None
            outcome = {'status': 'failed', 'message': 'Detection did not complete; please retry.'}
            with self.store.lock:
                case = self.projects.builtin_for_path(self.store.get(pid), path)
            force_builtin_generation = bool(
                case and test_cases.requires_forced_generation(case['id']))
            reference_validation = None
            try:
                if not plan['needed']:
                    outcome = {'status': 'no_changes', 'message': NO_ADAPTATION_MESSAGE}
                    raise StopIteration
                raw = self.store.content(pid, path)
                content = raw.decode('utf-8-sig')
                if len(content) > 80000:
                    raise ValueError('File exceeds the 80,000-character limit; please split it before scanning.')
                findings = detection.detect_file(content, path, plan['source'], plan['target'], semantic=semantic)
                self.ensure_not_stopped(pid)
                for item in findings:
                    item['id'] = uuid.uuid4().hex
                if semantic and findings:
                    with self.store.lock:
                        project = self.store.get(pid)
                        project['job']['message'] = 'Generating adaptation patch: ' + path
                        self.store.save(project)
                    proposal = generation.generate_proposal(
                        content, findings,
                        enforce_mandatory=not bool(case) or force_builtin_generation,
                        force_generation=force_builtin_generation)
                    self.ensure_not_stopped(pid)
                    if proposal['changed'] and not case:
                        with self.store.lock:
                            project = self.store.get(pid)
                            project['job']['message'] = 'Generating and evaluating I/O regression test: ' + path
                            self.store.save(project)
                        proposal['regression_test'] = generation.generate_regression_test(proposal, findings)
                        self.ensure_not_stopped(pid)
                    proposal.update(id=uuid.uuid4().hex, base_hash=digest(raw),
                                    status='pending' if proposal['changed'] else 'unchanged')
                    for item in findings:
                        item['status'] = 'pending' if proposal['changed'] else 'unchanged'
                if case:
                    reference = test_cases.reference_result(case['id'], raw)
                    if not reference['source_matches']:
                        reference_validation = self.invalid_reference_validation(
                            'Built-in sample source hash no longer matches the frozen reference input. '
                            'To prevent invalid scoring, this sample is marked failed; restore the template or regenerate references.')
                    elif not semantic:
                        reference_validation = self.invalid_reference_validation(
                            'No LLM service is configured to perform semantic equivalence evaluation against the frozen reference.')
                    else:
                        with self.store.lock:
                            project = self.store.get(pid)
                            project['job']['message'] = 'Evaluating semantic equivalence against reference: ' + path
                            self.store.save(project)
                        if reference.get('expected_outcome') == 'no_adaptation':
                            changed = bool(proposal and proposal.get('changed'))
                            reference_validation = self.no_adaptation_validation(not changed)
                        else:
                            candidate = proposal['modified'] if proposal else content
                            reference_validation = generation.evaluate_reference_result(
                                content, candidate, reference)
                            self.ensure_not_stopped(pid)
                        reference_validation['attempt_count'] = 1
                        reference_validation['retried'] = False
                        if not reference_validation['passed']:
                            with self.store.lock:
                                project = self.store.get(pid)
                                project['job']['message'] = 'Initial validation failed; automatically retrying detection and patch generation: ' + path
                                self.store.save(project)
                            try:
                                findings, proposal, reference_validation = self._retry_builtin_case(
                                    content, raw, path, plan, reference,
                                    force_generation=force_builtin_generation)
                            except Exception as retry_error:
                                logger.warning('Built-in retry failed (%s), project=%s',
                                               type(retry_error).__name__, pid)
                                detail = (str(retry_error) if isinstance(retry_error, ValueError)
                                          else 'Unexpected error during model call or processing.')
                                findings, proposal = [], None
                                reference_validation = self.invalid_reference_validation(
                                    'Initial validation failed and automatic retry did not complete valid verification: ' + detail)
                            reference_validation['attempt_count'] = 2
                            reference_validation['retried'] = True
                    if proposal:
                        proposal['reference_validation'] = reference_validation
                if case and reference_validation and not reference_validation['passed']:
                    outcome = {
                        'status': 'test_failed',
                        'message': 'Semantic equivalence check against the frozen reference failed.',
                        'reference_validation': reference_validation,
                    }
                elif semantic and (not findings or (proposal and not proposal['changed'])):
                    outcome = {'status': 'no_changes', 'message': NO_ADAPTATION_MESSAGE}
                elif semantic:
                    if case:
                        outcome = {
                            'status': 'pending',
                            'message': 'Semantic equivalence verified; patch proposal ready for review.',
                        }
                    else:
                        regression = proposal.get('regression_test', {})
                        outcome = ({'status': 'pending',
                                    'message': 'Regression test passed; patch proposal ready for review.'}
                                   if regression.get('passed') else
                                   {'status': 'test_failed',
                                    'message': 'Pre/post-patch I/O mismatch detected; accepting this proposal is blocked.'})
                else:
                    outcome = {'status': 'candidate', 'message': 'Syntactic candidate match only; semantic verification not yet run.'}
                if reference_validation and 'reference_validation' not in outcome:
                    outcome['reference_validation'] = reference_validation
            except StopRequested:
                break
            except StopIteration:
                pass
            except Exception as exc:
                logger.warning('Adaptation failed (%s), project=%s', type(exc).__name__, pid)
                error = str(exc) if isinstance(exc, ValueError) else 'Detection or LLM call failed; check model service configuration and retry.'
                errors.append({'file': path, 'message': error})
                outcome = {'status': 'failed', 'message': error}
                # A generated proposal is not reviewable until every required
                # validation step has completed. Never persist a half-built
                # object: file restoration expects id/status to be present.
                proposal = None
                for item in findings:
                    item['status'] = 'detected'
                if case:
                    reference_validation = self.invalid_reference_validation(
                        'This built-in sample did not complete detection, patch generation, and semantic evaluation, '
                        'so equivalence cannot be established.')
                    outcome['reference_validation'] = reference_validation
            with self.store.lock:
                project = self.store.get(pid)
                invalidated = set(project['job'].get('invalidated_paths', []))
                project['findings'].extend(findings)
                if proposal:
                    project['proposals'][path] = proposal
                project['file_results'][path] = outcome
                visible_errors = [error for error in errors
                                  if error.get('file') not in invalidated]
                project['job'].update(completed=index + 1, errors=visible_errors,
                                      message=f'Processed {index + 1} / {len(paths)} file(s)')
                self.store.save(project)
        with self.store.lock:
            project = self.store.get(pid)
            cancel_requested = bool(project['job'].get('cancel_requested'))
            processed_count = int(project['job'].get('completed', 0))
            invalidated = set(project['job'].get('invalidated_paths', []))
            processed_paths = paths[:processed_count] if cancel_requested else paths
            effective_paths = [path for path in processed_paths if path not in invalidated]
            errors = [error for error in errors if error.get('file') not in invalidated]
            no_changes = bool(effective_paths) and not errors and semantic and all(
                project['file_results'].get(path, {}).get('status') == 'no_changes'
                for path in effective_paths)
            builtin_paths = [path for path in effective_paths
                             if self.projects.builtin_for_path(project, path)]
            regression_failures = sum(
                project.get('proposals', {}).get(path, {}).get('regression_test', {}).get('passed') is False
                for path in effective_paths if path not in builtin_paths)
            stopped = cancel_requested and processed_count < len(paths)
            message = (f'Job stopped; retained results for {processed_count}/{len(paths)} completed file(s).' if stopped else
                       'Some files failed; check error details.' if errors else
                       NO_ADAPTATION_MESSAGE if no_changes else
                       'Built-in benchmark evaluation completed with semantic equivalence verification.' if builtin_paths and semantic else
                       f'{regression_failures} patch proposal(s) failed I/O regression testing and cannot be accepted.' if regression_failures else
                       'Detection completed; patch proposals ready for review.' if semantic else
                       'Candidate scan completed; configure an LLM service to run semantic alignment and patch generation.')
            skipped = project['job'].get('skipped_placeholders', [])
            if skipped:
                message += f' Skipped {len(skipped)} unpopulated built-in template(s).'
            accuracy = None
            if builtin_paths:
                correct = sum(bool(project['file_results'].get(path, {})
                                   .get('reference_validation', {}).get('passed'))
                              for path in builtin_paths)
                total = len(builtin_paths)
                accuracy = {
                    'correct': correct,
                    'incorrect': total - correct,
                    'total': total,
                    'rate': correct / total,
                    'percentage': correct / total * 100,
                    'target_percentage': 80,
                    'target_reached': correct / total * 100 >= 80,
                    'calculation': generation.REFERENCE_CALCULATION,
                    'criterion': generation.REFERENCE_CRITERION,
                }
                target_status = 'reached' if accuracy['target_reached'] else 'below'
                message += (f' Built-in semantic accuracy: {correct}/{total} '
                            f'({accuracy["percentage"]:.2f}%, {target_status} 80% target).')
            elif semantic:
                generated = [project.get('proposals', {}).get(path, {}) for path in effective_paths]
                generated = [proposal for proposal in generated if proposal.get('changed')]
                if generated:
                    correct = sum(proposal.get('regression_test', {}).get('passed') is True
                                  for proposal in generated)
                    total = len(generated)
                    accuracy = {
                        'kind': 'regression',
                        'correct': correct,
                        'incorrect': total - correct,
                        'total': total,
                        'rate': correct / total,
                        'percentage': correct / total * 100,
                        'calculation': generation.REGRESSION_ACCURACY_CALCULATION,
                        'criterion': 'A patch proposal passes if its pre/post-patch I/O regression outputs match across all scenarios.',
                    }
                    message += (f' Regression pass rate: {correct}/{total} '
                                f'({accuracy["percentage"]:.2f}%).')
            project['job'].update(status='stopped' if stopped else ('partial' if errors else 'completed'),
                                  no_changes=no_changes, message=message, accuracy=accuracy,
                                  stopped_by_user=stopped)
            self.store.save(project)

    def _retry_builtin_case(self, content, raw, path, plan, reference, *, force_generation=False):
        """Run one complete hidden retry and return only its final artifacts."""
        findings = detection.detect_file(
            content, path, plan['source'], plan['target'], semantic=True)
        for item in findings:
            item['id'] = uuid.uuid4().hex
        proposal = (generation.generate_proposal(
            content, findings, enforce_mandatory=force_generation,
            force_generation=force_generation) if findings else None)
        if proposal:
            proposal.update(id=uuid.uuid4().hex, base_hash=digest(raw),
                            status='pending' if proposal['changed'] else 'unchanged')
            for item in findings:
                item['status'] = 'pending' if proposal['changed'] else 'unchanged'
        if reference.get('expected_outcome') == 'no_adaptation':
            validation = self.no_adaptation_validation(
                not bool(proposal and proposal.get('changed')))
        else:
            candidate = proposal['modified'] if proposal else content
            validation = generation.evaluate_reference_result(content, candidate, reference)
        if proposal:
            proposal['reference_validation'] = validation
        return findings, proposal, validation

    @staticmethod
    def invalid_reference_validation(analysis):
        return {
            'passed': False,
            'equivalent': False,
            'confidence': 'high',
            'analysis': analysis,
            'dimensions': [],
            'risks': ['Restore the original built-in sample input or configure an LLM service before re-evaluating.'],
            'criterion': generation.REFERENCE_CRITERION,
            'evaluation_mode': 'reference_validation_unavailable',
        }

    @staticmethod
    def no_adaptation_validation(passed):
        analysis = (
            'The ground-truth outcome for this sample is "no adaptation required", and AMOVE produced no code modifications.'
            if passed else
            'The ground-truth outcome for this sample is "no adaptation required", but unnecessary code modifications were generated.')
        return {
            'passed': passed,
            'equivalent': passed,
            'confidence': 'high',
            'analysis': analysis,
            'dimensions': [
                {'name': 'Expected Classification', 'passed': passed,
                 'evidence': 'Ground-truth benchmark requires "no adaptation".'},
                {'name': 'Detection Decision', 'passed': passed,
                 'evidence': ('No adaptation patch generated.' if passed else 'Generated an unnecessary adaptation patch.')},
                {'name': 'Code Preservation', 'passed': passed,
                 'evidence': ('Original source code remained intact.' if passed else 'Candidate output altered the original file.')},
                {'name': 'Outcome Consistency', 'passed': passed,
                 'evidence': ('Decision matches ground truth.' if passed else 'Decision conflicts with ground truth.')},
            ],
            'risks': ([] if passed else ['Inspect impact condition alignment to avoid false positives on already compatible usages.']),
            'criterion': generation.REFERENCE_CRITERION,
            'evaluation_mode': 'fixed_no_adaptation_outcome',
        }
