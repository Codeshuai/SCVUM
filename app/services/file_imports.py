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
        raise ValueError('不安全的文件路径：' + name[:100])
    if any(re.fullmatch(r'(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', part) for part in parts):
        raise ValueError('文件名包含系统保留名称。')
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
            raise ValueError('重复文件路径：' + name)
        seen.add(name.casefold())
        if len(data) > MAX_FILE:
            raise ValueError(f'{name} 超过单文件 5 MB 限制。')
        total += len(data)
        if total > MAX_TOTAL or len(files) >= MAX_FILES:
            raise ValueError('项目最多 1000 个文件，总大小不超过 50 MB。')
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
            raise ValueError(f'{name} 不是 UTF-8 源码，请转换编码后上传。')
        files.append((name, data))
        manifest.append({'path': name, 'size': len(data), 'text': text, 'source': source})
    if not any(item['source'] for item in manifest):
        raise ValueError('未找到可检测源码；支持 .ets、.ts、.js、.cpp、.c、.h 等文件。')
    for name in seen:
        parts = name.split('/')
        if any('/'.join(parts[:index]) in seen for index in range(1, len(parts))):
            raise ValueError('文件与文件夹路径冲突，无法安全导出。')
    return files, sorted(manifest, key=lambda item: item['path']), ignored
