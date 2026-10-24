"""Bounded two-arm capacity preflight; never sends a model request."""
from dataclasses import replace
from scripts.plus_comparison_preflight import configuration as old_configuration, probe
from ada.state.delivery_comparison_budget import VERSION



def configuration(seed=1729, *, live=False):
    return replace(old_configuration(seed), version=VERSION, max_input_bytes=98304,
        max_input_tokens=100000,
        credential_ref='env:DASHSCOPE_API_KEY' if live else 'env:ADA_OFFLINE_SENTINEL_NEVER_LOADED')


def probes(environment, historical):
    cfg = configuration()
    return [probe(environment, arm, count=count, historical=history, model_config=cfg)
        for history, count in ((None,8),(historical,8),(None,16),(None,20)) for arm in ('B','C')]
