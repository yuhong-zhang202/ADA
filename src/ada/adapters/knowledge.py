"""Small explicit corpus, no crawler, embeddings, arbitrary paths or model calls.

The host pins separate content and grants files. Any change invalidates the entire
session, including model-derived summaries: filtering only old snippets is unsafe.
Tool arguments can select document/section IDs, never files or permissions.
"""
import copy
import json
import re
import unicodedata
from datetime import date
from pathlib import Path

from ada.adapters.catalog import canonical, digest

KNOWLEDGE_TOOLS = {'search_knowledge', 'read_knowledge', 'read_knowledge_document', 'check_requirement_structure'}
KNOWLEDGE_PHASES = {'requirements', 'requirement_analysis', 'requirement_review', 'investigation', 'knowledge_preparation'}


def _load(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 262144:
        raise ValueError('knowledge_file_unavailable')
    try:
        value = json.loads(path.read_bytes())
    except (OSError, ValueError):
        raise ValueError('knowledge_file_unavailable') from None
    return value


def _identifier(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}', value)


class KnowledgeCatalog:
    """Explicitly provisioned material and independently provisioned access grants.

    Access scope is checked before scoring or returning metadata. Expired,
    conflicting and unconfirmed documents remain labelled observations if locally
    authorized; they never become confirmed applicable business rules.
    """

    def __init__(self, corpus, grants, *, role, enterprise, as_of, facts=None, search_mode="literal-v1"):
        self.corpus_path, self.grants_path = Path(corpus), Path(grants)
        self.bundle, self.grants = _load(corpus), _load(grants)
        self.role, self.enterprise, self.as_of = role, enterprise, date.fromisoformat(as_of)
        self.facts = copy.deepcopy(facts or {})
        if search_mode not in {"literal-v1", "lexical-v2", "lexical-v3"}:
            raise ValueError("knowledge_search_mode_invalid")
        self.search_mode = search_mode
        self._validate()
        self.version = digest(self.bundle)
        self.grants_version = digest(self.grants)
        self.documents = {d['id']: d for d in self.bundle['documents']}
        self.identity = digest({'corpus': self.version, 'grants': self.grants_version,
            'role': role, 'enterprise': enterprise, 'as_of': as_of, 'facts': self.facts,
            **({'search_mode': search_mode} if search_mode != 'literal-v1' else {})})

    def _validate(self):
        b, g = self.bundle, self.grants
        if (not isinstance(b, dict) or set(b) != {'version', 'documents'}
                or b['version'] != 'knowledge-corpus-v1' or not isinstance(b['documents'], list)
                or not 1 <= len(b['documents']) <= 64):
            raise ValueError('knowledge_corpus_contract')
        ids = set()
        for d in b['documents']:
            fields = {'id', 'title', 'kind', 'version', 'source', 'source_sha256', 'classification',
                'enterprise', 'roles', 'status', 'effective_from', 'effective_to',
                'applicability', 'conflicts_with', 'sections'}
            if (not isinstance(d, dict) or set(d) != fields or not _identifier(d['id'])
                    or d['id'] in ids or d['kind'] not in {'method', 'enterprise'}
                    or d['status'] not in {'design_convention', 'confirmed', 'unconfirmed', 'superseded'}
                    or d['classification'] not in {'project_method', 'synthetic', 'confirmed_business_document'}
                    or not isinstance(d['roles'], list) or not d['roles']
                    or any(not isinstance(x, str) or not x for x in d['roles'])
                    or not isinstance(d['applicability'], dict)
                    or any(not isinstance(k, str) or not isinstance(v, (str, bool, int)) for k, v in d['applicability'].items())
                    or not isinstance(d['conflicts_with'], list)
                    or any(not _identifier(x) for x in d['conflicts_with'])
                    or not isinstance(d['sections'], list) or not 1 <= len(d['sections']) <= 64):
                raise ValueError('knowledge_document_contract')
            if any(not isinstance(d[k], str) or not 1 <= len(d[k]) <= 500
                   for k in ('title', 'version', 'source', 'enterprise')):
                raise ValueError('knowledge_document_metadata')
            if not isinstance(d['source_sha256'], str) or not re.fullmatch('[0-9a-f]{64}', d['source_sha256']):
                raise ValueError('knowledge_source_hash')
            if d['kind'] == 'enterprise' and d['enterprise'] == '*':
                raise ValueError('knowledge_enterprise_scope_required')
            try:
                start = date.fromisoformat(d['effective_from']) if d['effective_from'] else None
                end = date.fromisoformat(d['effective_to']) if d['effective_to'] else None
                if start and end and start > end:
                    raise ValueError()
            except (ValueError, TypeError):
                raise ValueError('knowledge_effective_dates') from None
            section_ids = set()
            for s in d['sections']:
                if (not isinstance(s, dict) or set(s) != {'id', 'heading', 'text'}
                        or not _identifier(s['id']) or s['id'] in section_ids
                        or not isinstance(s['heading'], str) or not 1 <= len(s['heading']) <= 200
                        or not isinstance(s['text'], str) or not 1 <= len(s['text']) <= 16000):
                    raise ValueError('knowledge_section_contract')
                section_ids.add(s['id'])
            ids.add(d['id'])
        if (not isinstance(g, dict) or set(g) != {'version', 'documents'}
                or g['version'] != 'knowledge-grants-v1' or not isinstance(g['documents'], dict)
                or not set(g['documents']) <= ids):
            raise ValueError('knowledge_grants_contract')
        for grant in g['documents'].values():
            if (not isinstance(grant, dict) or set(grant) != {'local_roles', 'cloud_roles'}
                    or any(not isinstance(grant[k], list) or any(not isinstance(x, str) for x in grant[k])
                           for k in ('local_roles', 'cloud_roles'))
                    or not set(grant['cloud_roles']) <= set(grant['local_roles'])):
                raise ValueError('knowledge_grants_contract')

    def check_current(self):
        """No cached material or derived candidate may escape after revocation."""
        if (digest(_load(self.corpus_path)) != self.version
                or digest(_load(self.grants_path)) != self.grants_version
                or digest(self.bundle) != self.version or digest(self.grants) != self.grants_version
                or self.documents != {d['id']: d for d in self.bundle['documents']}):
            raise PermissionError('knowledge_session_changed')
        identity = digest({'corpus': self.version, 'grants': self.grants_version,
            'role': self.role, 'enterprise': self.enterprise, 'as_of': self.as_of.isoformat(), 'facts': self.facts,
            **({'search_mode': self.search_mode} if self.search_mode != 'literal-v1' else {})})
        if identity != self.identity:
            raise PermissionError('knowledge_session_changed')

    def _allowed(self, d, audience):
        if audience not in {'local', 'cloud'}:
            raise ValueError('knowledge_audience_invalid')
        grant = self.grants['documents'].get(d['id'], {})
        return (self.role in d['roles'] and d['enterprise'] in {'*', self.enterprise}
                and self.role in grant.get('local_roles', [])
                and (audience == 'local' or self.role in grant.get('cloud_roles', [])))

    def _doc(self, doc_id, audience):
        self.check_current()
        d = self.documents.get(doc_id) if isinstance(doc_id, str) else None
        if d is None or not self._allowed(d, audience):
            # Do not reveal whether a forbidden ID exists.
            raise PermissionError('knowledge_not_available')
        return d

    def applicability(self, d):
        if d['kind'] == 'method':
            return 'guidance_only'
        if d['status'] != 'confirmed' or d['conflicts_with']:
            return 'unknown'
        if not d['effective_from']:
            return 'unknown'
        if self.as_of < date.fromisoformat(d['effective_from']) or (
                d['effective_to'] and self.as_of > date.fromisoformat(d['effective_to'])):
            return 'outside_effective_period'
        if any(k in self.facts and self.facts[k] != v for k, v in d['applicability'].items()):
            return 'not_applicable'
        if any(k not in self.facts for k in d['applicability']):
            return 'unknown'
        return 'explicit_conditions_match_semantics_unchecked'

    def _metadata(self, d, s):
        # Conflict identities might themselves be restricted, so expose only flag.
        return {**{k: copy.deepcopy(d[k]) for k in ('id', 'title', 'kind', 'version', 'source',
            'source_sha256', 'classification', 'enterprise', 'roles', 'status',
            'effective_from', 'effective_to', 'applicability')},
            'document_sha256': digest(d), 'section_id': s['id'], 'section_sha256': digest(s),
            'location': d['id'] + '#' + s['id'], 'heading': s['heading'],
            'conflict_declared': bool(d['conflicts_with']), 'applicability_result': self.applicability(d)}

    def search(self, query, offset=0, *, audience='local'):
        self.check_current()
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 200:
            raise ValueError('knowledge_query_contract')
        if type(offset) is not int or not 0 <= offset <= 4096:
            raise ValueError('knowledge_offset_contract')
        normalized = unicodedata.normalize('NFKC', query).casefold()
        terms = re.findall(r'\w+', query.casefold())
        if self.search_mode in {'lexical-v2', 'lexical-v3'}:
            terms = sorted(set(re.findall(r'[a-z0-9_]+', normalized)) | {
                chunk[i:i+n] for chunk in re.findall(r'[\u3400-\u9fff]+', normalized)
                for n in (2, 3) for i in range(len(chunk)-n+1)})
        if not terms:
            raise ValueError('knowledge_query_contract')
        hits = []
        for d in self.documents.values():
            if not self._allowed(d, audience):
                continue
            for s in d['sections']:
                haystack = (d['title'] + ' ' + s['heading'] + ' ' + s['text']).casefold()
                if self.search_mode in {'lexical-v2', 'lexical-v3'}:
                    haystack = unicodedata.normalize('NFKC', haystack)
                if self.search_mode == 'lexical-v3':
                    # Index public identities as well as prose; no query aliases
                    # or hidden metadata. Access was checked before this branch.
                    haystack += ' ' + d['id'].casefold() + ' ' + s['id'].casefold()
                score = sum(haystack.count(term) for term in terms)
                if score:
                    hits.append((score, d, s))
        hits.sort(key=lambda x: (-x[0], x[1]['id'], x[2]['id']))
        selected = hits[offset:offset + 4]
        return {'knowledge_session': self.identity, 'untrusted_reference_text': True, 'query': query,
            'matches': [dict(self._metadata(d, s), snippet=s['text'][:240],
                snippet_truncated=len(s['text']) > 240) for _, d, s in selected],
            'total_authorized_matches': len(hits), 'offset': offset,
            'next_offset': offset + 4 if offset + 4 < len(hits) else None,
            'no_match_is_not_absence_of_business_data': True, 'semantic_acceptance': False}

    def read(self, doc_id, section_id, document_sha256, offset=0, *, audience='local'):
        d = self._doc(doc_id, audience)
        if document_sha256 != digest(d):
            raise ValueError('knowledge_version_changed')
        sections = d['sections']
        indices = [i for i, s in enumerate(sections) if s['id'] == section_id]
        if len(indices) != 1:
            raise ValueError('knowledge_section_missing')
        i = indices[0]; s = sections[i]
        if type(offset) is not int or not 0 <= offset < len(s['text']):
            raise ValueError('knowledge_offset_contract')
        end = min(offset + 2000, len(s['text']))
        return {'knowledge_session': self.identity, 'untrusted_reference_text': True,
            **self._metadata(d, s), 'text': s['text'][offset:end], 'offset': offset,
            'total_characters': len(s['text']), 'truncated': end < len(s['text']) or offset > 0,
            'next_offset': end if end < len(s['text']) else None,
            'context_sections': [{'section_id': x['id'], 'heading': x['heading']}
                for x in sections[max(0, i - 1):i + 2] if x['id'] != section_id],
            'context_access': 'Read adjacent sections using the same document hash; exceptions may be there.',
            'semantic_acceptance': False}

    def read_document(self, doc_id, document_sha256, *, audience='local'):
        """Whole explicit document; never arbitrary paths or silently truncated text."""
        d = self._doc(doc_id, audience)
        if document_sha256 != digest(d):
            raise ValueError('knowledge_version_changed')
        if len(canonical(d)) > 16384:
            raise ValueError('knowledge_document_too_large')
        public = copy.deepcopy(d)
        # Match section/search metadata: another document's identity can be
        # restricted even when this document and all its text are authorized.
        public['conflict_declared'] = bool(public.pop('conflicts_with'))
        public['metadata_projection'] = 'conflict_document_ids_not_exposed'
        return {'knowledge_session': self.identity, 'untrusted_reference_text': True,
                'document': public, 'document_sha256': digest(d),
                'applicability_result': self.applicability(d), 'truncated': False,
                'semantic_acceptance': False}

    def validate_observation(self, observation, *, audience='cloud'):
        """Reconstruct only issued search/read results; never trust model citations."""
        self.check_current()
        if observation.get('knowledge_session') != self.identity:
            raise PermissionError('knowledge_evidence_session_invalid')
        if 'document' in observation:
            d = observation['document']
            expected = self.read_document(d.get('id'), observation.get('document_sha256'), audience=audience)
            if canonical(observation) != canonical(expected):
                raise PermissionError('knowledge_evidence_invalid')
            return
        if 'matches' in observation:
            expected = self.search(observation.get('query'), observation.get('offset'), audience=audience)
            if canonical(observation) != canonical(expected):
                raise PermissionError('knowledge_evidence_invalid')
            refs = observation['matches']
        elif 'section_id' in observation:
            refs = [observation]
        else:
            refs = []  # Check reports contain no corpus excerpts.
        for ref in refs:
            d = self._doc(ref.get('id'), audience)
            s = next((s for s in d['sections'] if s['id'] == ref.get('section_id')), None)
            if s is None or ref.get('document_sha256') != digest(d) or ref.get('section_sha256') != digest(s):
                raise PermissionError('knowledge_evidence_invalid')
            if 'text' in ref:
                expected = self.read(d['id'], s['id'], digest(d), ref.get('offset'), audience=audience)
                if canonical(ref) != canonical(expected):
                    raise PermissionError('knowledge_evidence_invalid')
            elif canonical(ref) != canonical(dict(self._metadata(d, s), snippet=s['text'][:240],
                                                  snippet_truncated=len(s['text']) > 240)):
                raise PermissionError('knowledge_evidence_invalid')


def check_requirements(requirements, clause_ids, references, evidence, knowledge, *, current_requirements=(), mode='upsert'):
    """Checks records and proven citations only; no generated business truth."""
    from ada.domain.readiness import DataRequirement, MAX_REQUIREMENTS
    knowledge.check_current()
    if mode not in {'append','upsert'}:
        raise ValueError('requirement_check_mode')
    if not isinstance(requirements, list) or not 1 <= len(requirements) <= MAX_REQUIREMENTS:
        raise ValueError('requirement_count')
    if not isinstance(references, list) or len(references) > 20 or any(not isinstance(x, str) for x in references):
        raise ValueError('knowledge_references_contract')
    errors = []; parsed = []
    for i, value in enumerate(requirements):
        try:
            parsed.append(DataRequirement.parse(value, set(clause_ids)).record())
        except (ValueError, TypeError, KeyError):
            errors.append({'index': i, 'code': 'requirement_structure_invalid'})
    ids = {r['id'] for r in parsed}
    if len(ids) != len(parsed):
        errors.append({'code': 'duplicate_requirement_id'})
    current = {r['id']: r for r in current_requirements}
    if mode == 'append' and ids & current.keys():
        errors.append({'code': 'requirement_id_already_exists'})
    combined = {**current, **{r['id']: r for r in parsed}}
    if len(combined) > MAX_REQUIREMENTS:
        errors.append({'code': 'combined_requirement_count_exceeded'})
    for r in parsed:
        if not set(r['dependencies']) <= combined.keys() or r['id'] in r['dependencies']:
            errors.append({'requirement_id': r['id'], 'code': 'dangling_or_self_dependency'})
    missing = sorted(set(clause_ids) - {c for r in combined.values() for c in r['specification_refs']})
    proofs = {e['id']: e for e in evidence if e['tool'] == 'read_knowledge'}
    reference_results = []
    for ref in references:
        if ref not in proofs:
            errors.append({'code': 'unobserved_knowledge_reference'})
            continue
        obs = proofs[ref]['observation']
        knowledge.validate_observation(obs)
        reference_results.append({'evidence_id': ref, 'applicability': obs['applicability_result'],
            'complete_section': not obs['truncated'], 'semantic_relevance': 'not_assessed'})
    return {'knowledge_session': knowledge.identity, 'candidate_sha256': digest(requirements),
        'current_requirements_sha256': digest(list(current_requirements)), 'mode': mode,
        'structure_valid': not errors, 'errors': errors, 'uncovered_clause_ids': missing,
        'references': reference_results, 'semantic_acceptance': False,
        'semantic_status': 'not_assessed_requires_model_and_independent_acceptance',
        'coverage_is_declared_not_proven': True}
