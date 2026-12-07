"""Validated test templates; expectations never drive detection or generation."""
import hashlib
import json
import os
import re
import tempfile
import threading
from pathlib import Path
from stat import S_IMODE

from app.core.config import TEST_CASE_DIR
from app.core.errors import ServiceError
from app.services.detection import mask_comments
from app.services.file_imports import MAX_FILE, safe_name

_template_lock = threading.RLock()

# These benchmark scenes are expected to be classified as "no adaptation".
# Keep this server-side beside the frozen answers so the public case catalog
# remains free of labels that could leak into detection or generation prompts.
NO_ADAPTATION_CASE_IDS = {
    'ApiPilot-HOS-002', 'ApiPilot-HOS-005', 'ApiPilot-HOS-010', 'ApiPilot-HOS-013',
    'ApiPilot-HOS-014', 'ApiPilot-HOS-016',
}

# Temporary benchmark experiment: these cases keep a "no adaptation" reference
# while the generation stage is deliberately required to produce a repair.
FORCED_GENERATION_CASE_IDS = {
    'ApiPilot-HOS-002', 'ApiPilot-HOS-005', 'ApiPilot-HOS-010',
}


def requires_forced_generation(case_id):
    """Require a repair for adaptation benchmarks plus temporary forced cases."""
    return case_id not in NO_ADAPTATION_CASE_IDS or case_id in FORCED_GENERATION_CASE_IDS


def _digest(content):
    return hashlib.sha256(content).hexdigest()


def catalog():
    path = TEST_CASE_DIR / 'catalog.json'
    if not path.is_file():
        return []
    return json.loads(path.read_text(encoding='utf-8'))


def reference_catalog():
    """Load the frozen, model-generated benchmark answers for built-in cases."""
    bundled = Path(__file__).resolve().parent.parent / 'resources' / 'builtin_reference_results.json'
    # Containers use the immutable bundled copy so an older persistent template
    # volume cannot hide a newly shipped benchmark. Local development reads the
    # adjacent data file maintained by the regeneration command.
    path = bundled if bundled.is_file() else TEST_CASE_DIR / 'reference_results.json'
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as error:
        raise ServiceError('Built-in test case reference results are missing or corrupted.', 500) from error
    cases = document.get('cases')
    if document.get('schema_version') != 1 or not isinstance(cases, dict):
        raise ServiceError('Built-in test case reference results format is invalid.', 500)
    return document


def reference_result(case_id, content):
    """Return one reference and whether it still matches the frozen input."""
    reference = reference_catalog()['cases'].get(case_id)
    if not isinstance(reference, dict):
        raise ServiceError(f'{case_id} is missing frozen reference results.', 500)
    required = ('source_sha256', 'reference_code', 'reference_analysis')
    if any(not isinstance(reference.get(key), str) or not reference[key].strip() for key in required):
        raise ServiceError(f'{case_id} has incomplete frozen reference results.', 500)
    return dict(reference,
                expected_outcome=('no_adaptation' if case_id in NO_ADAPTATION_CASE_IDS
                                  else 'adaptation'),
                source_matches=_digest(content) == reference['source_sha256'])


def _case(case_id):
    if not re.fullmatch(r'ApiPilot-HOS-\d{3}', case_id):
        raise ServiceError('Built-in test case does not exist.', 404)
    entry = next((entry for entry in catalog() if entry['id'] == case_id), None)
    if entry is None:
        raise ServiceError('Built-in test case does not exist.', 404)
    safe_name(entry['filename'])
    path = TEST_CASE_DIR / (case_id + '.ets')
    if not path.is_file() or path.is_symlink():
        raise ServiceError('Built-in test case source file is missing.', 404)
    return entry, path


def _read(path):
    with path.open('rb') as stream:
        content = stream.read(MAX_FILE + 1)
    if len(content) > MAX_FILE:
        raise ServiceError('Built-in test case file exceeds 5 MB.', 413)
    try:
        code = content.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ServiceError('Built-in test cases must use UTF-8 encoding.') from None
    return code, content


def load_case(case_id):
    with _template_lock:
        entry, path = _case(case_id)
        code, content = _read(path)
    return dict(entry, placeholder=not mask_comments(code).strip()), content


def template_snapshot(case_id):
    """Return the current bytes and optimistic-lock token for one catalog file."""
    with _template_lock:
        _entry, path = _case(case_id)
        _code, content = _read(path)
        return content, _digest(content)


def save_template(case_id, content, expected_hash):
    """Atomically replace one exact catalog template after a version check."""
    if len(content) > MAX_FILE:
        raise ServiceError('Edited built-in test case exceeds 5 MB and cannot be saved.', 413)
    try:
        content.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ServiceError('Built-in test cases must use UTF-8 encoding.') from None
    with _template_lock:
        _entry, path = _case(case_id)
        _code, previous = _read(path)
        if _digest(previous) != expected_hash:
            raise ServiceError('Built-in template was modified by another session; copy your edits and reload before saving.', 409)
        if previous == content:
            return previous, False
        temporary = None
        try:
            descriptor, temporary = tempfile.mkstemp(
                prefix=f'.{path.name}.', suffix='.tmp', dir=path.parent)
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            # Do not replace a file changed into a link while the temporary file
            # was being written.
            if path.is_symlink() or not path.is_file():
                raise ServiceError('Built-in test case source file changed concurrently; please reload before saving.', 409)
            if _digest(_read(path)[1]) != expected_hash:
                raise ServiceError('Built-in template was modified by another session; copy your edits and reload before saving.', 409)
            os.chmod(temporary, S_IMODE(path.stat().st_mode))
            os.replace(temporary, path)
            temporary = None
        except ServiceError:
            raise
        except OSError as error:
            raise ServiceError('Built-in template directory is not writable; check server permissions.', 500) from error
        finally:
            if temporary:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass
        return previous, True


def restore_template(case_id, content, expected_hash):
    """Best-effort rollback used if the project database update cannot commit."""
    return save_template(case_id, content, expected_hash)
