import hashlib
import json
import os
import sys
import time
from pathlib import Path
from urllib import request
from urllib.error import HTTPError, URLError

ROOT = Path('/Users/yuhongzhang/Desktop/ADA/.workspaces/ada-development')
sys.path.insert(0, str(ROOT))
from eval.issue10_run import S00_SYSTEM, S00_USER, S00_TOOL, parse_json_reply

OUT = ROOT / 'eval/results/cloud_s00_qwen37_20261011.json'
MODEL = 'qwen3.7-plus'
MAX_OUTPUT = 384
PRICE_INPUT = 2.0
PRICE_OUTPUT = 8.0
SCHEMA = {
    'type': 'object',
    'properties': {
        'source': {'type': 'string', 'enum': ['synthetic_orders']},
        'fields': {'type': 'array', 'items': {'type': 'string', 'enum': ['customer_id', 'order_id']}},
        'evidence_ids': {'type': 'array', 'items': {'type': 'string', 'enum': ['S1']}},
        'recommendation': {'type': 'string', 'enum': ['READ_ONLY_INSPECTION']},
    },
    'required': ['source', 'fields', 'evidence_ids', 'recommendation'],
    'additionalProperties': False,
}

receipt = {
    'date': '2026-10-11', 'kind': 'cloud_s00_minimal_tool_roundtrip',
    'base_commit': '138e6999269303ca95df65b8730d227e48fa8729',
    'model_id': MODEL, 'source': 'synthetic_orders', 'request_limit': 2,
    'request_count': 0, 'max_completion_tokens_per_request': MAX_OUTPUT,
    'tool_choice': 'auto', 'enable_thinking': True,
    'response_format_final': 'json_schema_strict',
    'estimated_price_cny_per_million': {'input': PRICE_INPUT, 'output': PRICE_OUTPUT},
    'requests': [], 'status': 'NOT_STARTED', 'error_category': None,
}

def save():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open('x', encoding='utf-8') as f:
        json.dump(receipt, f, ensure_ascii=False, indent=2)
        f.write('\n')

