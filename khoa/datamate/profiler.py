"""Deterministic table discovery and question-specific value retrieval."""
from __future__ import annotations

import difflib
import json
import re
import os
import pickle
import threading
from pathlib import Path

import pandas as pd

from .cleaning import col_key, key_text, status_kind

VERSION = 'profile-6-general-bindings-units'


def clean_json(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


class Profiler:
    @classmethod
    def cached(cls, biz_dir, tables, meta):
        from .loader import cache_path_for
        path = Path(cache_path_for(biz_dir) + '.' + VERSION + '.pkl')
        if path.exists():
            try:
                with path.open('rb') as f:
                    profile,index,manifest,structure = pickle.load(f)
                obj=cls.__new__(cls); obj.tables=tables; obj.meta=meta; obj.profile=profile; obj.index=index
                obj.manifest=manifest; obj._structure_lock=threading.Lock(); obj._structure=structure
                return obj
            except (OSError,ValueError,pickle.UnpicklingError,EOFError): pass
        obj=cls(tables,meta)
        temp=path.with_suffix('.tmp'+str(os.getpid()))
        with temp.open('wb') as f: pickle.dump((obj.profile,obj.index,obj.manifest,obj._structure),f,protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(temp,path)
        return obj

    def __init__(self, tables, meta):
        self.tables, self.meta = tables, meta
        self._structure_lock=threading.Lock()
        self.index = []
        self.profile = {'version': VERSION, 'notes': meta.get('notes', []),
                        'readme': meta.get('readme', '')[:6000], 'tables': {}}
        self.profile['coverage_notes'] = re.findall(
            r'[^\n]*[ĐđDd]ữ liệu có đến hết[^\n]*', meta.get('readme', ''))
        for name, df in tables.items():
            info = {'rows': len(df), 'sources': meta.get('sources', {}).get(name, [])[:6],
                    'columns': {}, 'sample': clean_json(df.head(3).where(df.head(3).notna(), None).to_dict('records'))}
            for col in df.columns:
                s = df[col]
                kind = meta.get('kinds', {}).get(name, {}).get(col, str(s.dtype))
                item = {'kind': kind, 'dtype':str(s.dtype), 'missing': int(s.isna().sum()), 'distinct': int(s.nunique())}
                if pd.api.types.is_datetime64_any_dtype(s):
                    item.update(min=str(s.min()), max=str(s.max()))
                elif not pd.api.types.is_numeric_dtype(s) and not str(col).startswith('_'):
                    values = s.dropna().astype(str).drop_duplicates().tolist()
                    item['values'] = values[:24]
                    if any(x in col_key(col) for x in ('trang thai', 'status', 'xu ly', 'ket qua')):
                        item['status_mapping'] = {v: status_kind(v) for v in values[:40]}
                    # Cap high-cardinality free text, keep full product/customer catalogues.
                    if len(values) <= 5000:
                        self.index.extend((key_text(v), v, name, str(col)) for v in values if len(key_text(v)) >= 3)
                info['columns'][str(col)] = item
            self.profile['tables'][name] = info
        # Full-row bounded structural analysis is deliberately paid once per business,
        # then cached and reused by every question for that business.
        from .data_context import structural_context
        from .business_manifest import build_manifest
        self._structure=structural_context(self.tables)
        self.manifest=build_manifest(self.tables,self.meta,self._structure)

    def find_mentions(self, question, limit=25):
        q = key_text(question)
        found = []
        for key, value, table, col in self.index:
            if ' ' + key + ' ' in ' ' + q + ' ':
                found.append({'table': table, 'column': col, 'value': value, 'match': 'exact', 'score': len(key)})
        if not found:
            words = q.split()
            for key, value, table, col in self.index:
                n = len(key.split())
                if n < 2 or n > len(words):
                    continue
                score = max((difflib.SequenceMatcher(None, key, ' '.join(words[i:i+n])).ratio()
                             for i in range(len(words)-n+1)), default=0)
                if score >= .88:
                    found.append({'table': table, 'column': col, 'value': value, 'match': 'fuzzy', 'score': score})
        return sorted(found, key=lambda x: -x['score'])[:limit]

    def structure(self):
        from .data_context import structural_context
        with self._structure_lock:
            if self._structure is None:
                self._structure=structural_context(self.tables)
            return clean_json(self._structure)

    def structure_for(self, question, max_chars=6500):
        """Compact evidence supplement; the base catalog still contains every table/column."""
        full=self.structure()
        relevant={m['table'] for m in self.find_mentions(question)}
        result={k:v for k,v in full.items() if k not in ('tables','joins')}
        result['tables']={name:{k:info[k] for k in ('rows','candidate_keys','grain_hypothesis',
                                                 'omitted_identifier_columns')}
                          for name,info in full['tables'].items()}
        result['joins']=sorted(full['joins'],key=lambda j:-(int(j['left'] in relevant)+int(j['right'] in relevant)))
        while True:
            result['omitted_measured_joins']=len(full['joins'])-len(result['joins'])
            result['omitted_table_details']=len(full['tables'])-len(result['tables'])
            if len(json.dumps(result,ensure_ascii=False))<=max_chars:
                break
            if result['joins']:
                result['joins'].pop()
            elif result['tables']:
                result['tables'].pop(next(reversed(result['tables'])))
            else:
                break
        return result

    def context(self, question, include_structure=True):
        mentions=self.find_mentions(question)
        profile=clean_json(self.profile)
        # Preserve every table/column/type; bound verbose cell samples before inference.
        for table,info in profile['tables'].items():
            info['sample']=[{c:(v[:160] if isinstance(v,str) else v) for c,v in row.items()} for row in info['sample']]
            for col,item in info['columns'].items():
                if 'values' in item: item['values']=[v[:160] for v in item['values'][:12]]
        if len(json.dumps(profile,ensure_ascii=False))>22000:
            relevant={x['table'] for x in mentions}
            for table,info in profile['tables'].items():
                if table not in relevant:
                    info['sample']=info['sample'][:1]
                    for item in info['columns'].values():
                        if 'values' in item: item['values']=item['values'][:3]
            profile['context_note']='Verbose samples reduced; full tables remain available to execution.'
        if len(json.dumps(profile,ensure_ascii=False))>26000:
            for info in profile['tables'].values():
                info['sample']=[]
                for item in info['columns'].values():
                    item.pop('values',None)
                    item.pop('distinct',None)
                    item.pop('missing',None)
            profile['context_note']='Large schema: samples omitted; all table/column/type and date bounds retained. Inspect data in executable code.'
        from .business_manifest import manifest_for_question
        result={'profile': profile, 'mentions': mentions,
                'business_manifest':manifest_for_question(self.manifest,mentions)}
        if include_structure:
            result['data_structure']=self.structure()
        return result
