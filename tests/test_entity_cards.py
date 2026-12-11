"""Offline tests for the simplified contract; no providers or corpus indexes are used."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import pytest

from app.entity_cards.artifacts import load_artifact, resolve_artifact
from app.entity_cards.build import Limits, build
from app.entity_cards.contract import GENERATION, effective_prompt, schema
from app.entity_cards.identity import candidates
from app.entity_cards.merge import merge_windows
from app.entity_cards.provider import OllamaExtractor, ProviderConfigurationError, extraction_request
from app.entity_cards.readers import project, card_payload, resolve_name, selected_cards, tool_card, tool_connections
from app.entity_cards.validation import IncompleteWindow, parse_response, source_inventory, validate_window


@pytest.fixture(autouse=True)
def no_network():
    with patch('socket.socket.connect',side_effect=AssertionError('offline test attempted network')):
        yield


@pytest.fixture
def scenario():
    data=json.loads(Path('tests/fixtures/entity_cards/adversarial.json').read_text())
    return source_inventory(data['sources']),data['response']


def accepted(scenario,window='w1',known=None):
    return validate_window(scenario[1],scenario[0],window,known)


def projected(scenario):
    return project({'artifact_id':'fixture','manifest_checksum':'fixture'},merge_windows([accepted(scenario)])|{'sources':scenario[0]})


def test_direct_ids_short_passages_no_protocol_bookkeeping(scenario):
    request=extraction_request('gemma4:26b',scenario[0])
    body=json.loads(request['messages'][1]['content'])
    assert list(body['passages'])==['p1','p2','p3','p4','p5','p6']
    assert 'references' not in schema()['properties'] and 'names' not in schema()['properties']
    assert 'source_id' not in body['passages']['p1']
    assert 'OUTPUT JSON SCHEMA' not in effective_prompt()
    assert len(effective_prompt().encode())<4200
    assert len(json.dumps(scenario[1]))<12000
    assert 'CRITICAL' in effective_prompt() and 'EVERY claim' in effective_prompt()
    # The observed Gemma failure mode: entity IDs used as literal values.
    assert 'put that entity in object, never in value' in effective_prompt()
    assert 'never express a connection as a null-valued property' in effective_prompt()
    assert 'relation is a lowercase predicate' in effective_prompt()
    assert 'Do not create a fresh entity for a referent already supplied' in effective_prompt()
    assert 'Copy each quote character-for-character' in effective_prompt()
    assert 'If no exact quote supports a claim, omit that claim' in effective_prompt()


def test_final_member_evidence_and_pronoun_context(scenario):
    window=accepted(scenario)
    c=window['claims'][0];evidence={e['id']:e for e in window['evidence']}
    assert [evidence[e]['passage_id'] for e in c['support']]==['source-6']
    assert c['extraction_context']==list(scenario[0])
    assert c['context_passage_ids']==['source-1']
    assert c['attribution']['mode']=='dialogue'
    assert c['attribution']['asserted_by']==window['entities'][3]['id']
    assert c['validation']=='source_valid' and c['manual_review']=='unreviewed'
    for e in window['evidence']:
        assert scenario[0][e['passage_id']]['text'][e['start']:e['end']]==e['quote']


def test_typographic_quotes_match_exact_source_span(scenario):
    """Observed qwen output: straight quotes for source curly quotes; store the exact source span."""
    payload=deepcopy(scenario[1])
    payload['claims'][0]['evidence']=[{'passage':'p2','quote':'Berger said, "Call me Erika."'}]
    window=validate_window(payload,scenario[0],'w-typographic')
    claim=window['claims'][0]
    assert claim['accepted'] and claim['validation']=='source_valid'
    span={e['id']:e for e in window['evidence']}[claim['support'][0]]
    assert span['quote']=='Berger said, \u201cCall me Erika.\u201d'
    assert span['normalization']=='unicode_quotes'
    assert span['extraction_quote']=='Berger said, "Call me Erika."'
    assert scenario[0]['source-2']['text'][span['start']:span['end']]==span['quote']


def test_non_typographic_quote_difference_stays_invalid(scenario):
    payload=deepcopy(scenario[1])
    payload['claims'][0]['evidence']=[{'passage':'p2','quote':'Berger said, "Call me Erika"'}]
    window=validate_window(payload,scenario[0],'w-near-miss')
    assert not window['claims'][0]['accepted']
    assert any(i['error']=='quotation mismatch' for i in window['invalid'])


def test_multi_passage_evidence(scenario):
    scenario[1]['claims'][0]['evidence'].append({'passage':'p1','quote':'Erika Berger worked at SMP in 2008.'})
    window=accepted(scenario)
    assert len(window['claims'][0]['support'])==2


@pytest.mark.parametrize('mutation',['missing','repeated','offset','unknown'])
def test_invalid_citations_retained_and_not_accepted(scenario,mutation):
    evidence=scenario[1]['claims'][0]['evidence'][0]
    if mutation=='missing': evidence['quote']='not source text'
    if mutation=='repeated': evidence.update(passage='p1',quote='Erika Berger')
    if mutation=='offset': evidence['quote']='She owns 30 percent and sits on our boards'
    if mutation=='unknown':
        scenario[0].pop('source-6')
    window=accepted(scenario)
    assert not window['claims'][0]['accepted']
    assert window['invalid'] and window['claims'][0]['support']==[]
    assert merge_windows([window])['rejected']


def test_repeated_quote_needs_longer_unique_support(scenario):
    scenario[1]['claims'][0]['evidence']=[{'passage':'p1','quote':'Erika Berger worked at SMP in 2008.'}]
    assert accepted(scenario)['claims'][0]['accepted']
    assert 'start' not in schema()['properties']['claims']['items']['properties']['evidence']['items']['properties']


def test_partial_invalid_support_not_reassessed_as_sufficient(scenario):
    scenario[1]['claims'][0]['evidence'].append({'passage':'p1','quote':'invented'})
    c=accepted(scenario)['claims'][0]
    assert c['support'] and not c['accepted'] and c['support_assessment']['status']=='supported'


@pytest.mark.parametrize('mutation',['incomplete','dangling','duplicate','missing','object','extra'])
def test_malformed_or_incomplete_windows_fail(scenario,mutation):
    output=scenario[1]
    if mutation=='incomplete':output['complete']=False
    if mutation=='dangling':output['claims'][0]['subject']='e99'
    if mutation=='duplicate':output['entities'].append(output['entities'][0])
    if mutation=='missing':del output['claims']
    if mutation=='object':del output['claims'][0]['object']
    if mutation=='extra':output['references']=[]
    with pytest.raises(IncompleteWindow):accepted(scenario)


def test_strict_json_and_empty_success(scenario):
    for invalid in ('{"claims":[],"claims":[]}','{"value":NaN}'):
        with pytest.raises(IncompleteWindow):parse_response(invalid)
    scenario[1].update(entities=[],claims=[])
    assert accepted(scenario)['claims']==[]


@pytest.mark.parametrize('field,value',[('value',20),('unit','shares'),('negated',True),('modality','possible'),('time',{'text':'2007','certainty':'explicit'})])
def test_qualified_claims_not_falsely_merged(scenario,field,value):
    first=accepted(scenario);second=deepcopy(first)
    second['claims']=[deepcopy(first['claims'][0])];second['claims'][0][field]=value
    assert len(merge_windows([first,second])['claims'])==len(first['claims'])+1


def test_equivalence_accumulates_evidence(scenario):
    first=accepted(scenario);second=deepcopy(first)
    second['claims']=[deepcopy(first['claims'][0])]
    second['claims'][0]['support']=[first['entities'][0]['mention_evidence'][0]]
    data=merge_windows([first,second])
    claim=next(c for c in data['claims'] if c['property']=='ownership_share' and c['value']==30)
    assert len(claim['support'])==2 and len(claim['provenance'])==2


def test_direct_properties_fixed_other_employers_times_and_name_usage(scenario):
    data=merge_windows([accepted(scenario)])
    assert all(c['relationship_id'] is None for c in data['claims'] if c['kind']=='property')
    jobs=[c for c in data['claims'] if c['predicate']=='employment']
    assert len({c['object'] for c in jobs})==2 and len({c['time']['text'] for c in jobs})==2
    assert {'Identity','Skills','Work','Other'}<={t['name'] for v in data['views'].values() for t in v['topics']}
    view=projected(scenario);card=card_payload(view,resolve_name(view,'Erika Berger'))
    assert card['types']==['person'] and card['aliases']==[]
    assert resolve_name(view,'Falun')==resolve_name(view,'Lars Faulsson')


def test_allegations_remain_qualified_on_parent(scenario):
    window=accepted(scenario)
    window['claims']=[c for c in window['claims'] if c['attribution']['mode']=='allegation']
    data=merge_windows([window]);parent=data['relationships'][0]
    assert parent['allegation_only'] and 'Malm alleges' in parent['qualification']
    assert any(t['name']=='Work' for v in data['views'].values() for t in v['topics'])
    assert not any(t['name']=='Allegations' for v in data['views'].values() for t in v['topics'])
    window['claims'][0]['attribution']['asserted_by']=None
    assert 'Unattributed' in merge_windows([window])['relationships'][0]['qualification']


def test_fact_and_allegation_never_collapse(scenario):
    window=accepted(scenario);other=deepcopy(window['claims'][0])
    other['attribution']['mode']='allegation';window['claims']=[window['claims'][0],other]
    assert len(merge_windows([window])['claims'])==2


@pytest.mark.parametrize('field,value',[('negated',True),('modality','possible'),('support_assessment',{'status':'uncertain','reason':'unknown'})])
def test_uncertain_or_negative_claims_do_not_establish_parents(scenario,field,value):
    window=accepted(scenario);window['claims']=[window['claims'][0]];window['claims'][0][field]=value
    assert merge_windows([window])['relationships']==[]


def test_employment_and_apparent_authorship_cannot_invent_parents(scenario):
    window=accepted(scenario);c=window['claims'][4];window['claims']=[c]
    c['predicate']='shareholder_of'
    assert merge_windows([window])['relationships']==[]
    c['predicate']='authored';c['attribution'].update(apparent_author=c['subject'],forgery='established')
    assert merge_windows([window])['relationships']==[]


def test_forged_sender_and_unresolved_names_not_invented(scenario):
    data=merge_windows([accepted(scenario)])
    assert len(data['references'])==2 and not any(e['label']=='Alex' for e in data['entities'])
    claim=next(c for c in data['claims'] if c['predicate']=='impersonates')
    assert claim['relationship_id'] is None and claim['attribution']['established_author'] is None
    assert 'apparent author: Erika Berger' in claim['qualification']
    assert 'established author: unknown' in claim['qualification']


def test_ambiguous_name_lookup_does_not_choose_by_frequency(scenario):
    scenario[1]['entities'].append({'id':'e8','name':'Erika Berger','type':'person','evidence':[{'passage':'p2','quote':'Erika Berger was 42.'}]})
    assert resolve_name(projected(scenario),'Erika Berger') is None


def test_display_rename_does_not_change_ids(scenario):
    first=merge_windows([accepted(scenario)])
    scenario[1]['entities'][0]['name']='Display label changed'
    second=merge_windows([accepted(scenario)])
    for field in ('entities','claims','relationships','evidence'):
        assert {r['id'] for r in first[field]}=={r['id'] for r in second[field]}


def test_cross_window_candidate_match_and_correction_preserve_links(scenario):
    first=accepted(scenario)
    known=candidates(scenario[0],[first])
    key=next(k for k,v in known.items() if v['name']=='Erika Berger')
    second=deepcopy(scenario[1]);second['entities'][0]['evidence']=[{'passage':'p3','quote':'Erika Berger spoke French.'}]
    second['entities'][0].update(match=key,match_reason='Same named French-speaking person with the supplied identity context')
    records=validate_window(second,scenario[0],'w2',known)
    assert records['entities'][0]['id']==first['entities'][0]['id']
    combined=merge_windows([first,records])
    assert len([e for e in combined['entities'] if e['label']=='Erika Berger'])==1
    assert next(e for e in combined['entities'] if e['label']=='Erika Berger')['identity_matches'][0]['window_id']=='w2'
    old=first['entities'][0]['id'];corrected=merge_windows([first],{old:'reviewed-entity'})
    assert corrected['redirects'][old]=='reviewed-entity'
    assert any(c['subject']=='reviewed-entity' for c in corrected['claims'])
    assert corrected['evidence']==merge_windows([first])['evidence']
    with pytest.raises(ValueError,match='cyclic'):merge_windows([first],{old:old})


def test_identity_match_requires_a_shared_name_token(scenario):
    """Observed false merge: Jan Bublanski joined to Ronald Niedermann with only weak context."""
    first=accepted(scenario);known=candidates(scenario[0],[first])
    key=next(k for k,v in known.items() if v['name']=='Erika Berger')
    output=deepcopy(scenario[1]);entity=output['entities'][0]
    entity.update(name='Jan Bublanski',match=key,match_reason='Both are police officers in the same investigation',
                  evidence=[{'passage':'p3','quote':'Erika Berger spoke French.'}])
    records=validate_window(output,scenario[0],'w2',known)
    assert records['entities'][0]['id']!=first['entities'][0]['id']


def test_identity_match_allows_a_shared_name_token(scenario):
    first=accepted(scenario);known=candidates(scenario[0],[first])
    key=next(k for k,v in known.items() if v['name']=='Erika Berger')
    output=deepcopy(scenario[1]);entity=output['entities'][0]
    entity.update(name='Berger',match=key,match_reason='Surname plus the French-speaking context',
                  evidence=[{'passage':'p3','quote':'Erika Berger spoke French.'}])
    records=validate_window(output,scenario[0],'w2',known)
    assert records['entities'][0]['id']==first['entities'][0]['id']


def test_names_only_do_not_establish_cross_window_identity(scenario):
    first=accepted(scenario);known=candidates(scenario[0],[first])
    key=next(k for k,v in known.items() if v['name']=='Erika Berger')
    output=deepcopy(scenario[1]);output['entities'][0].update(match=key,match_reason='same name',evidence=[{'passage':'p2','quote':'Erika Berger'}])
    other=validate_window(output,scenario[0],'w2',known)
    assert other['entities'][0]['id']!=first['entities'][0]['id']
    output['entities'][0]['match']='k999'
    with pytest.raises(IncompleteWindow):validate_window(output,scenario[0],'w2',known)
    request=extraction_request('model',scenario[0],known)
    assert 'entity_id' not in request['messages'][1]['content']


def test_tools_use_actual_evidence_not_fact_text_reconstruction(scenario):
    data=projected(scenario);remembered=[]
    state=SimpleNamespace(collection='fixture',question='ownership',remember=remembered.extend)
    with patch('app.retrieval.passages.passage_index',return_value=(scenario[0],list(scenario[0].values()))),patch('app.retrieval.entities.fact_sources',side_effect=AssertionError('legacy reconstruction')):
        card=tool_card(state,{'name':'Erika Berger','about':'ownership'},data)
        assert card['claims'][0]['support_passage_ids'][0] in ('source-5','source-6')
        links=tool_connections(state,{'person_a':'Erika Berger','person_b':'Millennium'},data)
        assert links['claims'] and all(c['attribution'] for c in links['claims'])
    assert remembered and remembered[0]['id'] in ('source-5','source-6')


class FakeProvider:
    def __init__(self,response):self.response=response;self.calls=0
    def check_identity(self):pass
    def extract(self,sources,known=None,timeout=None,retry_error=None):
        self.calls+=1
        return {'done':True,'done_reason':'stop','message':{'content':json.dumps(self.response)},'prompt_eval_count':1000,'eval_count':1000}


def build_args(scenario,tmp_path):
    return dict(sources=scenario[0],model={'provider':'ollama','name':'gemma4:26b','digest':'a'*64},collection='fixture',corpus='millennium',corpus_checksum='corpus-sha',root=tmp_path,provider=FakeProvider(scenario[1]),limits=Limits(3,200000,120,20_000_000))


def test_immutable_artifact_isolated_selection_checks(scenario,tmp_path):
    args=build_args(scenario,tmp_path);manifest=build(**args)
    m,data=load_artifact(manifest['artifact_id'],root=tmp_path,collection='fixture',corpus_checksum='corpus-sha')
    assert args['provider'].calls==1 and data['claims'] and (Path(m['path'])/'cards.json').exists()
    assert not (tmp_path/'entities.jsonl').exists()
    with pytest.raises(ValueError,match='immutable'):build(**args)
    with pytest.raises(ValueError):resolve_artifact('../file',root=tmp_path)
    with pytest.raises(ValueError):resolve_artifact(manifest['artifact_id'],root=tmp_path,collection='wrong')
    with pytest.raises(ValueError):resolve_artifact('ec1_'+'a'*64,root=tmp_path)
    (Path(m['path'])/'cards.json').write_text('{}')
    with pytest.raises(ValueError,match='checksum'):load_artifact(manifest['artifact_id'],root=tmp_path)


def test_budget_before_dispatch_and_exhausted_window_recorded(scenario,tmp_path):
    args=build_args(scenario,tmp_path);args['limits']=Limits(1,1,1,1)
    with pytest.raises(RuntimeError,match='budget'):build(**args)
    assert args['provider'].calls==0
    args=build_args(scenario,tmp_path);args['provider'].response={'complete':False,'entities':[],'claims':[]}
    with patch('app.entity_cards.build.time.sleep'):
        manifest=build(**args)
    assert args['provider'].calls==3
    assert manifest['state']=='complete' and len(manifest['failed_windows'])==1
    m,data=load_artifact(manifest['artifact_id'],root=tmp_path,collection='fixture',corpus_checksum='corpus-sha')
    assert data['failed_windows'] and data['claims']==[]


def test_successful_checkpoint_resume_without_another_call(scenario,tmp_path):
    args=build_args(scenario,tmp_path)
    with patch('app.entity_cards.build.merge_windows',side_effect=RuntimeError('test interruption')):
        with pytest.raises(RuntimeError):build(**args)
    assert args['provider'].calls==1
    assert build(**args)['state']=='complete' and args['provider'].calls==1


def test_request_grammar_limits_identity_matches_to_supplied_candidates(scenario):
    """The observed qwen failure: match="k2" invented when only k1 was supplied."""
    empty=extraction_request('gemma4:26b',scenario[0],known={})
    branches=empty['format']['properties']['entities']['items']['anyOf']
    assert branches and all('match' not in b['properties'] for b in branches)
    known={'k1':{'name':'Erika Berger','type':'person','context':['quote'],'details':[]}}
    request=extraction_request('gemma4:26b',scenario[0],known=known)
    branches=request['format']['properties']['entities']['items']['anyOf']
    match_branch=[b for b in branches if 'match' in b['properties']][0]
    assert match_branch['properties']['match']['enum']==['k1']
    body=json.loads(request['messages'][1]['content'])
    assert 'k1' in body['known_entities']


def test_retry_instruction_forbids_repeated_claims(scenario):
    """Observed Gemma loop: one claim repeated dozens of times until the output cap."""
    request=extraction_request('gemma4:26b',scenario[0],retry_error='incomplete/truncated provider output')
    body=json.loads(request['messages'][1]['content'])
    instruction=body['retry_instruction']
    assert 'incomplete/truncated provider output' in instruction
    assert 'exactly once' in instruction and 'never repeat' in instruction
    assert 'retry_instruction' not in json.loads(extraction_request('gemma4:26b',scenario[0])['messages'][1]['content'])


def test_interrupted_retry_resumes_with_last_validation_feedback(scenario,tmp_path):
    """A crash after dispatch must not drop the failure that the retry was meant to fix."""
    args=build_args(scenario,tmp_path)
    provider=FakeProvider({'complete':False,'entities':[],'claims':[]})
    real=provider.extract
    retry_errors=[]
    def extract(sources,known=None,timeout=None,retry_error=None):
        retry_errors.append(retry_error)
        if len(retry_errors)==2:
            raise RuntimeError('simulated interruption after dispatch')
        if len(retry_errors)==3:
            provider.response=scenario[1]
        return real(sources,known,timeout,retry_error)
    provider.extract=extract;args['provider']=provider
    with patch('app.entity_cards.build.time.sleep'):
        with pytest.raises(RuntimeError,match='simulated interruption'):build(**args)
        assert retry_errors==[None,'extraction marked incomplete']
        assert build(**args)['state']=='complete'
    assert retry_errors==[None,'extraction marked incomplete','extraction marked incomplete']


@pytest.mark.parametrize('model',['gemma4:26b','qwen3.6:35b','qwen3:8b','qwen4:35b-a3b'])
def test_same_model_contract_and_controls(scenario,model):
    response=SimpleNamespace(status_code=200,raise_for_status=lambda:None,json=lambda:{'done':True})
    with patch('app.entity_cards.provider.requests.post',return_value=response) as post:
        OllamaExtractor(model,'a'*64).extract(scenario[0])
    request=post.call_args.kwargs['json']
    assert request['model']==model and request['options']==GENERATION and request['think'] is False
    assert request['messages'][0]['content']==effective_prompt()
    assert request['format']['$id']=='urn:millennium:entity-claims-v2'


def test_visualization_ranges_topics_and_support(scenario):
    spec=importlib.util.spec_from_file_location('entity_visualization',Path('frontends/index-visualization/server.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    c=module.ArtifactCatalog.__new__(module.ArtifactCatalog)
    c.projected=projected(scenario);c.passages=scenario[0];c.spines={'fixture.epub':{'c14':0}}
    c.directory={e['key']:{'key':e['key'],'name':e['name']} for e in c.projected['cards']}
    payload=c.card(resolve_name(c.projected,'Erika Berger'))
    ownership=next(claim for claim in payload['claims'] if claim['property']=='ownership_share' and claim['value']==30)
    assert [r['id'] for r in ownership['support_references']]==['source-6']
    assert len(ownership['context_references'])==6
    assert c.references(['source-1'])[0]['paragraph_end']==132
    assert any('alleges' in r['qualification'] for r in payload['relationships'])


def test_visualization_selects_requested_entity_index():
    spec=importlib.util.spec_from_file_location('entity_visualization',Path('frontends/index-visualization/server.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    current,artifact=object(),object()
    key='ec2_'+'a'*64;catalogs={'current':current,key:artifact}
    assert module.select_catalog(catalogs,'current','')==('current',current)
    assert module.select_catalog(catalogs,'current','index='+key)==(key,artifact)
    with pytest.raises(module.UnknownIndex):
        module.select_catalog(catalogs,'current','index=missing')


def test_selected_artifact_cannot_trigger_general_index_builder():
    from app.indexing.passages import build_index
    from app.pipelines.config import ResolvedPipelineConfig
    with patch('app.indexing.passages._build_passage_index',side_effect=AssertionError('must not build')):
        with pytest.raises(RuntimeError):build_index(ResolvedPipelineConfig(entity_index='ec2_'+'a'*64))


def test_legacy_selection_unchanged(tmp_path):
    from app.pipelines.config import ResolvedPipelineConfig
    path=tmp_path/'legacy.json';path.write_text(json.dumps({'cards':[],'edges':[],'alias':{}}))
    with patch('app.indexing.entities.entity_cards_path',return_value=path):
        assert selected_cards('fixture',ResolvedPipelineConfig())['cards']==[]


def test_types_with_same_name_are_not_merged(scenario):
    other=deepcopy(scenario[1]['entities'][1]);other.update(id='e8',type='publication')
    scenario[1]['entities'].append(other)
    data=projected(scenario)
    assert resolve_name(data,'Millennium') is None
    assert len(data['names_index']['millennium'])==2


def test_alleged_alias_is_displayed_but_not_unqualified_lookup(scenario):
    scenario[1]['claims'][7]['attribution']={'mode':'allegation','speaker':'e4'}
    data=projected(scenario)
    assert resolve_name(data,'Falun') is None
    claim=next(c for c in data['claims'].values() if c['property']=='nickname')
    assert 'Malm alleges' in claim['qualification']


def test_index_cache_identity_tracks_artifact_not_scene(scenario,tmp_path,monkeypatch):
    from app.pipelines.resolver import resolve
    from app.pipelines.execution_identity import execution_identity
    from app.answering.cache_identity import answer_cache_identity
    from app.indexing.scenes import scene_collection
    monkeypatch.setenv('EXPERIMENT_DATA_DIR',str(tmp_path))
    legacy=resolve('v2.24')
    args=build_args(scenario,tmp_path/'millennium')
    args.update(collection=legacy.index['collection'],corpus_checksum=legacy.corpus_checksum)
    manifest=build(**args)
    run=resolve('v2.24',{'entity_index':manifest['artifact_id']})
    assert run.derived and run.pipeline_id!=legacy.pipeline_id
    assert execution_identity(run)['entity_index']==manifest['artifact_id']
    assert answer_cache_identity('Who?',run,run.index['collection'])!=answer_cache_identity('Who?',legacy,legacy.index['collection'])
    assert scene_collection(run.index['collection'],run.config)==scene_collection(legacy.index['collection'],legacy.config)
    assert selected_cards(run.index['collection'],run.config)['manifest']['artifact_id']==manifest['artifact_id']
    with pytest.raises(ValueError):resolve('v2.24',{'entity_index':'ec2_'+'0'*64})


def test_legacy_snapshots_and_prompt_catalog_unchanged():
    import hashlib
    matrix=json.loads(Path('docs/entity-cards/model-comparison/matrix.json').read_text())
    for item in matrix['protected_files']+matrix['reference_files']:
        assert hashlib.sha256(Path(item['path']).read_bytes()).hexdigest()==item['sha256']


def test_shared_tools_take_structured_path_and_preserve_labels(scenario):
    from app.agent.tools.entities import _tool_entity_card,_tool_find_connections
    from app.agent.tools.coverage import _coverage_people
    from app.agent.tools.scenes import _alias_variants
    from app.agent.tools.accounts import _tool_true_account
    data=projected(scenario)
    assert data['format']=='entity-claims-v2'
    state=SimpleNamespace(collection='fixture',config=None,question='Did Erika Berger know Lars Faulsson?',evidence={},order=[],remember=lambda rows:None)
    with patch('app.agent.tools.entities.selected_cards',return_value=data),patch('app.retrieval.passages.passage_index',return_value=(scenario[0],list(scenario[0].values()))):
        assert _tool_entity_card(state,{'name':'Erika Berger'})['claims']
        assert _tool_find_connections(state,{'person_a':'Erika Berger','person_b':'Millennium'})['claims']
    with patch('app.agent.tools.coverage.selected_cards',return_value=data):
        assert 'Erika Berger' in _coverage_people(state,'Erika Berger')
    with patch('app.agent.tools.scenes.selected_cards',return_value=data):
        assert 'Falun' in _alias_variants(state,'Lars Faulsson')
    queries=[]
    with patch('app.agent.tools.accounts.selected_cards',return_value=data),patch('app.agent.tools.accounts._semantic_rows',side_effect=lambda state,q,k: queries.append(q) or []),patch('app.agent.tools.accounts._scene_points',return_value=([],None)):
        _tool_true_account(state,{'person':'Erika Berger','other_person':'Lars Faulsson','event':'met'})
    assert queries and all('entity_' not in q for q in queries)


def test_answering_card_does_not_dump_all_facts(scenario):
    data=projected(scenario)
    state=SimpleNamespace(collection='fixture',question='ownership',remember=lambda rows:None)
    with patch('app.retrieval.passages.passage_index',return_value=(scenario[0],list(scenario[0].values()))):
        result=tool_card(state,{'name':'Erika Berger'},data)
    assert 'facts' not in result and 'members' not in result and 'claim_ids' not in result
    assert len(result['claims'])<=8 and all(c['evidence'] for c in result['claims'])


def test_unknown_qualification_is_not_replaced_with_narration(scenario):
    scenario[1]['claims'][0]['attribution']={'mode':'unknown'}
    claim=accepted(scenario)['claims'][0]
    assert claim['attribution']['mode']=='unknown' and claim['attribution']['asserted_by'] is None
    assert 'Unknown attribution' in merge_windows([accepted(scenario)])['claims'][0]['qualification']


def test_resolved_entity_accepts_explicit_null_reason(scenario):
    scenario[1]['entities'][0]['unresolved'] = None
    assert accepted(scenario)['entities'][0]['label'] == scenario[1]['entities'][0]['name']


@pytest.mark.parametrize('reason', ['none', 'null', 'unknown', 'N/A'])
def test_placeholder_unresolved_reason_requires_retry(scenario, reason):
    scenario[1]['entities'][0]['unresolved'] = reason
    with pytest.raises(IncompleteWindow):
        accepted(scenario)


@pytest.mark.parametrize('record,field,value', [('entities', 'match', 'k1'), ('claims', 'object', 'e2')])
def test_schema_rejects_unpaired_fields(scenario, record, field, value):
    from jsonschema import Draft202012Validator
    payload = deepcopy(scenario[1])
    item = payload[record][0]
    item.pop('relation', None)
    item.pop('object', None)
    item[field] = value
    assert list(Draft202012Validator(schema()).iter_errors(payload))


def test_retry_receives_structural_failure(scenario, tmp_path):
    class RecoveringProvider(FakeProvider):
        def extract(self, sources, known=None, timeout=None, retry_error=None):
            if self.calls == 0:
                self.calls += 1
                return {'done': True, 'message': {'content': json.dumps({'complete': False, 'entities': [], 'claims': []})}}
            assert retry_error == 'extraction marked incomplete'
            return super().extract(sources, known, timeout)
    args = build_args(scenario, tmp_path)
    args['provider'] = RecoveringProvider(scenario[1])
    with patch('app.entity_cards.build.time.sleep'):
        assert build(**args)['state'] == 'complete'


def test_lenient_validation_drops_dangling_claims(scenario):
    """Observed failure: claims without entities; the window is unusable only for those claims."""
    payload = deepcopy(scenario[1])
    payload['claims'][0]['subject'] = 'e99'
    window = validate_window(payload, scenario[0], 'w-dangling', strict=False)
    assert all(c['subject'] != 'e99' for c in window['claims'])
    assert any(i['error'].startswith('dangling entity ID') for i in window['invalid'])


def test_build_records_failed_window_and_continues(scenario, tmp_path):
    """One hopeless window must not discard hours of completed extraction."""
    args = build_args(scenario, tmp_path)
    args['provider'] = FakeProvider({'complete': False, 'entities': [], 'claims': []})
    with patch('app.entity_cards.build.time.sleep'):
        manifest = build(**args)
    assert manifest['state'] == 'complete' and manifest['failed_windows']
    m, data = load_artifact(manifest['artifact_id'], root=tmp_path, collection='fixture', corpus_checksum='corpus-sha')
    assert data['failed_windows'] and data['claims'] == []


def test_generation_schema_rejects_object_only_without_dependent_required(scenario):
    """Grammar backends need structural alternatives, not dependentRequired."""
    from jsonschema import Draft7Validator
    payload = deepcopy(scenario[1])
    payload['claims'] = [{
        'subject': 'e1', 'property': 'relation', 'value': 'calls', 'object': 'e2',
        'attribution': {'mode': 'narration'}, 'assessment': 'supported',
        'evidence': [{'passage': 'p1', 'quote': 'Good morning, Frank'}],
    }]
    # Draft 7 ignores the newer dependentRequired keyword, as grammar generation
    # does. The observed Gemma output must still be structurally impossible.
    assert not Draft7Validator(schema()).is_valid(payload)
    payload['claims'][0]['relation'] = 'calls'
    assert Draft7Validator(schema()).is_valid(payload)
    del payload['claims'][0]['relation']
    del payload['claims'][0]['object']
    assert Draft7Validator(schema()).is_valid(payload)


def test_generation_schema_rejects_match_without_reason(scenario):
    """The observed Gemma output paired a match without a reason; grammar ignores dependentRequired."""
    from jsonschema import Draft7Validator
    payload = deepcopy(scenario[1])
    entity = payload['entities'][0]
    entity['match'] = 'k1'
    assert not Draft7Validator(schema()).is_valid(payload)
    entity['match_reason'] = 'distinguishing context in the passage'
    assert Draft7Validator(schema()).is_valid(payload)
    entity.pop('match')
    assert not Draft7Validator(schema()).is_valid(payload)


def test_schema_requires_a_value_or_a_connection(scenario):
    """Observed qwen output: connection-like properties with a null value, never a relation."""
    from jsonschema import Draft7Validator, Draft202012Validator
    payload = deepcopy(scenario[1])
    claim = payload['claims'][0]
    claim.pop('relation', None)
    claim.pop('object', None)
    claim.update(property='editor_of', value=None)
    for validator in (Draft202012Validator, Draft7Validator):
        assert not validator(schema()).is_valid(payload)
    claim.update(relation='employment', object='e2', property='role', value=None)
    for validator in (Draft202012Validator, Draft7Validator):
        assert validator(schema()).is_valid(payload)


@pytest.mark.parametrize('value', ['e4', 'e999'])
def test_entity_ids_cannot_be_literal_property_values(scenario, value):
    payload = deepcopy(scenario[1])
    claim = payload['claims'][0]
    claim.pop('relation', None)
    claim.pop('object', None)
    claim.update(property='lives_at', value=value)
    with pytest.raises(IncompleteWindow, match='entity ID.*relation and object'):
        validate_window(payload, scenario[0], 'w-literal-id')


def test_entity_id_relation_is_rejected_as_a_claim_defect(scenario):
    """Observed qwen output: relation echoes the object's entity ID, which is not a predicate."""
    payload = deepcopy(scenario[1])
    claim = payload['claims'][0]
    claim.update(property='role', value='leader', relation='e2', object='e2')
    window = validate_window(payload, scenario[0], 'w-relation-id')
    assert not window['claims'][0]['accepted']
    assert any('relation' in item['error'] and 'entity ID' in item['error'] for item in window['invalid'])
    assert any(c['accepted'] for c in window['claims'][1:])


