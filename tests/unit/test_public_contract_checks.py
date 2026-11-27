"""Public structural diagnostics use neutral contracts, never evaluation keys."""
import copy
import json
from types import SimpleNamespace

import pytest

from ada.adapters.contract_repair import (
    CLAIM_KEY, ContractError, claim_once, prepare_plan, validate_replacement,
)
from ada.adapters.public_contract_checks import diagnose
from ada.adapters.thin_contract import expand, prepare
from ada.domain.contracts import Action
from ada.state import relation_reasoning as workflow
from tests.unit.test_relation_contract_consistency import vectors
from tests.unit.test_thin_contract import ordinary


def object_schema(**properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties),
            'additionalProperties': False}


def test_batch_reference_and_mechanical_error_can_be_fixed_in_one_candidate():
    schema = object_schema(
        source_ids={'type': 'array', 'items': {'enum': ['PUBLIC-A', 'PUBLIC-B']}, 'minItems': 1},
        information={'type': 'array', 'items': {'type': 'string', 'minLength': 1}, 'minItems': 1},
        description={'type': 'string', 'minLength': 1})
    original = {'source_ids': ['BAD'], 'information': 'Preserve this exact business text.', 'description': 'Same'}
    calls = []
    def host(value):
        calls.append(value)
        return []
    report = diagnose(original, schema, host_validate=host)
    assert report.total_errors == 2 and calls == []
    assert report.skipped_checks == ('complete_host_validation:public_contract_errors',)
    assert {(error.target.path, error.target.mode) for error in report.errors} == {
        (('source_ids', 0), 'reference'), (('information',), 'wrap_singleton')}
    plan = prepare_plan(run_id='run', parent_request_id='run:ada:1', parent_status='SETTLED',
                        parent_raw=json.dumps(original), snapshot_sha256='a' * 64, report=report)
    corrected = dict(original, source_ids=['PUBLIC-B'], information=[original['information']])
    result = validate_replacement(plan, json.dumps(corrected), claim=claim_once({}, plan)[CLAIM_KEY],
                                  current_snapshot_sha256='a' * 64,
                                  full_validate=lambda value: diagnose(value, schema, host_validate=host))
    assert result == corrected and calls == [corrected]


@pytest.mark.parametrize('field', ['tool', 'decision', 'description', 'id', 'coverage', 'criticality', 'field'])
def test_business_choices_and_definition_identity_cannot_become_reference_repairs(field):
    schema = object_schema(**{field: {'enum': ['OPTION-A', 'OPTION-B']}})
    report = diagnose({field: 'BAD'}, schema)
    assert report.total_errors == 1 and report.errors[0].target is None


@pytest.mark.parametrize('field', ['source_ids', 'clause_refs', 'operation_ids', 'dependencies', 'evidence_ids'])
def test_explicit_reference_list_enum_exposes_the_full_unranked_domain(field):
    schema = object_schema(**{field: {'type': 'array', 'items': {'enum': ['A', 'B', 'C']}}})
    report = diagnose({field: ['unknown']}, schema)
    assert report.errors[0].target.values == ('A', 'B', 'C')


@pytest.mark.parametrize('field', ['requirement_id', 'item_id', 'issue_id'])
def test_explicit_reference_leaf_enum_is_eligible(field):
    report = diagnose({field: 'unknown'}, object_schema(**{field: {'enum': ['A', 'B']}}))
    assert report.errors[0].target.path == (field,)
    assert report.errors[0].target.mode == 'reference'


@pytest.mark.parametrize('value', [-1, 20, True, 'bad', None])
def test_generic_index_range_is_not_a_complete_pointer_domain(value):
    schema = object_schema(index={'type': 'integer', 'minimum': 0, 'maximum': 19})
    report = diagnose({'index': value}, schema)
    assert report.total_errors and all(error.target is None for error in report.errors)


def test_untyped_reference_string_without_public_enum_has_no_guessed_domain():
    report = diagnose({'requirement_id': 42}, object_schema(requirement_id={'type': 'string'}))
    assert report.total_errors == 1 and report.errors[0].target is None


def test_missing_definition_and_misspelled_key_never_get_invented_repairs():
    schema = object_schema(description={'type': 'string'}, information={'type': 'array', 'items': {'type': 'string'}})
    report = diagnose({'descriptino': 'original', 'information': []}, schema)
    assert {error.code for error in report.errors} == {'required_field_missing', 'unexpected_field'}
    assert all(error.target is None for error in report.errors)


def test_invalid_parent_reports_skipped_children_but_checks_other_branches():
    schema = object_schema(parent=object_schema(required_text={'type': 'string'}),
                           source_ids={'type': 'array', 'items': {'enum': ['A', 'B']}})
    report = diagnose({'parent': 'wrong type', 'source_ids': ['BAD']}, schema)
    assert report.total_errors == 2
    parent = next(error for error in report.errors if error.path == ('parent',))
    assert parent.dependent_checks_skipped and parent.target is None
    assert next(error for error in report.errors if error.path == ('source_ids', 0)).target is not None


def test_dynamic_tool_branch_is_selected_only_by_existing_tool_value():
    e, payload = ordinary()
    thin, _ = prepare(e, payload, request_id='neutral:1')
    schema = thin['response_format']['json_schema']['schema']
    wire = {'tool': 'inspect_source', 'parameters': {'source': 'neutral', 'where': {}},
            'reason': 'Inspect.', 'evidence_ids': ['E1']}
    assert not diagnose(wire, schema).errors
    del wire['parameters']['where']
    report = diagnose(wire, schema)
    assert any(error.path == ('parameters', 'where') and error.code == 'required_field_missing' for error in report.errors)
    wire['tool'] = 'UNKNOWN'
    report = diagnose(wire, schema)
    assert report.errors[0].code == 'ambiguous_schema_branch'
    assert all(error.target is None for error in report.errors)


