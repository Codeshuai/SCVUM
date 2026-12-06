"""Compatibility intervals supported by the bundled knowledge base."""
CHANGE_LEVELS = (12, 13, 14, 15, 18, 20)
SOURCE_EXTENSIONS = {'.ets', '.ts', '.js', '.cpp', '.cc', '.c', '.h', '.hpp'}


def adaptation_plan(source, target):
    if type(source) is not int or not 1 <= source <= 20:
        raise ValueError('原始 SDK 版本必须为 API 1–20。')
    if type(target) is not int or not 12 <= target <= 20:
        raise ValueError('目标 SDK 版本必须为 API 12–20。')
    if target <= source:
        raise ValueError('目标版本必须高于原始版本。')
    levels = [level for level in CHANGE_LEVELS if source < level <= target]
    effective = max(level for level in CHANGE_LEVELS if level <= target)
    return {'source': source, 'target': target, 'effective_target': effective,
            'levels': levels, 'needed': bool(levels),
            'message': ('将依次检查 ' + ' → '.join(f'API {v}' for v in levels))
            if levels else '该版本区间没有 API 变更，无需适配。'}
