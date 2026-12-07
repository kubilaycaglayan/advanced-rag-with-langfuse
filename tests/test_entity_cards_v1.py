"""Offline regression contract; every model call is mocked or forbidden."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.entity_cards.artifacts import checksum, load_artifact, resolve_artifact
from app.entity_cards.build import Limits, build, build_contract, estimate
from app.entity_cards.comparison import check_protected, variant_config, variants
from app.entity_cards.contract import GENERATION, digest, effective_prompt, stable_id
from app.entity_cards.merge import merge_windows
from app.entity_cards.provider import OllamaExtractor, ProviderConfigurationError
from app.entity_cards.readers import card_payload, project, resolve_name, selected_cards, tool_card, tool_connections
from app.entity_cards.validation import IncompleteWindow, source_inventory, validate_window

FIXTURE = Path(__file__).parent / 'fixtures/entity_cards/adversarial.json'


@pytest.fixture(autouse=True)
def no_network():
    with patch('socket.socket.connect', side_effect=AssertionError('offline tests must not use the network')):
        yield


@pytest.fixture
def scenario():
    fixture = json.loads(FIXTURE.read_text())
    return source_inventory(fixture['sources']), fixture['response']


def accepted(scenario, window='w1'):
    sources, response = scenario
    return validate_window(response, sources, window)


def data_for(scenario):
    return merge_windows([accepted(scenario)])


def projection(data, sources):
    return project({'artifact_id':'fixture', 'manifest_checksum':'fixture'}, data | {'sources':sources})


def test_final_member_support_is_not_context(scenario):
    data = data_for(scenario)
    ownership = next(c for c in data['claims'] if c['property'] == 'ownership_share' and c['time'] and c['value'] == 30)
    evidence = {e['id']:e for e in data['evidence']}
    assert [evidence[e]['passage_id'] for e in ownership['support']] == ['p6']
    assert ownership['extraction_context'] == ['p1','p2','p3','p4','p5','p6']
    assert ownership['manual_review'] == 'unreviewed'
    assert ownership['validation'] == 'source_valid'


def test_support_spanning_passages_and_pronoun_context(scenario):
    sources, response = scenario
    response['claims'][0]['support'].append(response['entities'][0]['mentions'][0])
    response['claims'][0]['context_passage_ids'] = ['p1']
    data = data_for(scenario)
    claim = next(c for c in data['claims'] if c['provenance'][0]['local_claim_id'] == 'c1')
    evidence = {e['id']:e for e in data['evidence']}
    assert {evidence[e]['passage_id'] for e in claim['support']} == {'p1','p6'}
    assert claim['context_passage_ids'] == ['p1']


@pytest.mark.parametrize('field,value', [('value',25), ('unit','fraction'), ('modality','possible'), ('negated',True),
 ('time',{'text':'2008','start':'2008','end':None,'certainty':'uncertain'})])
def test_qualified_claims_never_merge(scenario, field, value):
    base = accepted(scenario)
    other = deepcopy(base)
    other['claims'] = [deepcopy(base['claims'][0])]
    other['claims'][0][field] = value
    data = merge_windows([base,other])
    assert len(data['claims']) == len(base['claims']) + 1


def test_equivalent_claims_accumulate_evidence(scenario):
    base = accepted(scenario)
    other = deepcopy(base)
    other['claims'] = [deepcopy(base['claims'][0])]
    extra = other['claims'][0]['support'][0]
    other['claims'][0]['support'] = [base['entities'][0]['mention_evidence'][0]]
    data = merge_windows([base,other])
    merged = next(c for c in data['claims'] if c['provenance'][0]['local_claim_id'] == 'c1')
    assert extra in merged['support'] and len(merged['support']) == 2
    assert len(merged['provenance']) == 2


def test_allegations_keep_speaker_and_parent_qualification(scenario):
    base = accepted(scenario)
    base['claims'] = [c for c in base['claims'] if c['attribution']['mode'] == 'allegation']
    data = merge_windows([base])
    parent = data['relationships'][0]
    assert parent['allegation_only'] is True
    assert 'X alleges' in parent['qualification']
    assert 'Unattributed alleges' in parent['qualification']
    assert len(data['claims']) == 2
    assert all(c['attribution']['mode'] == 'allegation' for c in data['claims'])
    assert any(t['name'] == 'Work' for v in data['views'].values() for t in v['topics'])
    assert not any(t['name'] == 'Allegations' for v in data['views'].values() for t in v['topics'])


def test_facts_not_merged_with_allegations(scenario):
    base = accepted(scenario)
    allegation = deepcopy(base['claims'][0])
    allegation['attribution']['mode'] = 'allegation'
    base['claims'] = [base['claims'][0],allegation]
    data = merge_windows([base])
    assert len(data['claims']) == 2
    assert data['relationships'][0]['allegation_only'] is False


def test_distinct_employers_times_properties_other_and_names(scenario):
    data = data_for(scenario)
    employment = [c for c in data['claims'] if c['predicate'] == 'employment']
    assert len(employment) == 2
    assert len({c['object'] for c in employment}) == 2
    assert len({c['time']['text'] for c in employment}) == 2
    assert all(c['relationship_id'] is None for c in data['claims'] if c['kind'] == 'property')
    assert {'Identity','Skills','Work','Other'} <= {t['name'] for v in data['views'].values() for t in v['topics']}
    erika = next(e for e in data['entities'] if e['label'] == 'Erika Berger')
    assert erika['class'] == 'person'
    assert [n['usage'] for n in data['names'] if n['reference'] == erika['id']] == ['given_name']
    assert not any(e['label'] == 'Irene Nesser' for e in data['entities'])


def test_unknown_author_and_ambiguous_referents_not_invented(scenario):
    data = data_for(scenario)
    impersonation = next(c for c in data['claims'] if c['predicate'] == 'impersonates')
    assert impersonation['relationship_id'] is None
    assert impersonation['attribution']['apparent_author'] != impersonation['subject']
    assert impersonation['attribution']['established_author'] is None
    assert impersonation['attribution']['forgery'] == 'established'
    assert len([r for r in data['references'] if r['entity'] is None]) == 2
    assert not any(e['label'] == 'Alex' for e in data['entities'])


@pytest.mark.parametrize('change', ['id','source','offset','quote'])
def test_invalid_citations_retained_not_accepted_as_evidence(scenario, change):
    sources,response = scenario
    span = response['claims'][0]['support'][0]
    if change == 'id': span['passage_id'] = 'missing'
    if change == 'source': span['source_id'] = 'wrong'
    if change == 'offset': span['start'] += 1
    if change == 'quote': span['quote'] = 'invented quotation'
    window = accepted(scenario)
    assert window['invalid']
    claim = window['claims'][0]
    assert claim['accepted'] is False and claim['validation'] == 'unverified' and claim['support'] == []
    data = merge_windows([window])
    assert any(c['provenance'][0]['local_claim_id'] == 'c1' for c in data['rejected'])


@pytest.mark.parametrize('failure', ['complete','missing','dangling','duplicate','object','topic'])
def test_incomplete_or_malformed_windows_fail(scenario, failure):
    sources,response = scenario
    if failure == 'complete': response['complete'] = False
    if failure == 'missing': del response['claims']
    if failure == 'dangling': response['claims'][0]['subject'] = 'r999'
    if failure == 'duplicate': response['entities'].append(deepcopy(response['entities'][0]))
    if failure == 'object': response['claims'][0]['object'] = None
    if failure == 'topic': response['claims'][0]['topics'] = ['InventedBranch']
    with pytest.raises(IncompleteWindow): accepted(scenario)


def test_no_positive_parent_for_uncertainty_negation_or_unsupported(scenario):
    base = accepted(scenario)
    for c in base['claims']:
        c['modality'] = 'possible'
    assert merge_windows([base])['relationships'] == []
    for c in base['claims']: c['modality'],c['negated'] = 'asserted',True
    assert merge_windows([base])['relationships'] == []
    for c in base['claims']: c['negated'],c['support_assessment']['status'] = False,'uncertain'
    assert merge_windows([base])['relationships'] == []


def test_no_unsupported_shareholder_parent_from_employment(scenario):
    base = accepted(scenario)
    base['claims'] = [c for c in base['claims'] if c['predicate'] == 'employment']
    assert all(r['predicate'] == 'employment' for r in merge_windows([base])['relationships'])
    base['claims'][0]['predicate'] = 'shareholder_of'
    assert len(merge_windows([base])['relationships']) == 1


def test_display_rename_does_not_change_entity_claim_evidence_ids(scenario):
    first = data_for(scenario)
    scenario[1]['entities'][0]['label'] = 'New display label'
    second = data_for(scenario)
    for key in ('entities','claims','evidence','relationships'):
        assert {e['id'] for e in first[key]} == {e['id'] for e in second[key]}


def test_reviewed_identity_corrections_preserve_links(scenario):
    base = accepted(scenario)
    original = base['entities'][0]['id']
    canonical = stable_id('entity',{'reviewed':'Erika'})
    data = merge_windows([base],{original:canonical})
    assert data['redirects'][original] == canonical
    assert all(c['subject'] != original for c in data['claims'])
    assert len(data['evidence']) == len(base['evidence'])
    assert any(c['subject'] == canonical for c in data['claims'])
    with pytest.raises(ValueError,match='cyclic'): merge_windows([base],{original:original})


def test_same_name_does_not_merge_distinct_entities_or_guess(scenario):
    sources,response = scenario
    entity = deepcopy(response['entities'][0]);entity['id']='other';entity['mentions']=[response['claims'][0]['support'][0]]
    response['entities'].append(entity)
    data = data_for(scenario)
    projected = projection(data,sources)
    assert resolve_name(projected,'Erika Berger') is None
    assert len(projected['names_index']['erika berger']) == 2


def test_tool_evidence_first_no_legacy_source_reconstruction(scenario):
    sources,_ = scenario
    data = data_for(scenario)
    projected = projection(data,sources)
    state = SimpleNamespace(question='ownership',collection='fixture',remember=lambda rows: remembered.extend(rows))
    remembered=[]
    with patch('app.retrieval.passages.passage_index',return_value=(sources,list(sources.values()))), \
         patch('app.retrieval.entities.fact_sources',side_effect=AssertionError('must not reconstruct by text')):
        payload=tool_card(state,{'name':'Erika Berger','about':'ownership'},projected)
        assert payload['claims'][0]['support_passage_ids'] in [['p5'],['p6']]
        assert payload['claims'][0]['evidence']
        assert payload['manifest_checksum'] == 'fixture'
        connections=tool_connections(state,{'person_a':'Erika Berger','person_b':'Millennium'},projected)
        assert connections['claims']
        assert all('attribution' in c for c in connections['claims'])
        assert remembered[0]['id'] in {'p5','p6'}


class FakeProvider:
    def __init__(self, response): self.response=response;self.calls=0;self.checks=0
    def check_identity(self): self.checks += 1
    def extract(self, sources):
        self.calls+=1
        return {'done':True,'done_reason':'stop','message':{'content':json.dumps(self.response)},'prompt_eval_count':900,'eval_count':1600}


def build_args(scenario,tmp_path,provider=None):
    sources,response=scenario
    variant=variant_config('qwen3-8b')
    frozen=build_contract(sources,variant,'fixture','millennium','corpus-sha')
    return dict(sources=sources,variant=variant,collection='fixture',corpus='millennium',corpus_checksum='corpus-sha',
        root=tmp_path,provider=provider or FakeProvider(response),limits=Limits(3,200000,120,20_000_000),
        authorization={'phase_2_authorized':True,'build_contract':digest(frozen)})


def test_artifact_publish_select_missing_incompatible_tampered(scenario,tmp_path):
    kwargs=build_args(scenario,tmp_path)
    manifest=build(**kwargs)
    assert kwargs['provider'].calls == 1
    loaded,data=load_artifact(manifest['artifact_id'],collection='fixture',corpus_checksum='corpus-sha',root=tmp_path)
    assert loaded['state']=='complete' and data['claims']
    with pytest.raises(ValueError,match='collection mismatch'): resolve_artifact(manifest['artifact_id'],collection='wrong',root=tmp_path)
    with pytest.raises(ValueError,match='corpus content mismatch'): resolve_artifact(manifest['artifact_id'],corpus_checksum='wrong',root=tmp_path)
    with pytest.raises(ValueError,match='immutable'): build(**kwargs)
    with pytest.raises(ValueError): resolve_artifact('../elsewhere',root=tmp_path)
    with pytest.raises(ValueError,match='unknown'): resolve_artifact('ec1_'+'0'*64,root=tmp_path)
    path=Path(loaded['path'])/'claims.json';path.write_text('[]')
    with pytest.raises(ValueError,match='checksum mismatch'): load_artifact(manifest['artifact_id'],root=tmp_path)


def test_phase_gate_and_budget_before_dispatch(scenario,tmp_path):
    kwargs=build_args(scenario,tmp_path)
    kwargs['authorization']['phase_2_authorized']=False
    with pytest.raises(ValueError,match='authorization'):build(**kwargs)
    assert kwargs['provider'].calls==0
    kwargs=build_args(scenario,tmp_path)
    kwargs['limits']=Limits(1,1,1,1)
    with pytest.raises(RuntimeError,match='budget'):build(**kwargs)
    assert kwargs['provider'].calls==0


def test_failed_windows_retry_bounded_and_no_manifest(scenario,tmp_path):
    kwargs=build_args(scenario,tmp_path)
    kwargs['provider'].response={'entities':[]}
    with patch('app.entity_cards.build.time.sleep'), pytest.raises(IncompleteWindow,match='exhausted'):build(**kwargs)
    assert kwargs['provider'].calls==3
    assert not list(tmp_path.rglob('manifest.json'))
    with patch('app.entity_cards.build.time.sleep'), pytest.raises(IncompleteWindow):build(**kwargs)
    assert kwargs['provider'].calls==3 # resume never silently resets attempts
    raw=list(tmp_path.rglob('raw.jsonl'))[0].read_text()
    assert 'response' in raw and 'entities' in raw


def test_truncation_retry_then_resume_success_without_repeating_windows(scenario,tmp_path):
    kwargs=build_args(scenario,tmp_path)
    fake=kwargs['provider']
    original=fake.extract
    def truncated(sources):
        result=original(sources)
        if fake.calls==1:result['done_reason']='length'
        return result
    fake.extract=truncated
    with patch('app.entity_cards.build.time.sleep'): manifest=build(**kwargs)
    assert fake.calls==2 and manifest['windows']==1
    raw=[json.loads(line) for line in list(tmp_path.rglob('raw.jsonl'))[0].read_text().splitlines()]
    assert len([r for r in raw if r.get('status')=='dispatched'])==2


@pytest.mark.parametrize('variant',[v['id'] for v in variants()])
def test_all_four_model_routes_same_prompt_schema_and_settings(scenario,variant):
    config=variant_config(variant)
    provider=OllamaExtractor(config['model'],config['digest'])
    response=SimpleNamespace(status_code=200,raise_for_status=lambda:None,json=lambda:{'done':True},text='')
    with patch('app.entity_cards.provider.requests.post',return_value=response) as post:
        provider.extract(scenario[0])
    request=post.call_args.kwargs['json']
    assert request['model']==config['model'] and request['think'] is False
    assert request['options']==GENERATION
    assert request['messages'][0]['content']==effective_prompt()
    assert request['format']['$id']=='urn:millennium:entity-claims-v1'
    assert 'passage_id' in request['messages'][0]['content']


def test_variant_identity_separate_from_scenes_and_other_models(scenario):
    sources,_=scenario
    ids={digest(build_contract(sources,variant_config(v['id']),'fixture','millennium','corpus')) for v in variants()}
    assert len(ids)==4
    from app.pipelines.config import ResolvedPipelineConfig
    from app.indexing.scenes import scene_collection
    from dataclasses import replace
    config=ResolvedPipelineConfig()
    assert scene_collection('fixture',config)==scene_collection('fixture',replace(config,entity_index='ec1_'+'a'*64))
    assert 'entity_index' not in config.manifest()


def test_empty_validated_output_success(scenario):
    sources,response=scenario
    response.update(entities=[],references=[],names=[],claims=[])
    assert accepted(scenario)['claims']==[]


def test_protected_files_unchanged_and_effective_prompt_critical_check():
    assert check_protected()['status']=='unchanged'
    prompt=effective_prompt()
    assert 'CRITICAL' in prompt and 'EVERY extracted claim' in prompt
    assert 'not independent verification' in prompt
    assert 'model adjudication' not in prompt


def test_paragraph_range_export_and_ui_labels(scenario):
    path=Path('frontends/index-visualization/server.py')
    spec=importlib.util.spec_from_file_location('entity_visualization_tests',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    catalog=module.Catalog.__new__(module.Catalog)
    catalog.passages=scenario[0];catalog.spines={'fixture.epub':{'c14':0}}
    refs=catalog.references(['p1'])
    assert refs[0]['paragraph']==125 and refs[0]['paragraph_end']==127
    assert refs[0]['part']==1 and refs[0]['part_end']==1
    js=Path('frontends/index-visualization/static/entity-cards.js').read_text()
    assert 'Paragraphs ${start}–${end}' in js
    assert 'Extraction context (not all evidence)' in js
    assert '${subject} ${relation.predicate.replaceAll' in js and 'relation.qualification' in js


def test_partial_invalid_support_is_not_silently_reassessed(scenario):
    sources,response=scenario
    invalid=deepcopy(response['claims'][0]['support'][0]);invalid['quote']='wrong'
    response['claims'][0]['support'].append(invalid)
    window=accepted(scenario)
    claim=window['claims'][0]
    assert claim['support'] and claim['validation']=='partially_invalid' and not claim['accepted']
    assert claim['support_assessment']['status']=='supported' # kept distinct, not independent verification


def test_alias_allegation_keeps_qualification_and_cannot_resolve(scenario):
    sources,response=scenario
    alias_claim=next(c for c in response['claims'] if c['property']=='adopted_alias')
    alias_claim['attribution']['mode']='allegation'
    data=data_for(scenario)
    projected=projection(data,sources)
    assert resolve_name(projected,'Irene Nesser') is None
    assert next(n for n in data['names'] if n['usage']=='alias')['eligible_for_resolution'] is False
    assert any('alleges' in c['qualification'] for c in data['claims'] if c['property']=='adopted_alias')


def test_alias_requires_qualified_matching_claim(scenario):
    sources,response=scenario
    response['names'][1]['claim_id']=None
    with pytest.raises(IncompleteWindow,match='qualified'):accepted(scenario)


def test_apparent_sender_never_creates_authorship_parent(scenario):
    window=accepted(scenario)
    claim=deepcopy(window['claims'][0]);claim['predicate']='authored';claim['object']=window['entities'][4]['id']
    claim['attribution'].update(mode='document',apparent_author=claim['subject'],established_author=None,forgery='established')
    window['claims']=[claim]
    assert merge_windows([window])['relationships']==[]


def test_exact_numeric_unit_normalization(scenario):
    window=accepted(scenario)
    other=deepcopy(window);other['claims']=[deepcopy(window['claims'][0])]
    other['claims'][0]['value']=30.0;other['claims'][0]['unit']='%'
    assert len(merge_windows([window,other])['claims'])==len(window['claims'])


def test_pronoun_support_and_referent_context_preserved(scenario):
    sources,response=scenario
    row=sources['p6'];row['text']=row['text'].replace('Erika Berger owned 30','She owned 30',1)
    quote='She owned 30 percent of Millennium in 2007.'
    response['claims'][0]['support'][0].update(quote=quote,start=0,end=len(quote))
    response['claims'][0]['context_passage_ids']=['p1']
    window=accepted(scenario)
    assert window['claims'][0]['subject']==window['entities'][0]['id']
    assert window['claims'][0]['context_passage_ids']==['p1']
    assert window['claims'][0]['manual_review']=='unreviewed'


def test_registry_orphan_can_resume_publication_without_inference(scenario,tmp_path):
    kwargs=build_args(scenario,tmp_path)
    manifest=build(**kwargs)
    registry=tmp_path/'entity-card-artifacts/registry.json'
    registry.unlink()
    again=build(**kwargs)
    assert again==manifest and kwargs['provider'].calls==1
    assert resolve_artifact(manifest['artifact_id'],root=tmp_path)['state']=='complete'


def test_successful_checkpoint_resume_does_not_repeat_model_call(scenario,tmp_path):
    kwargs=build_args(scenario,tmp_path)
    real_merge=merge_windows
    with patch('app.entity_cards.build.merge_windows',side_effect=RuntimeError('simulated pre-publication failure')):
        with pytest.raises(RuntimeError,match='simulated'):build(**kwargs)
    assert kwargs['provider'].calls==1
    manifest=build(**kwargs)
    assert kwargs['provider'].calls==1 and manifest['state']=='complete'


def test_configuration_failure_stops_immediately_and_records_error(scenario,tmp_path):
    kwargs=build_args(scenario,tmp_path)
    def fail(sources):
        kwargs['provider'].calls+=1
        raise ProviderConfigurationError('authentication/configuration')
    kwargs['provider'].extract=fail
    with pytest.raises(ProviderConfigurationError):build(**kwargs)
    assert kwargs['provider'].calls==1
    assert 'authentication/configuration' in list(tmp_path.rglob('windows.jsonl'))[0].read_text()


def test_sample_preserves_noncontiguous_window_members(scenario):
    from app.entity_cards.build import windows_from_sources
    sources,_=scenario
    pin={'scope':'sample','sample':{'windows':[{'members':['p1','p2']},{'members':['p5','p6']}]}}
    windows=windows_from_sources(sources,pin)
    assert [list(w) for w in windows]==[['p1','p2'],['p5','p6']]


def test_run_selector_shared_through_tools_cache_identity_and_scene_identity(scenario,tmp_path,monkeypatch):
    from app.pipelines.resolver import resolve
    from app.answering.cache_identity import answer_cache_identity
    from app.indexing.scenes import scene_collection
    from app.pipelines.execution_identity import execution_identity
    monkeypatch.setenv('EXPERIMENT_DATA_DIR',str(tmp_path))
    legacy=resolve('v2.19')
    root=tmp_path/'millennium'
    kwargs=build_args(scenario,root)
    kwargs.update(collection=legacy.index['collection'],corpus_checksum=legacy.corpus_checksum)
    kwargs['authorization']['build_contract']=digest(build_contract(kwargs['sources'],kwargs['variant'],kwargs['collection'],'millennium',kwargs['corpus_checksum']))
    manifest=build(**kwargs)
    run=resolve('v2.19',{'entity_index':manifest['artifact_id']})
    selected=selected_cards(run.index['collection'],run.config)
    assert selected['manifest']['artifact_id']==manifest['artifact_id']
    assert run.derived and run.pipeline_id!=legacy.pipeline_id
    assert run.version_fields['entity_index_checksum']==selected['manifest']['manifest_checksum']
    assert execution_identity(run)['entity_index']==manifest['artifact_id']
    assert answer_cache_identity('Who?',run,run.index['collection'])!=answer_cache_identity('Who?',legacy,legacy.index['collection'])
    assert scene_collection(run.index['collection'],run.config)==scene_collection(legacy.index['collection'],legacy.config)
    with pytest.raises(ValueError,match='unknown'):resolve('v2.19',{'entity_index':'ec1_'+'0'*64})


def test_all_answering_helpers_use_selected_projection_labels(scenario):
    from app.agent.tools.accounts import _tool_true_account
    from app.agent.tools.coverage import _coverage_people
    from app.agent.tools.scenes import _alias_variants
    sources,_=scenario
    projected=projection(data_for(scenario),sources)
    state=SimpleNamespace(question='Did Erika Berger know Lisbeth Salander?',collection='fixture',config=None,evidence={},order=[])
    with patch('app.agent.tools.coverage.selected_cards',return_value=projected):
        people=_coverage_people(state,'Erika Berger')
        assert 'Erika Berger' in people and all(not p.startswith('entity_') for p in people)
    with patch('app.agent.tools.scenes.selected_cards',return_value=projected):
        assert 'Irene Nesser' in _alias_variants(state,'Lisbeth Salander')
    queries=[]
    def semantic(state,query,k):queries.append(query);return []
    with patch('app.agent.tools.accounts.selected_cards',return_value=projected), \
         patch('app.agent.tools.accounts._semantic_rows',side_effect=semantic), \
         patch('app.agent.tools.accounts._scene_points',return_value=([],None)):
        _tool_true_account(state,{'person':'Erika Berger','other_person':'Lisbeth Salander','event':'met'})
    assert queries and all('entity_' not in q for q in queries)


def test_legacy_reader_unchanged_when_selector_omitted(tmp_path):
    from app.pipelines.config import ResolvedPipelineConfig
    path=tmp_path/'legacy.json';path.write_text(json.dumps({'cards':[],'edges':[],'alias':{}}))
    with patch('app.indexing.entities.entity_cards_path',return_value=path):
        assert selected_cards('legacy',ResolvedPipelineConfig())['cards']==[]
    from app.indexing.entities import build_entity_cards
    with patch('app.indexing.entities.entity_cards_path',return_value=tmp_path/'missing.json'):
        with pytest.raises(RuntimeError,match='read-only'):build_entity_cards('legacy',ResolvedPipelineConfig(),None)


def test_request_budget_reserves_before_call_and_charges_retries(tmp_path):
    from app.entity_cards.budget import bounded_inference
    import requests
    response=SimpleNamespace(json=lambda:{'usage':{'prompt_tokens':2,'completion_tokens':1}})
    with patch('requests.sessions.Session.request',return_value=response) as request:
        with bounded_inference(tmp_path/'budget.json',Limits(1,100000,30,10_000_000),usd_cap=1):
            requests.post('https://api.openai.com/v1/responses',json={'model':'gpt-6-luna','input':'who','max_output_tokens':100})
            with pytest.raises(RuntimeError,match='budget'):
                requests.post('https://api.openai.com/v1/responses',json={'model':'gpt-6-luna','input':'who','max_output_tokens':100})
    assert request.call_count==1
    ledger=json.loads((tmp_path/'budget.json').read_text())
    assert ledger['requests']==1 and ledger['tokens']>=100 and ledger['usd']>0


def test_visualization_topics_and_allegation_parent_share_evidence(scenario):
    sources,_=scenario
    projected=projection(data_for(scenario),sources)
    spec=importlib.util.spec_from_file_location('entity_visualization_payload',Path('frontends/index-visualization/server.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    catalog=module.ArtifactCatalog.__new__(module.ArtifactCatalog)
    catalog.projected=projected;catalog.passages=sources;catalog.spines={'fixture.epub':{'c14':0}}
    catalog.directory={c['key']:{'key':c['key'],'name':c['name']} for c in projected['cards']}
    erika=resolve_name(projected,'Erika Berger')
    payload=catalog.card(erika)
    assert payload['format']=='entity-claims-v1'
    claim=next(c for c in payload['claims'] if c['property']=='ownership_share' and c['time'] and c['value']==30)
    assert [r['id'] for r in claim['support_references']]==['p6']
    assert len(claim['context_references'])==6
    assert any('alleges' in r['label'] for r in payload['relationships'])
    assert 'support_references' not in projected['claims'][claim['id']] # views do not mutate shared records


def test_strict_json_rejects_duplicate_keys_and_nonfinite_values():
    from app.entity_cards.validation import parse_response
    with pytest.raises(IncompleteWindow):parse_response('{"claims": [], "claims": []}')
    with pytest.raises(IncompleteWindow):parse_response('{"value": NaN}')


def test_name_usage_is_not_mislabeled_as_an_adopted_alias(scenario):
    projected=projection(data_for(scenario),scenario[0])
    erika=resolve_name(projected,'Erika Berger')
    card=card_payload(projected,erika)
    assert card['aliases']==[]
    assert any(n['usage']=='given_name' and n['text']=='Erika' for n in card['name_records'])
    identity=next(t for t in card['topics'] if t['name']=='Identity')
    assert identity['names']
    lisbeth=card_payload(projected,resolve_name(projected,'Lisbeth Salander'))
    assert lisbeth['aliases']==['Irene Nesser']


def test_evaluation_preparation_never_enqueues_or_calls_providers():
    from app.entity_cards.evaluation import prepare_evaluation
    with patch('app.experiments.store.enqueue',side_effect=AssertionError('must not enqueue')):
        prepared=prepare_evaluation({'condition':'cold','settings':{}},None)
    assert prepared['phase_2_authorized'] is False and len(prepared['evaluation_contract'])==64


def test_selected_artifact_never_calls_general_build(scenario):
    from app.indexing.passages import build_index
    from app.pipelines.config import ResolvedPipelineConfig
    config=ResolvedPipelineConfig(entity_index='ec1_'+'a'*64)
    with patch('app.indexing.passages._build_passage_index',side_effect=AssertionError('must not build')):
        with pytest.raises(RuntimeError,match='read-only'):build_index(config)


def test_authorship_distinction_is_visible_in_claim_text(scenario):
    projected=projection(data_for(scenario),scenario[0])
    claim=next(c for c in projected['claims'].values() if c['predicate']=='impersonates')
    assert 'apparent author: Erika Berger' in claim['text']
    assert 'established author: unknown' in claim['text']


@pytest.mark.parametrize('condition',['warm','cold'])
def test_evaluation_sequence_isolated_no_live_enqueue(tmp_path,condition):
    from app.entity_cards.evaluation import evaluate
    from app.entity_cards.build import atomic_json
    protocol={k:'frozen' for k in ('dataset_version','dataset_snapshot_sha256','evaluators_hash','evaluator_id',
                                  'pipeline_config_hash','agent_settings_hash','source_inventory_hash','scene_inventory_hash')}
    protocol.update(evaluator_models={'frozen':'models'},item_ids=['item-b','item-a'],condition=condition,evaluator_output_cap=4096,correctness_evaluator='answer_correctness_v2')
    run=SimpleNamespace(pipeline_id='fixture-derived',config=SimpleNamespace(entity_index_checksum=None),index={'collection':'fixture'})
    frozen={'protocol':protocol,'artifact_id':None,'pipeline_id':run.pipeline_id,'manifest_checksum':None}
    authorization={'phase_2_authorized':True,'evaluation_contract':digest(frozen)}
    executions=[]
    def execute(execution_id,**kwargs):
        assert kwargs['isolated_payload']['cache_mode']=='bypass'
        assert kwargs['output_root'].is_relative_to(tmp_path)
        executions.append(kwargs['isolated_payload']['item_ids'])
        return {'status':'completed'}
    def subprocess_run(command,**kwargs):
        request=json.loads(Path(command[-1]).read_text())
        assert request['authorization']==authorization
        assert request['payload']['cache_mode']=='bypass'
        executions.append(request['payload']['item_ids'])
        atomic_json(Path(request['result_path']),{'status':'completed'})
        return SimpleNamespace(returncode=0)
    with patch('app.pipelines.resolver.resolve',return_value=run), \
         patch('app.corpus_config.corpus_data_dir',return_value=tmp_path), \
         patch('app.experiments.execution.execute_execution',side_effect=execute), \
         patch('app.experiments.store.enqueue',side_effect=AssertionError('must not enqueue')), \
         patch('app.entity_cards.readers.selected_cards',return_value={'cards':[]}), \
         patch('app.retrieval.passages.passage_index',return_value=({},[])), \
         patch('app.entity_cards.evaluation.subprocess.run',side_effect=subprocess_run):
        results=evaluate(protocol,authorization,None,Limits(10,100000,30,10_000_000),1)
    assert len(results)==3
    assert executions==([['item-b','item-a']]*3 if condition=='warm' else [['item-b'],['item-a']]*3)


def test_review_contract_exports_match_actual_effective_schema():
    from app.entity_cards.contract import schema,WINDOW_SIZE
    root=Path('docs/entity-cards/review')
    assert (root/'effective-prompt.txt').read_text()==effective_prompt()
    assert json.loads((root/'schema.json').read_text())==schema()
    examples=json.loads((root/'schema-examples.json').read_text())
    sources=source_inventory(examples['sources'])
    for output in examples['examples'].values():validate_window(output,sources,'review-example')
    matrix=json.loads(Path('docs/entity-cards/model-comparison/matrix.json').read_text())
    assert matrix['extraction_contract']['context_length']==GENERATION['num_ctx']
    assert matrix['extraction_contract']['output_tokens']==GENERATION['num_predict']
    assert matrix['extraction_contract']['window']==WINDOW_SIZE
    assert matrix['execution_enabled'] is False and matrix['review_gate']['phase_2_authorized'] is False
