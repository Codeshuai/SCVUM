"""Server-only LLM adapter; importing it never makes a network request."""
import json
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar


USER_MODEL_ENDPOINTS = {
    'deepseek': 'https://api.deepseek.com',
    'glm': 'https://open.bigmodel.cn/api/paas/v4',
    'kimi': 'https://api.moonshot.cn/v1',
}
USER_MODELS = {
    'deepseek': ('deepseek-v4-flash', 'deepseek-v4-pro'),
    'glm': ('glm-5.2', 'glm-5.3'),
    'kimi': ('kimi-k3', 'kimi-k2.7-code'),
}
_request_model = ContextVar('apipilot_request_model', default=None)


def _json_mode_unsupported(error):
    message = str(error).lower()
    return 'response_format' in message and any(
        marker in message for marker in ('unsupported', 'not support', 'invalid', 'unknown', 'unrecognized'))


def get_api_key():
    """Resolve server-side LLM API key strictly from environment variables."""
    for env_name in ('AMOVE_LLM_API_KEY', 'SCVUM_LLM_API_KEY', 'APIPILOT_LLM_API_KEY', 'DEEPSEEK_API_KEY', 'OPENAI_API_KEY'):
        value = os.environ.get(env_name, '').strip()
        if value:
            return value
    return ''


def is_configured(user_model=None):
    return bool((user_model or {}).get('api_key', '').strip() or get_api_key())


def validate_user_model(config):
    if not config:
        return None
    provider = config.get('provider')
    model = config.get('model')
    api_key = config.get('api_key', '').strip()
    if provider not in USER_MODELS or model not in USER_MODELS[provider]:
        raise ValueError('Selected model does not match the specified provider.')
    if not api_key or len(api_key) > 512 or any(char in api_key for char in '\r\n\x00'):
        raise ValueError('Please enter a valid model API key.')
    return {'provider': provider, 'model': model, 'api_key': api_key,
            'base_url': USER_MODEL_ENDPOINTS[provider]}


@contextmanager
def use_user_model(config):
    """Keep a per-job credential in memory only for the duration of model calls."""
    token = _request_model.set(validate_user_model(config))
    try:
        yield
    finally:
        _request_model.reset(token)


def call_llm(system_prompt, user_input):
    override = _request_model.get()
    api_key = override['api_key'] if override else get_api_key()
    if not api_key:
        raise RuntimeError(
            'No model API key detected. Configure AMOVE_LLM_API_KEY / SCVUM_LLM_API_KEY / APIPILOT_LLM_API_KEY / DEEPSEEK_API_KEY '
            'in environment variables or .env, or enter a session API key under "Model Service Settings" in the top-right corner.'
        )
    from openai import OpenAI
    with OpenAI(api_key=api_key,
                base_url=(override['base_url'] if override else
                          os.environ.get('APIPILOT_LLM_BASE_URL', 'https://api.deepseek.com')),
                timeout=float(os.environ.get('APIPILOT_LLM_TIMEOUT', '120')), max_retries=1) as client:
        request = {
            'model': (override['model'] if override else
                      os.environ.get('APIPILOT_LLM_MODEL', 'deepseek-v4-flash')),
            'messages': [{'role': 'system', 'content': system_prompt},
                         {'role': 'user', 'content': str(user_input)}],
            'max_tokens': int(os.environ.get('APIPILOT_LLM_MAX_TOKENS', '8192')),
            # Compatibility generation and evaluation are benchmark-like tasks;
            # deterministic sampling substantially reduces run-to-run drift.
            'temperature': float(os.environ.get('APIPILOT_LLM_TEMPERATURE', '0')),
            'stream': False,
        }
        if os.environ.get('APIPILOT_LLM_JSON_MODE', '1').strip() not in {'0', 'false', 'False'}:
            request['response_format'] = {'type': 'json_object'}
        try:
            response = client.chat.completions.create(**request)
        except Exception as error:
            if 'response_format' not in request or not _json_mode_unsupported(error):
                raise
            request.pop('response_format')
            response = client.chat.completions.create(**request)
    choice = response.choices[0]
    if choice.finish_reason != 'stop' or not choice.message.content:
        raise ValueError('Model output terminated prematurely and was rejected; the original file was not modified.')
    return choice.message.content


def parse_json(text):
    fenced = re.search(r'```(?:json)?\s*([\s\S]*?)```', text)
    value = json.loads(fenced.group(1) if fenced else text)
    if not isinstance(value, dict):
        raise ValueError('Model response must be a JSON object.')
    return value
