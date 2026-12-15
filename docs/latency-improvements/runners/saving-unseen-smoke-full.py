import os,requests,uuid
from app.experiments.execution import execute_execution
from app.experiments.store import enqueue
from app.storage import initialize
initialize()
sets=[('set3','2026-11-30T14:14:59.843000+00:00',15,'fd67a589eac93192b4ba4c73df34d482c4814eb19e44bb959c9857713dc2b0f9','7e3cbf3d-3e08-52f2-a0c9-7ad276b0d9ae'),('right-set-3','2026-11-30T14:23:35.216000+00:00',28,'796989be4c45d2acac357ad9310e5b3e9a06575d8bb65e6ca638ca7ffe0c57f3','8db24d50-f1d6-55b9-bee7-a3c7f99aa3a0')]
settings={'preserve_synthesis_draft':True,'concise_synthesis':True}
def run(ds,v,label,ids):
 eid=str(uuid.uuid4());enqueue(eid,dict(dataset_name=ds,dataset_version=v,pipeline='v2.27',variant_label=label,settings=settings,item_ids=ids,cache_mode='refresh',cache_layers=None,correctness_evaluator='answer_correctness_v2'),None);print('START',ds,label,eid,flush=True);return execute_execution(eid)
base=os.getenv('OLLAMA_URL','http://127.0.0.1:11434').rstrip('/');judge=os.getenv('EVALUATOR_OLLAMA_URL',base).rstrip('/')
for ds,v,n,snap,smoke in sets:
 s=run(ds,v,'unseen-smoke-'+uuid.uuid4().hex[:6],[smoke]);assert s['status']=='completed' and len(s['item_results'])==1
 for endpoint,model in ((base,'qwen4:35b-a3b'),(judge,'qwen3:8b')):
  x=requests.post(endpoint+'/api/chat',json={'model':model,'keep_alive':-1,'messages':[{'role':'user','content':'OK'}],'stream':False,'options':{'num_predict':1}},timeout=(10,900));x.raise_for_status();assert model in {m['name'] for m in requests.get(endpoint+'/api/ps').json()['models']}
 r=run(ds,v,'saving-unseen-combined-'+uuid.uuid4().hex[:6],None);assert r['status']=='completed' and r['dataset_item_count']==n and r['dataset_snapshot_sha256']==snap
 cold=[i['item_id'] for i in r['item_results'] if any(c.get('load_ms',0)>1000 for c in i['output']['agent_usage']['call_details'])]
 print('DONE',ds,r['execution_id'],r['scores'],'cold',cold,flush=True)
