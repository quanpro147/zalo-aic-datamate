"""Summarize a local run and its separately generated offline evaluation report."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path


def summarize(directory):
    def read(path):
        return json.loads(path.read_text(encoding='utf-8'))
    report=read(directory/'report.json')
    outcomes={row['id']:row['outcome'] for row in report['details']}
    groups=defaultdict(Counter)
    stages=defaultdict(Counter)
    diagnostics=Counter()
    for path in (directory/'logs').glob('*.json'):
        log=read(path); outcome=outcomes[log['id']]
        for group in ('path:'+log.get('path','unknown'),
                      'intent_rules_source:'+str(log.get('intent_rules_source')),
                      'code_attempts:'+str(log.get('code_attempts',0)),
                      'final_type:'+log.get('final',{}).get('type','unknown')):
            groups[group][outcome]+=1
        diagnostics['logs']+=1
        for key in ('normalize_error','code_fallback','error','infrastructure_error'):
            if log.get(key): diagnostics[key+':'+str(log[key])]+=1
        if log.get('seconds',0)>=299: diagnostics['near_deadline']+=1
        for event in log.get('events',[]):
            stage=event['stage']
            if event.get('role'):
                info=event.get('llm_info') or {}
                stages[stage]['calls']+=1
                stages[stage]['seconds']+=event.get('seconds',0)
                stages[stage]['length']+=int(info.get('finish_reason')=='length')
                stages[stage]['clamped']+=int(info.get('clamped_max_tokens') is not None)
                stages[stage]['reasoning']+=int(bool(info.get('reasoning')))
            if stage=='verify' and event.get('response'):
                try: diagnostics['verify:'+json.loads(event['response'])['verdict']]+=1
                except (ValueError,KeyError,TypeError): diagnostics['verify:invalid']+=1
        for candidate in log.get('code_candidates',[]):
            verdict=(candidate.get('review') or {}).get('verdict','unknown')
            groups['candidate_verdict:'+verdict][outcome]+=1
    peaks=Counter()
    memory=directory/'server_logs/memory.jsonl'
    if memory.exists():
        for line in memory.read_text().splitlines():
            for role,value in json.loads(line).get('gib',{}).items(): peaks[role]=max(peaks[role],value)
    result={'metrics':report['metrics'],'groups':dict(groups),'diagnostics':dict(diagnostics),
            'stages':dict(stages),'memory_peaks_gib':dict(peaks)}
    status=directory/'run_status.json'
    if status.exists(): result['run_status']=read(status)
    return result


def main():
    p=argparse.ArgumentParser();p.add_argument('directory',type=Path);a=p.parse_args()
    result=summarize(a.directory)
    (a.directory/'analysis_summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'all':result['metrics']['all'],'diagnostics':result['diagnostics'],
                      'memory_peaks_gib':result['memory_peaks_gib']},ensure_ascii=False))


if __name__=='__main__': main()
