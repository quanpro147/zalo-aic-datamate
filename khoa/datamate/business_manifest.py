"""Versioned, deterministic business analysis shared by every question.

The manifest contains measurements and hypotheses only.  It deliberately does not
assign business meaning from table names and never contains question/gold IDs.
"""
from __future__ import annotations

import hashlib
import json

import pandas as pd

from .cleaning import col_key


MANIFEST_VERSION = "business-manifest/1"


def _column_roles(name, series):
    """Cheap structural hints; downstream code must confirm semantics from metadata."""
    tokens=set(col_key(name).split()); roles=[]
    if pd.api.types.is_datetime64_any_dtype(series): roles.append('date')
    if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series): roles.append('measure')
    if tokens & {'id','code','ma','key','bill','order','lot','batch'}: roles.append('identifier')
    if tokens & {'status','state','trang','thai','tinh','xu','ly'}: roles.append('status')
    return roles


def build_manifest(tables, meta, structure):
    """Analyze one loaded business once, using full-row bounded measurements."""
    result={
        'version':MANIFEST_VERSION,
        'provenance':'deterministic local analysis; no model, question, answer or external data',
        'warning':'Roles, keys, grains and joins are hypotheses. Runtime README/rulebook must establish business meaning.',
        'tables':{},
        'relations':structure.get('joins',[]),
        'omitted_relation_candidates':structure.get('omitted_join_candidates',0),
        'notes':list(meta.get('notes',[]))[:20],
    }
    for name in sorted(tables):
        df=tables[name]; measured=structure.get('tables',{}).get(name,{})
        columns={}
        for column in df.columns:
            series=df[column]
            item={'dtype':str(series.dtype),'roles':_column_roles(column,series),
                  'null_rows':int(series.isna().sum()),'distinct_nonnull':int(series.nunique(dropna=True))}
            if pd.api.types.is_datetime64_any_dtype(series):
                item.update(min=str(series.min()),max=str(series.max()))
            columns[str(column)]=item
        result['tables'][name]={
            'rows':len(df),'columns':columns,
            'candidate_keys':measured.get('candidate_keys',[]),
            'grain_hypothesis':measured.get('grain_hypothesis','unresolved'),
            'sources':list(meta.get('sources',{}).get(name,[]))[:6],
        }
    canonical=json.dumps(result,ensure_ascii=False,sort_keys=True,default=str,separators=(',',':'))
    result['manifest_sha256']=hashlib.sha256(canonical.encode('utf-8')).hexdigest()
    return result


def manifest_for_question(manifest, mentions=(), max_relations=12):
    """Compact reuse packet. It keeps every table/column but prioritizes related joins."""
    relevant={m.get('table') for m in mentions if isinstance(m,dict)}
    relations=sorted(manifest.get('relations',[]),
                     key=lambda x:-(int(x.get('left') in relevant)+int(x.get('right') in relevant)))
    tables={}
    for name,item in manifest['tables'].items():
        tables[name]={'rows':item['rows'],'candidate_keys':item['candidate_keys'],
                      'grain_hypothesis':item['grain_hypothesis'],
                      'column_roles':{column:data['roles'] for column,data in item['columns'].items() if data['roles']}}
    return {
        'version':manifest['version'],'manifest_sha256':manifest['manifest_sha256'],
        'provenance':manifest['provenance'],'warning':manifest['warning'],
        'tables':tables,'relations':relations[:max_relations],
        'omitted_relations':max(0,len(relations)-max_relations)+manifest.get('omitted_relation_candidates',0),
    }
