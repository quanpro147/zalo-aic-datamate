"""Synthetic-only diagnostic. Never reads a dataset or reference answers."""
import json
import os
from pathlib import Path
import sys
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from datamate.llm import LocalLLM


def main():
    output=Path(sys.argv[1]);output.parent.mkdir(parents=True,exist_ok=True)
    llm=LocalLLM(os.environ['SERVICE_CODER_URL'],os.environ['SERVICE_VERIFIER_URL'],max_inflight=2)
    llm.check_ready()
    def request(role,stage,prompt,thinking=True):
        client=llm if thinking else LocalLLM(os.environ['SERVICE_CODER_URL'],os.environ['SERVICE_VERIFIER_URL'],thinking=False,max_inflight=1)
        text=client.complete(role,'This is a synthetic arithmetic check. Think briefly, then give the requested final answer.',prompt,stage=stage,timeout=180)
        return {'stage':stage,'thinking_requested':thinking,'response':text,'llm_info':client.last_call_info()}
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs=[pool.submit(request,'coder','code',"Write Python to compute 1+1 and call answer('number',2). No tables or date helpers are needed.",False),
              pool.submit(request,'coder','code',"Write Python to compute 1+1 and call answer('number',2). No tables or date helpers are needed."),
              pool.submit(request,'verifier','verify','Check Python: answer("number", 1+1). Expected arithmetic result: 2. Return verdict ok, issues [], confidence 1.')]
        result=[job.result() for job in jobs]
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    for item in result:
        info=item['llm_info']
        print(json.dumps({'stage':item['stage'],'response':item['response'][:150],
                          'finish_reason':info['finish_reason'],'usage':info['usage'],
                          'reasoning_tail':info['reasoning'][-900:]},ensure_ascii=True))


if __name__=='__main__':main()
