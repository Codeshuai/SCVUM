"""Validate all names, even though uploaded paths are never used as disk paths."""
import re
from pathlib import PurePosixPath

from app.services.versions import SOURCE_EXTENSIONS

MAX_FILE = 5 * 1024 * 1024
MAX_TOTAL = 50 * 1024 * 1024
MAX_FILES = 1000
IGNORED = {'.git', '.svn', '.idea', '.hvigor', '.venv', 'node_modules', 'oh_modules', 'build', '__pycache__'}
TEXT_EXTENSIONS = SOURCE_EXTENSIONS | {'.json', '.json5', '.yaml', '.yml', '.md', '.txt', '.xml', '.html', '.css', '.svg', '.toml', '.properties'}


def safe_name(name):
    normalized = name.replace('\\', '/')
    parts = normalized.split('/')
    if (not normalized or len(normalized) > 500 or len(parts) > 30 or
            any(part in ('', '.', '..') or part.endswith((' ', '.')) for part in parts) or
            re.search(r'[\x00-\x1f<>:"|?*]', normalized)):
        raise ValueError('Unsafe file path: ' + name[:100])
    if any(re.fullmatch(r'(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', part) for part in parts):
        raise ValueError('File name contains a reserved system identifier.')
    return normalized


def excluded(path):
    parts = PurePosixPath(path).parts
    name = parts[-1].lower()
    return (any(p.lower() in IGNORED for p in parts) or name.startswith('.env') or
            name in ('local.properties', 'id_rsa', 'id_ed25519') or
            PurePosixPath(name).suffix in ('.pem', '.key', '.p12', '.pfx', '.keystore', '.cer'))


def prepare_files(entries):
    files, manifest, ignored, seen, total = [], [], 0, set(), 0
    for raw_name, data in entries:
        name = safe_name(raw_name)
        if excluded(name):
            ignored += 1
            continue
        if name.casefold() in seen:
            raise ValueError('Duplicate file path: ' + name)
        seen.add(name.casefold())
        if len(data) > MAX_FILE:
            raise ValueError(f'{name} exceeds the 5 MB per-file limit.')
        total += len(data)
        if total > MAX_TOTAL or len(files) >= MAX_FILES:
            raise ValueError('A project may contain at most 1,000 files and 50 MB in total.')
        suffix = PurePosixPath(name).suffix.lower()
        text = suffix in TEXT_EXTENSIONS
        if text:
            try:
                decoded = data.decode('utf-8-sig')
                text = '\x00' not in decoded
            except UnicodeDecodeError:
                text = False
        source = suffix in SOURCE_EXTENSIONS
        if source and not text:
            raise ValueError(f'{name} is not UTF-8 encoded source code. Please convert its encoding before uploading.')
        files.append((name, data))
        manifest.append({'path': name, 'size': len(data), 'text': text, 'source': source})
    if not any(item['source'] for item in manifest):
        raise ValueError('No supported source files found (.ets, .ts, .js, .cpp, .c, .h, etc.).')
    for name in seen:
        parts = name.split('/')
        if any('/'.join(parts[:index]) in seen for index in range(1, len(parts))):
            raise ValueError('Conflicting file and directory paths prevent safe export.')
    return files, sorted(manifest, key=lambda item: item['path']), ignored
