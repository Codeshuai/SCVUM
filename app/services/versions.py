"""Compatibility intervals supported by the bundled knowledge base."""
CHANGE_LEVELS = (12, 13, 14, 15, 18, 20)
SOURCE_EXTENSIONS = {'.ets', '.ts', '.js', '.cpp', '.cc', '.c', '.h', '.hpp'}


def adaptation_plan(source, target):
    if type(source) is not int or not 1 <= source <= 20:
        raise ValueError('Source SDK version must be between API 1 and API 20.')
    if type(target) is not int or not 12 <= target <= 20:
        raise ValueError('Target SDK version must be between API 12 and API 20.')
    if target <= source:
        raise ValueError('Target SDK version must be higher than source SDK version.')
    levels = [level for level in CHANGE_LEVELS if source < level <= target]
    effective = max(level for level in CHANGE_LEVELS if level <= target)
    return {'source': source, 'target': target, 'effective_target': effective,
            'levels': levels, 'needed': bool(levels),
            'message': ('Checking sequentially: ' + ' -> '.join(f'API {v}' for v in levels))
            if levels else 'No incompatible API changes in this version range; no adaptation required.'}
