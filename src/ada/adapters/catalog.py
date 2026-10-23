"""Read-only versioned source catalog; private environment files are not tools."""
import hashlib
import json
import re
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


class CatalogSource:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.manifest = self._read('manifest.json')
        self.version = digest(self.manifest)
        self.catalog = self._read('catalog.json')
        self.ids = {x['id'] for x in self.catalog}
        if any(not re.fullmatch('[a-z][a-z0-9_]{0,40}', x) for x in self.ids):
            raise ValueError('invalid_source_id')
        if set(self.manifest['files']) != {
                'catalog.json', 'rules.json', 'conditions.json', 'specification.json',
                *('sources/' + name + '.json' for name in self.ids)}:
            raise ValueError('manifest_coverage_missing')
        self.check_unchanged()
        self.specification = self._read('specification.json')
        self.rules = self._read('rules.json')
        self.conditions = self._read('conditions.json')

    def _read(self, name):
        path = self.root / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
            raise ValueError('unsafe_source')
        if path.resolve().parent not in {self.root, self.root / 'sources'}:
            raise ValueError('source_outside_catalog')
        return json.loads(path.read_bytes())

    def check_unchanged(self):
        for name, expected in self.manifest['files'].items():
            if not re.fullmatch(r'(sources/[a-z][a-z0-9_]*|catalog|rules|conditions|specification)\.json', name):
                raise ValueError('manifest_path_denied')
            self._read(name)
            if hashlib.sha256((self.root / name).read_bytes()).hexdigest() != expected:
                raise ValueError('source_changed')
        if digest(self._read('manifest.json')) != self.version:
            raise ValueError('manifest_changed')

    def read(self, source):
        if source not in self.ids:
            raise PermissionError('source_not_authorized')
        self.check_unchanged()
        return self._read('sources/' + source + '.json')

    def discover(self):
        self.check_unchanged()
        return {'sources': self.catalog, 'rules': self.rules,
                'acceptance_catalog': self.conditions, 'source_version': self.version}

    def inspect(self, source, where):
        data = self.read(source)
        rows = data['rows']
        fields = set(rows[0]) if rows else set()
        if not isinstance(where, dict) or not set(where) <= fields or len(where) > 3:
            raise ValueError('invalid_filter')
        selected = [r for r in rows if all(r[k] == v for k, v in where.items())]
        # Bounded necessary samples; full deterministic statistics always retained.
        return {'source': source, 'version': data['version'], 'source_version': self.version,
                'matching_rows': len(selected), 'total_rows': len(rows),
                'rows': selected[:6], 'sample_truncated': len(selected) > 6,
                'null_counts': {k:sum(r.get(k) is None or r.get(k) == '' for r in selected) for k in fields}}

    def profile(self, source, keys):
        rows = self.read(source)['rows']
        if not keys or any(k not in rows[0] for k in keys):
            raise ValueError('invalid_profile_keys')
        values = [tuple(r[k] for k in keys) for r in rows]
        return {'source':source, 'rows':len(rows), 'distinct':len(set(values)),
                'duplicate_rows':len(values)-len(set(values)), 'keys':keys,
                'source_version':self.version}

    def relationship(self, source, target, keys, target_keys):
        left, right = self.read(source)['rows'], self.read(target)['rows']
        if not keys or len(keys)!=len(target_keys) or any(k not in left[0] for k in keys) or any(k not in right[0] for k in target_keys):
            raise ValueError('invalid_join_keys')
        index={}
        for row in right:
            key=tuple(row[k] for k in target_keys); index[key]=index.get(key,0)+1
        counts=[index.get(tuple(row[k] for k in keys),0) for row in left]
        return {'source':source,'target':target,'rows':len(left),'unmatched':sum(n==0 for n in counts),
                'ambiguous':sum(n>1 for n in counts),'matched':sum(n==1 for n in counts),
                'source_version':self.version}
