"""Frozen owner-approved v23 budget and tariffs; never model-controlled."""
import copy
import json

VERSION = 'gate-a-stage-plan-v23'
PLUS = 'qwen3.7-plus-2026-05-26'
MAX = 'qwen3.8-max-0902'
AUTHORIZATION = {
    'url': 'https://github.com/yuhong-zhang202/ADA/issues/30#issuecomment-6372143497',
    'body_sha256': '03ae2bb27f99b37f6caace4287f1a6b333d430c41b929d3de5903ae43a29a172',
}
TARIFFS = {
    PLUS: {'input_price_micros_per_million': 2000000,
           'output_price_micros_per_million': 8000000},
    MAX: {'input_price_micros_per_million': 12000000,
          'output_price_micros_per_million': 36000000},
}
BASELINE = {'runs': 25, 'calls': 276, 'occupied_cost_micros': 8743742}
WINDOWS = {'plus_validation': 2000000, 'continuation': 9000000,
           'final_repair': 11256258}


def upgrade_plan(previous):
    """Exactly one additive amendment from v21/v22; no runtime auto-extension."""
    plan = copy.deepcopy(previous)
    plan.update(version=VERSION, budget_cny='20.00', max_runs=28,
                max_proposals_per_run=29, price_checked_date='2026-10-23',
                reservation_policy='v23_window_caps',
                model_tariffs=copy.deepcopy(TARIFFS),
                budget_baseline=copy.deepcopy(BASELINE),
                window_incremental_cost_caps=copy.deepcopy(WINDOWS),
                boundary='CNY 20 cumulative including historical unknown reservations; '
                         'three additional runs and 64 requests; no production qualification.')
    for scope, limit in plan['limits'].items():
        calls = 340 if scope == 'stage' else 32
        limit.update(calls=calls, input_tokens=calls*61440,
                     output_tokens=calls*8202, cost_micros=20000000 if scope == 'stage' else 11256258)
    # This diagnostic is deliberately the most expensive approved model.
    plan['max_reservation_per_call_micros'] = 1032552
    plan['all_call_reservations_micros'] = 340*1032552
    return plan


def normalize(value):
    return json.loads(json.dumps(value, sort_keys=True))


def expected_config(model_id):
    if model_id not in TARIFFS:
        raise ValueError('model_not_authorized')
    return {
        'version': VERSION, 'provider': 'openai_compatible', 'model_id': model_id,
        'endpoint': 'https://ws-izkra8ywxhtnx7ig.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions',
        'credential_ref': 'env:DASHSCOPE_API_KEY', 'data_rule': 'readiness_projection_v1',
        'timeout_seconds': 180, 'max_input_bytes': 60000, 'max_input_tokens': 61440,
        'max_output_tokens': 8192, 'temperature': 0.6, 'retry_limit': 0,
        **TARIFFS[model_id],
        'provider_parameters': [['enable_thinking', True], ['preserve_thinking', False],
                                ['thinking_budget', 2048], ['seed', 1729]],
    }


def validate_config(config):
    if not isinstance(config, dict) or normalize(config) != expected_config(config.get('model_id')):
        raise ValueError('run_model_config_not_authorized')


def reserved_cost(config):
    return (61440*config['input_price_micros_per_million'] +
            8202*config['output_price_micros_per_million']) // 1000000