def call(payload):
    if receipt['request_count'] >= 2:
        raise RuntimeError('REQUEST_LIMIT')
    encoded = json.dumps(payload, separators=(',', ':')).encode()
    if len(encoded) > 20000:
        raise RuntimeError('INPUT_BUDGET_UNCONFIRMED')
    worst_case_cny = (len(encoded) * PRICE_INPUT + MAX_OUTPUT * PRICE_OUTPUT) / 1_000_000
    used_cny = sum(x.get('cost_estimate_cny', 0) for x in receipt['requests'])
    if used_cny + worst_case_cny >= 1:
        raise RuntimeError('COST_BUDGET')
    key = os.environ.get('DASHSCOPE_API_KEY')
    base = os.environ.get('DASHSCOPE_BASE_URL', '').rstrip('/')
    if not key or not base.startswith('https://') or not base.endswith('/compatible-mode/v1'):
        raise RuntimeError('CONFIG_UNCONFIRMED')
    req = request.Request(base + '/chat/completions', encoded,
        {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'}, method='POST')
    receipt['request_count'] += 1
    meta = {'request_number': receipt['request_count'], 'response_sha256': None,
            'finish_reason': None, 'usage': None, 'thinking_present': None,
            'thinking_chars': None, 'tool_call_count': None, 'cost_estimate_cny': 0}
    receipt['requests'].append(meta)
    started = time.monotonic()
    try:
        with request.urlopen(req, timeout=60) as response:
            raw = response.read()
            meta['http_status'] = response.status
    except HTTPError as exc:
        meta['http_status'] = exc.code
        meta['response_sha256'] = hashlib.sha256(exc.read()).hexdigest()
        raise RuntimeError('HTTP_ERROR') from None
    except (URLError, TimeoutError):
        raise RuntimeError('TRANSPORT_ERROR') from None
    meta['latency_s'] = round(time.monotonic() - started, 3)
    meta['response_sha256'] = hashlib.sha256(raw).hexdigest()
    try:
        data = json.loads(raw)
        if data.get('model') != MODEL:
            raise RuntimeError('MODEL_ID_MISMATCH')
        choices = data.get('choices')
        if not isinstance(choices, list) or len(choices) != 1:
            raise RuntimeError('CHOICE_COUNT')
        choice = choices[0]
        message = choice['message']
        usage = data.get('usage') or {}
        meta['finish_reason'] = choice.get('finish_reason')
        meta['usage'] = {k: usage.get(k) for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')}
        details = usage.get('completion_tokens_details') or {}
        meta['reasoning_tokens'] = details.get('reasoning_tokens')
        reasoning = message.get('reasoning_content')
        meta['thinking_present'] = isinstance(reasoning, str) and bool(reasoning)
        meta['thinking_chars'] = len(reasoning) if isinstance(reasoning, str) else None
        meta['tool_call_count'] = len(message.get('tool_calls') or [])
        p, c = usage.get('prompt_tokens'), usage.get('completion_tokens')
        if type(p) is not int or type(c) is not int or p < 0 or c < 0:
            raise RuntimeError('USAGE_UNCONFIRMED')
        meta['cost_estimate_cny'] = round((p * PRICE_INPUT + c * PRICE_OUTPUT) / 1_000_000, 6)
        if c > MAX_OUTPUT + 10:
            raise RuntimeError('OUTPUT_BUDGET')
        if choice.get('finish_reason') == 'length':
            raise RuntimeError('TRUNCATED')
        return data, message
    except (ValueError, TypeError, KeyError):
        raise RuntimeError('RESPONSE_PARSE') from None

try:
    messages = [{'role': 'system', 'content': S00_SYSTEM}, {'role': 'user', 'content': S00_USER}]
    first, first_message = call({
        'model': MODEL, 'messages': messages, 'tools': [S00_TOOL],
        'tool_choice': 'auto', 'enable_thinking': True,
        'max_completion_tokens': MAX_OUTPUT, 'stream': False,
    })
    if receipt['requests'][0]['finish_reason'] != 'tool_calls':
        raise RuntimeError('TOOL_FINISH_REASON')
    if first_message.get('content') not in (None, ''):
        raise RuntimeError('TOOL_WITH_CONTENT')
    calls = first_message.get('tool_calls') or []
    if len(calls) != 1 or calls[0].get('type') != 'function' or calls[0].get('function', {}).get('name') != 'inspect_schema':
        raise RuntimeError('TOOL_NOT_ALLOWLISTED')
    try:
        args = json.loads(calls[0]['function']['arguments'])
    except (ValueError, TypeError, KeyError):
        raise RuntimeError('TOOL_ARGUMENT_PARSE') from None
    if args != {'source': 'synthetic_orders'} or not isinstance(calls[0].get('id'), str) or not calls[0]['id']:
        raise RuntimeError('TOOL_ARGUMENTS')
    receipt['tool_arguments_valid'] = True
    tool_result = {'source': 'synthetic_orders', 'fields': ['customer_id', 'order_id'],
                   'evidence_id': 'S1', 'read_only': True}
    receipt['synthetic_tool_returned'] = True
    # The next request carries only this synthetic result; reasoning content is not replayed.
    assistant = {'role': 'assistant', 'content': first_message.get('content'), 'tool_calls': calls}
    messages.extend([assistant, {'role': 'tool', 'tool_call_id': calls[0]['id'],
                                'content': json.dumps(tool_result, separators=(',', ':'))}])
    second, second_message = call({
        'model': MODEL, 'messages': messages, 'enable_thinking': True,
        'max_completion_tokens': MAX_OUTPUT, 'stream': False,
        'response_format': {'type': 'json_schema', 'json_schema': {
            'name': 'ada_s00_final', 'strict': True, 'schema': SCHEMA}},
    })
    if receipt['requests'][1]['finish_reason'] != 'stop':
        raise RuntimeError('FINAL_FINISH_REASON')
    try:
        value = parse_json_reply(second)
    except (ValueError, TypeError, KeyError):
        raise RuntimeError('FINAL_PARSE') from None
    if (set(value) != {'source', 'fields', 'evidence_ids', 'recommendation'}
            or value['source'] != 'synthetic_orders'
            or value['fields'] != ['customer_id', 'order_id']
            or value['evidence_ids'] != ['S1']
            or value['recommendation'] != 'READ_ONLY_INSPECTION'):
        raise RuntimeError('FINAL_CONTRACT')
    receipt['final_validation'] = {'source': True, 'fields': True,
        'evidence_ids': True, 'read_only_recommendation': True,
        'no_final_tool_calls': 'tool_calls' not in second_message}
    receipt['status'] = 'PASS'
except RuntimeError as exc:
    receipt['status'] = 'FAIL' if receipt['request_count'] else 'BLOCKED'
    receipt['error_category'] = str(exc)
except Exception:
    receipt['status'] = 'FAIL' if receipt['request_count'] else 'BLOCKED'
    receipt['error_category'] = 'UNEXPECTED_ERROR'

receipt['cost_estimate_cny'] = round(sum(x['cost_estimate_cny'] for x in receipt['requests']), 6)
save()
print(json.dumps({'status': receipt['status'], 'error_category': receipt['error_category'],
                  'request_count': receipt['request_count'], 'receipt': str(OUT)}))
