"""Bounded execution-time source parameter locations, without repair authority.

Only the already authorized normal source is read. Diagnostics identify original
input positions, never source rows, candidate field domains or replacement values.
The actual tool still performs all original checks after this precheck succeeds.
"""
from ada.adapters.contract_repair import pointer

MAX_ERRORS = 32
MAX_POINTER_BYTES = 256
TOOLS = frozenset(('inspect_source', 'profile_source', 'test_relationship'))


class SourceReferenceError(ValueError):
    def __init__(self, records):
        super().__init__('source_parameter_references_invalid')
        self.reference_errors = records


class SourceAccessReferenceError(PermissionError):
    def __init__(self, records):
        super().__init__('source_reference_access_denied')
        self.reference_errors = records


def check_source_parameters(source, tool, parameters):
    """Raise safe structured failures; no source/tool/model side effects."""
    if tool not in TOOLS:
        raise ValueError('source_reference_tool_unsupported')
    source.check_unchanged()
    records = []
    overflow = False

    def error(code, path):
        nonlocal overflow
        # Paths can contain provider-supplied filter keys. Bound them before
        # persistence or projection; a bounded failure is never a partial PASS.
        location = pointer(path)
        bounded = len(location.encode('utf-8')) > MAX_POINTER_BYTES
        if bounded:
            location = pointer(path[:2])
        record = {'code': code, 'pointer': location}
        if bounded:
            record['path_bounded'] = True
        if len(records) < MAX_ERRORS - 1:
            records.append(record)
        else:
            overflow = True

    def read(field):
        identifier = parameters[field]
        if not isinstance(identifier, str):
            error('source_identifier_type', ('parameters', field))
            raise SourceReferenceError(records)
        try:
            data = source.read(identifier)
        except PermissionError:
            # A catalog miss has an explicit input location and retains the
            # original ACCESS_BLOCKED behavior. A known source's revoked access
            # (or another backend permission failure) propagates unchanged.
            ids = getattr(source, 'ids', None)
            if isinstance(ids, (set, frozenset)) and identifier not in ids:
                error('source_identifier_not_authorized', ('parameters', field))
                raise SourceAccessReferenceError(records) from None
            raise
        if not isinstance(data, dict) or not isinstance(data.get('rows'), list):
            error('source_rows_contract', ('parameters', field))
            return None
        rows = data['rows']
        if any(not isinstance(row, dict) for row in rows):
            error('source_rows_contract', ('parameters', field))
            return None
        return rows

    def keys(name, rows, source_field):
        values = parameters[name]
        path = ('parameters', name)
        if not isinstance(values, list):
            error('source_keys_type', path)
            return
        if not values:
            error('source_keys_empty', path)
        if rows is None:
            return
        if not rows:
            error('source_rows_empty_for_keys', ('parameters', source_field))
            return
        for index, value in enumerate(values):
            if not isinstance(value, str):
                error('source_key_type', path + (index,))
            elif any(value not in row for row in rows):
                error('source_key_not_present', path + (index,))

    rows = read('source')
    if tool == 'inspect_source':
        where = parameters['where']
        if not isinstance(where, dict):
            error('source_filter_type', ('parameters', 'where'))
        else:
            if len(where) > 3:
                error('source_filter_count', ('parameters', 'where'))
            if rows is not None:
                # Empty inspection with where={} is an existing legal way to
                # learn that a table is empty. Do not invent a stricter contract.
                for field in where:
                    if not isinstance(field, str):
                        error('source_filter_field_type', ('parameters', 'where'))
                    # The tool admits fields from the first row, then evaluates
                    # filters with normal short-circuit semantics. A later row
                    # lacking a skipped field need not make the query invalid.
                    elif not rows or field not in rows[0]:
                        error('source_filter_field_not_present', ('parameters', 'where', field))
    elif tool == 'profile_source':
        keys('keys', rows, 'source')
    else:
        target_rows = read('target')
        keys('keys', rows, 'source')
        keys('target_keys', target_rows, 'target')
        left, right = parameters['keys'], parameters['target_keys']
        if isinstance(left, list) and isinstance(right, list) and len(left) != len(right):
            error('source_join_key_count_mismatch', ('parameters', 'target_keys'))
    if overflow:
        records.append({'code': 'source_reference_errors_bounded', 'pointer': '/parameters'})
    if records:
        raise SourceReferenceError(records)