def test_no_business_branch_is_selected_when_discriminators_are_ambiguous():
    schema = {'anyOf': [object_schema(kind={'enum': ['A']}, first={'type': 'string'}),
                        object_schema(kind={'enum': ['B']}, second={'type': 'integer'})]}
    report = diagnose({'kind': 'UNKNOWN'}, schema)
    assert report.total_errors == 1 and report.errors[0].code == 'ambiguous_schema_branch'
    assert report.errors[0].dependent_checks_skipped
    assert not diagnose({'kind': 'A', 'first': 'present'}, schema).errors


def test_conflicting_discriminators_do_not_choose_a_favorable_branch():
    schema = {'anyOf': [object_schema(kind={'enum': ['A']}, field={'enum': ['ONE']}),
                        object_schema(kind={'enum': ['B']}, field={'enum': ['TWO']})]}
    report = diagnose({'kind': 'A', 'field': 'TWO'}, schema)
    assert report.errors[0].code == 'ambiguous_schema_branch'


def test_anyof_with_multiple_valid_branches_remains_structurally_valid():
    schema = {'anyOf': [{'type': 'string'}, {'enum': ['A', 'B']}]}
    assert not diagnose('A', schema).errors


@pytest.mark.parametrize('keyword,value', [('pattern', '^x$'), ('allOf', [{}]), ('if', {}),
                                           ('$ref', '#/else'), ('format', 'date-time'), ('unknownFutureRule', True)])
def test_unknown_constraints_fail_closed_even_in_unused_branch(keyword, value):
    schema = {'anyOf': [{'type': 'string'}, {'type': 'integer', keyword: value}]}
    report = diagnose('normally-valid', schema)
    assert report.errors[0].code == 'unsupported_public_schema_or_json'
    assert report.errors[0].target is None


def test_all_supported_bounds_extra_fields_and_duplicates_are_collected():
    schema = object_schema(
        names={'type': 'array', 'items': {'type': 'string', 'minLength': 2}, 'maxItems': 1, 'uniqueItems': True},
        value={'type': 'number', 'minimum': 0, 'maximum': 1},
        required={'type': 'string', 'minLength': 1, 'maxLength': 3})
    report = diagnose({'names': ['a', 'a'], 'value': 2, 'required': 'longer', 'unexpected': True}, schema)
    assert report.total_errors == 7
    assert {'maxItems_violated', 'duplicate_array_item', 'minLength_violated',
            'maximum_violated', 'maxLength_violated', 'unexpected_field'} <= {error.code for error in report.errors}


def test_boolean_is_not_integer_and_enum_equality_does_not_confuse_true_with_one():
    assert diagnose(True, {'type': 'integer'}).total_errors == 1
    assert diagnose(True, {'enum': [1]}).total_errors == 1
    assert not diagnose(1.0, {'enum': [1]}).errors


def test_plain_whitespace_is_left_to_full_host_validator():
    schema = object_schema(description={'type': 'string', 'minLength': 1})
    value = {'description': '   '}
    assert not diagnose(value, schema).errors
    error = ContractError(('description',), 'blank_definition', 'Business definitions must not be blank.')
    report = diagnose(value, schema, host_validate=lambda value: [error])
    assert report.errors == (error,) and report.errors[0].target is None


def test_unknown_host_exception_is_not_parsed_or_exposed_as_business_feedback():
    def callback(value):
        raise ValueError('Private answer: invent business rule X.')
    report = diagnose({'valid': True}, object_schema(valid={'type': 'boolean'}), host_validate=callback)
    assert report.errors[0].code == 'unlocatable_host_validation_failure'
    assert 'invent' not in report.feedback_json and report.errors[0].target is None


def test_full_host_callback_receives_copy_and_must_return_diagnostics():
    original = {'description': 'original'}
    def callback(value):
        value['description'] = 'mutated'
        return []
    assert not diagnose(original, object_schema(description={'type': 'string'}), host_validate=callback).errors
    assert original == {'description': 'original'}
    report = diagnose(original, {}, host_validate=lambda value: {'accepted': True})
    assert report.errors[0].code == 'unlocatable_host_validation_failure'


@pytest.mark.parametrize('row', vectors(), ids=lambda row: row['name'])
def test_35_neutral_native_and_host_vectors_without_answer_specific_rules(row):
    envelope = workflow.context(SimpleNamespace(specification=row['specification']), row['state'])
    payload = {'messages': [{'role': 'system', 'content': 'Neutral public instructions.'}],
               'response_format': {'type': 'json_schema', 'json_schema': {'name': 'neutral', 'schema': row['schema']}}}
    thin, binding = prepare(envelope, payload, request_id='neutral:1')
    value = copy.deepcopy(row['action'])
    bound = json.loads(binding.fields_json)
    for key, expected in bound['action'].items():
        if value[key] == expected:
            value.pop(key)
    for key, expected in bound['parameters'].items():
        if value['parameters'][key] == expected:
            value['parameters'].pop(key)
    def complete_host(wire):
        action = Action.parse(json.loads(expand(json.dumps(wire), binding, envelope, request_id='neutral:1')))
        workflow.apply(copy.deepcopy(row['state']), action, row['specification'])
        return []
    report = diagnose(value, thin['response_format']['json_schema']['schema'], host_validate=complete_host)
    assert bool(report.errors) is not row['host_expected']
    if row['host_expected']:
        assert not report.skipped_checks


@pytest.mark.parametrize('wire', [{1: 'non-string-key'}, {'x': float('inf')}, {'x': ('tuple',)}])
def test_non_json_python_values_fail_closed(wire):
    assert diagnose(wire, {}).errors[0].code == 'unsupported_public_schema_or_json'
