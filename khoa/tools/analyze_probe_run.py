"""Offline diagnostics for context/tools/probe runs; never imported by inference."""
import argparse
from collections import Counter
import json
from pathlib import Path
import statistics


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def analyze(directory, previous=None):
    logs=[read(p) for p in sorted((directory/'logs').glob('*.json'))]
    report=read(directory/'report.json')
    outcomes={d['id']:d['outcome'] for d in report['details']}
    probes, operations, unavailable, tools, failures = (Counter() for _ in range(5))
    tool_questions=set()
    probe_seconds=[]
    processor_seconds=[]
    completed_checks=0
    requested_checks=0
    omitted_checks=0
    tool_executions=0
    empty_audits=0
    binding_status=Counter(); binding_outcomes=Counter(); generation_stages=Counter()
    for log in logs:
        state=log.get('bind',{}).get('status','not_used')
        binding_status[state]+=1
        binding_outcomes[state+':'+outcomes[log['id']]]+=1
        probe=log.get('probe')
        probes[probe['status'] if probe else 'not_used']+=1
        if probe and probe.get('error'):
            unavailable[probe['error']]+=1
        if probe:
            completed_checks+=len(probe.get('observations',[]))
            omitted_checks+=probe.get('omitted_checks',0)
        for event in log.get('events',[]):
            if event['stage']=='probe':
                probe_seconds.append(event.get('seconds',0))
                try:
                    checks=json.loads(event.get('response',''))['checks']
                    requested_checks+=len(checks)
                    operations.update(c.get('op','unknown') for c in checks)
                except (ValueError,KeyError,TypeError):
                    pass
            elif event['stage']=='probe_execute':
                processor_seconds.append(event.get('seconds',0))
            elif event['stage']=='execute':
                generation_stages[event.get('generation_stage','code')]+=1
                audit=event.get('tool_audit',[])
                if audit:
                    tool_questions.add(log['id'])
                    tool_executions+=1
                else:
                    empty_audits+=1
                for entry in audit:
                    tools[entry.get('tool','unspecified')+':'+entry.get('status','unknown')]+=1
                    if entry.get('status')=='failed':
                        failures[entry.get('error','unknown')]+=1
    def latency(values):
        return {'calls':len(values),'sum_seconds':round(sum(values),3),
                'p50_seconds':round(statistics.median(values),3) if values else None,
                'max_seconds':max(values) if values else None}
    result={'metrics':report['metrics'],'logs':len(logs),'probe_status':dict(probes),
            'requested_checks':requested_checks,'operations':dict(operations),
            'completed_checks':completed_checks,'omitted_checks':omitted_checks,
            'probe_errors':dict(unavailable),'probe_model_latency':latency(probe_seconds),
            'probe_processor_latency':latency(processor_seconds),
            'questions_with_checked_tools':len(tool_questions),'executions_with_tool_audit':tool_executions,
            'executions_without_tool_audit':empty_audits,'tool_audit_entries':dict(tools),
            'tool_contract_errors':dict(failures),
            'question_errors':dict(Counter(log['error'] for log in logs if log.get('error'))),
            'infrastructure_errors':sum(bool(log.get('infrastructure_error')) for log in logs),
            'binding_status':dict(binding_status),'binding_outcomes':dict(binding_outcomes),
            'generation_executions':dict(generation_stages)}
    if previous:
        before={d['id']:d['outcome'] for d in read(previous/'report.json')['details']}
        assert set(before)==set(outcomes), 'Comparisons require the same evaluated question IDs'
        result['previous_run']=str(previous)
        result['outcome_transitions']=dict(Counter(before[q]+' -> '+outcomes[q] for q in outcomes))
        result['changed_outcomes']=[{'id':q,'before':before[q],'after':outcomes[q]}
                                    for q in outcomes if before[q]!=outcomes[q]]
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('directory',type=Path)
    parser.add_argument('--previous',type=Path)
    args=parser.parse_args()
    result=analyze(args.directory,args.previous)
    (args.directory/'feature_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__': main()
