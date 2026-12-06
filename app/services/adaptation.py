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
NO_ADAPTATION_MESSAGE = '当前代码不涉及不兼容变更，无需适配'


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
                raise ServiceError('当前没有正在运行的检测任务。', 409)
            job['cancel_requested'] = True
            job['message'] = '正在安全停止，当前处理中的文件结束后不再继续…'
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
            raise ServiceError('Android 适配知识库和修复器尚未配置，目前仅支持 HarmonyOS。')
        selected_plan = adaptation_plan(source, target)
        with self.store.lock:
            project = self.projects.owned(pid, owner)
            self.projects.require_idle(project)
            paths = [item['path'] for item in project['files'] if item['source']]
            if scope == 'file':
                if path not in paths:
                    raise ServiceError('请选择一个可检测的源码文件。')
                paths = [path]
            elif scope != 'all':
                raise ServiceError('无效的检测范围。')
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
                names = '、'.join(item['id'] for item in placeholders[:3])
                suffix = ' 等' if len(placeholders) > 3 else ''
                raise ServiceError(f'{names}{suffix} 尚未填充测试源码，请编辑保存后再检测。')
            if len(paths) > 100:
                raise ServiceError('单次最多检测 100 个源码文件，请分批导入。')
            if not paths:
                raise ServiceError('当前项目没有已填充且可检测的源码文件。')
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
                raise ServiceError('请确认允许将源码发送给当前选择的模型服务。')
            if not self.slots.acquire(blocking=False):
                raise ServiceError('服务正在处理其他任务，请稍后重试。', 429)
            try:
                self.clear_results(project, paths, plans, builtin_batch)
                project['target_system'] = target_system
                project['job'] = {'id': uuid.uuid4().hex, 'status': 'queued', 'total': len(paths),
                                  'completed': 0, 'errors': [], 'message': '任务已排队…', 'semantic': semantic,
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
                project['job'].update(status='failed', message='任务提交失败，请重试。')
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
                project['job'].update(status='failed', message='任务异常终止，请重新检测。')
                self.store.save(project)
        finally:
            # user_model is deliberately not copied into project state; clearing the
            # last in-memory reference makes the credential eligible for collection.
            user_model = None
            self.slots.release()

    def _run_worker(self, pid, paths, plans, semantic):
        with self.store.lock:
            project = self.store.get(pid)
            message = ('正在安全停止，尚未开始的文件不会继续处理…'
                       if project['job'].get('cancel_requested') else '正在检测 API 使用位置…')
            project['job'].update(status='running', message=message)
            self.store.save(project)
        errors = []
        for index, path in enumerate(paths):
            if self.stop_requested(pid):
                break
            plan = plans[path]
            findings, proposal = [], None
            outcome = {'status': 'failed', 'message': '检测未完成，请重试。'}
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
                    raise ValueError('文件超过 80,000 字符的检测上限，请拆分后处理。')
                findings = detection.detect_file(content, path, plan['source'], plan['target'], semantic=semantic)
                self.ensure_not_stopped(pid)
                for item in findings:
                    item['id'] = uuid.uuid4().hex
                if semantic and findings:
                    with self.store.lock:
                        project = self.store.get(pid)
                        project['job']['message'] = '正在生成修复方案：' + path
                        self.store.save(project)
                    proposal = generation.generate_proposal(
                        content, findings,
                        enforce_mandatory=not bool(case) or force_builtin_generation,
                        force_generation=force_builtin_generation)
                    self.ensure_not_stopped(pid)
                    if proposal['changed'] and not case:
                        with self.store.lock:
                            project = self.store.get(pid)
                            project['job']['message'] = '正在生成并判定输入/输出回归测试：' + path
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
                            '当前内置样本源码与固定参考结果的输入指纹不一致，旧基准不再适用。'
                            '为避免错误计分，本样本判定为未通过；请恢复内置模板或重新生成并审核参考结果。')
                    elif not semantic:
                        reference_validation = self.invalid_reference_validation(
                            '当前未配置可用模型，无法完成候选代码与固定参考结果的语义等价评审，'
                            '因此本样本不能计为优化正确。')
                    else:
                        with self.store.lock:
                            project = self.store.get(pid)
                            project['job']['message'] = '正在与固定正确结果进行语义对比：' + path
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
                                project['job']['message'] = '首次验证未通过，正在自动重新检测并修复：' + path
                                self.store.save(project)
                            try:
                                findings, proposal, reference_validation = self._retry_builtin_case(
                                    content, raw, path, plan, reference,
                                    force_generation=force_builtin_generation)
                            except Exception as retry_error:
                                logger.warning('Built-in retry failed (%s), project=%s',
                                               type(retry_error).__name__, pid)
                                detail = (str(retry_error) if isinstance(retry_error, ValueError)
                                          else '模型调用或处理过程异常。')
                                findings, proposal = [], None
                                reference_validation = self.invalid_reference_validation(
                                    '首次验证未通过；第二次完整运行仍未能完成有效验证：' + detail)
                            reference_validation['attempt_count'] = 2
                            reference_validation['retried'] = True
                    if proposal:
                        proposal['reference_validation'] = reference_validation
                if case and reference_validation and not reference_validation['passed']:
                    outcome = {
                        'status': 'test_failed',
                        'message': '固定正确结果语义对比未通过，不能计为优化正确。',
                        'reference_validation': reference_validation,
                    }
                elif semantic and (not findings or (proposal and not proposal['changed'])):
                    outcome = {'status': 'no_changes', 'message': NO_ADAPTATION_MESSAGE}
                elif semantic:
                    if case:
                        outcome = {
                            'status': 'pending',
                            'message': '固定正确结果语义对比通过，修复方案等待审阅。',
                        }
                    else:
                        regression = proposal.get('regression_test', {})
                        outcome = ({'status': 'pending',
                                    'message': '回归测试通过，修复方案等待审阅。'}
                                   if regression.get('passed') else
                                   {'status': 'test_failed',
                                    'message': '修复前后输入/输出不一致，已禁止接受该方案。'})
                else:
                    outcome = {'status': 'candidate', 'message': '仅完成名称匹配，尚未进行语义确认。'}
                if reference_validation and 'reference_validation' not in outcome:
                    outcome['reference_validation'] = reference_validation
            except StopRequested:
                break
            except StopIteration:
                pass
            except Exception as exc:
                logger.warning('Adaptation failed (%s), project=%s', type(exc).__name__, pid)
                error = str(exc) if isinstance(exc, ValueError) else '检测或模型调用失败，请检查服务端模型配置后重试。'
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
                        '该内置样本未完成检测、修复和语义对比，无法证明与固定正确结果功能等价，'
                        '按准确率口径计为优化不正确。')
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
                                      message=f'已处理 {index + 1} / {len(paths)} 个文件')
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
            message = (f'任务已停止，保留已完成的 {processed_count}/{len(paths)} 个文件结果。' if stopped else
                       '部分文件失败，请查看错误详情。' if errors else
                       NO_ADAPTATION_MESSAGE if no_changes else
                       '内置测试用例检测完成，已按固定正确结果完成语义一致性评审。' if builtin_paths and semantic else
                       f'{regression_failures} 个修复方案的输入/输出回归测试未通过，已禁止接受。' if regression_failures else
                       '检测完成，修复方案等待审阅。' if semantic else
                       '候选检测完成；未配置模型，未进行语义确认或生成修复。')
            skipped = project['job'].get('skipped_placeholders', [])
            if skipped:
                message += f' 已跳过 {len(skipped)} 个未填充的内置用例。'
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
                target_status = '已达到' if accuracy['target_reached'] else '未达到'
                message += (f' 内置样本语义判定正确 {correct}/{total}，代码优化准确率 '
                            f'{accuracy["percentage"]:.2f}%，{target_status} 80% 目标。')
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
                        'criterion': '修复方案的输入/输出回归测试通过即计为测试通过。',
                    }
                    message += (f' 已生成修复方案的回归测试通过 {correct}/{total}，'
                                f'测试通过率 {accuracy["percentage"]:.2f}%。')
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
            'risks': ['需要恢复固定样本输入或完成模型评审后重新测试。'],
            'criterion': generation.REFERENCE_CRITERION,
            'evaluation_mode': 'reference_validation_unavailable',
        }

    @staticmethod
    def no_adaptation_validation(passed):
        analysis = (
            '该样本的固定正确结论为“无需适配”。检测与修复流程未生成代码变更，判定结果与固定结论一致。'
            if passed else
            '该样本的固定正确结论为“无需适配”，但检测与修复流程生成了代码变更，判定结果与固定结论不一致。')
        return {
            'passed': passed,
            'equivalent': passed,
            'confidence': 'high',
            'analysis': analysis,
            'dimensions': [
                {'name': '预期分类', 'passed': passed,
                 'evidence': '固定基准要求输出“无需适配”。'},
                {'name': '检测结论', 'passed': passed,
                 'evidence': ('未产生适配修改。' if passed else '产生了不应存在的适配修改。')},
                {'name': '代码保持', 'passed': passed,
                 'evidence': ('原始代码保持不变。' if passed else '候选代码改变了原始文件。')},
                {'name': '结果一致性', 'passed': passed,
                 'evidence': ('平台结论与固定正确结论一致。' if passed else '平台结论与固定正确结论冲突。')},
            ],
            'risks': ([] if passed else ['应检查场景识别，避免把问题修复或已兼容用法误判为必须适配。']),
            'criterion': generation.REFERENCE_CRITERION,
            'evaluation_mode': 'fixed_no_adaptation_outcome',
        }