def test_lenient_validation_rejects_only_the_mistyped_claim(scenario):
    payload = deepcopy(scenario[1])
    claim = payload['claims'][0]
    claim.pop('relation', None)
    claim.pop('object', None)
    claim.update(property='lives_at', value='e4')
    window = validate_window(payload, scenario[0], 'w-lenient', strict=False)
    rejected = [c for c in window['claims'] if not c['accepted']]
    assert [c['property'] for c in rejected] == ['lives_at'] and rejected[0]['value'] == 'e4'
    assert any(item['error'].startswith('entity ID in value') for item in window['invalid'])
    assert any(c['accepted'] for c in window['claims'])


def test_lenient_validation_still_rejects_structural_errors(scenario):
    payload = deepcopy(scenario[1])
    payload['entities'].append(deepcopy(payload['entities'][0]))
    with pytest.raises(IncompleteWindow, match='duplicate entity IDs'):
        validate_window(payload, scenario[0], 'w-lenient-duplicate', strict=False)


def test_final_attempt_rejects_mistyped_claim_instead_of_failing_window(scenario, tmp_path):
    payload = deepcopy(scenario[1])
    claim = payload['claims'][0]
    claim.pop('relation', None)
    claim.pop('object', None)
    claim.update(property='lives_at', value='e4')
    args = build_args(scenario, tmp_path)
    args['provider'] = FakeProvider(payload)
    with patch('app.entity_cards.build.time.sleep'):
        manifest = build(**args)
    assert manifest['state'] == 'complete' and args['provider'].calls == 3
    m, data = load_artifact(manifest['artifact_id'], root=tmp_path, collection='fixture', corpus_checksum='corpus-sha')
    assert any(c['property'] == 'lives_at' and c['value'] == 'e4' for c in data['rejected'])
    assert any('entity ID in value' in item['error'] for item in data['invalid'])
    assert data['claims']
