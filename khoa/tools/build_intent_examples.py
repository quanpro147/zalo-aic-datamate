"""Build prompt examples from offline gold-matched intent validation, never numeric answers."""
import hashlib
import json
from pathlib import Path
from pprint import pformat


def main():
    root=Path(__file__).resolve().parents[1]
    source=root/'validation/metrics_train.json'
    report=json.loads(source.read_text(encoding='utf-8'))
    examples=report['verified_intent_examples']
    selected=[];signatures=set()
    for example in examples:
        intent=example['intent']
        if any(str(v).startswith('__') for v in intent['filters'].values()):
            continue
        signature=(intent['metric'],intent['operation'],intent['rank_by'],tuple(sorted(intent['filters'])))
        if signature in signatures:
            continue
        signatures.add(signature);selected.append(example)
        if len(selected)>=16:
            break
    for example in examples:
        if len(selected)>=16:
            break
        if example not in selected and not any(str(v).startswith('__') for v in example['intent']['filters'].values()):
            selected.append(example)
    if not 10<=len(selected)<=20:
        raise ValueError('Need 10-20 diverse verified intents')
    text='"""Offline-verified intent examples only. No business/question IDs or numeric answers."""\n'
    text+='SOURCE_REPORT_SHA256 = '+repr(hashlib.sha256(source.read_bytes()).hexdigest())+'\n'
    text+='EXAMPLES = '+pformat(selected,width=100,sort_dicts=False)+'\n'
    (root/'datamate/intent_examples.py').write_text(text,encoding='utf-8')
    print('Wrote',len(selected),'examples; distinct signatures',len(signatures))


if __name__=='__main__':
    main()
