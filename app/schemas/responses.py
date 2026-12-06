"""Compact project projections; source text is fetched through the file API."""


def public_project(project):
    result = dict(project)
    result['proposals'] = {}
    builtin_paths = {case.get('path') for case in (project.get('builtin_case') or {}).get('cases', [])}
    for path, proposal in project['proposals'].items():
        if (not isinstance(proposal, dict) or not proposal.get('id')
                or proposal.get('status') not in ('pending', 'unchanged', 'accepted', 'rejected')):
            continue
        compact = {key: value for key, value in proposal.items() if key not in ('original', 'modified')}
        if path in builtin_paths:
            compact.pop('regression_test', None)
        regression = compact.get('regression_test')
        if regression:
            compact['regression_test'] = {
                key: value for key, value in regression.items() if key not in ('test_code', 'cases')}
        result['proposals'][path] = compact
    return result
