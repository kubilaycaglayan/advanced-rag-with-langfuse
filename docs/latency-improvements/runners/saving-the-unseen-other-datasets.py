import json, os, requests, uuid
from app.experiments.execution import execute_execution
from app.experiments.store import enqueue
from app.storage import initialize
from app.corpus_config import corpus_data_dir
initialize(); sid=uuid.uuid4().hex[:10]
datasets=[('Additional Questions','2026-11-30T11:07:56.984000+00:00',11,'7f2ebff6f3ddef5630b326566965de0d96cd65f9a60dc90d3751c832d786aef0'),('set3','2026-11-30T14:14:59.843000+00:00',15,'fd67a589eac93192b4ba4c73df34d482c4814eb19e44bb959c9857713dc2b0f9'),('right-set-3','2026-11-30T14:23:35.216000+00:00',28,'796989be4c45d2acac357ad9310e5b3e9a06575d8bb65e6ca638ca7ffe0c57f3')]
url=os.getenv('OLLAMA_URL','http://127.0.0.1:11434').rstrip('/'); judge=os.getenv('EVALUATOR_OLLAMA_URL',url).rstrip('/')
models=[(url,'qwen4:35b-a3b'),(judge,'qwen3:8b')]
def ensure_models():
 for endpoint,model in models:
  r=requests.post(endpoint+'/api/chat',json={'model':model,'keep_alive':-1,'messages':[{'role':'user','content':'Reply with OK.'}],'stream':False,'options':{'num_predict':1}},timeout=(10,900));r.raise_for_status()
  assert r.json().get('message',{}).get('content') is not None
  loaded={m['name'] for m in requests.get(endpoint+'/api/ps',timeout=20).json().get('models',[])}
  assert model in loaded,(model,loaded)
def run(ds,ver,label):
 eid=str(uuid.uuid4());payload=dict(dataset_name=ds,dataset_version=ver,pipeline='v2.27',variant_label=label,settings={'preserve_synthesis_draft':True,'concise_synthesis':True},item_ids=None,cache_mode='refresh',cache_layers=None,correctness_evaluator='answer_correctness_v2');enqueue(eid,payload,None);print('START',label,eid,flush=True);return execute_execution(eid)
for ds,ver,n,snapshot in datasets:
 ensure_models()
 r=run(ds,ver,f'saving-unseen-combined-{sid}')
 assert r['dataset_snapshot_sha256']==snapshot and r['dataset_item_count']==n and r['status']=='completed',r
 cold=[i['item_id'] for i in r['item_results'] if any(c.get('load_ms',0)>1000 for c in i['output']['agent_usage']['call_details'])]
 print('DONE',ds,r['execution_id'],'cold_items',cold,'scores',r['scores'],flush=True)
