import json
from datetime import datetime, timezone
from fastapi.testclient import TestClient
from app.main import create_app
from app.store.memory import demo_store
from app.store.profiles import ProfileStore
from app.store.conversations import ConversationStore, ConversationConflict
from app.services import coach
from app.services.request_clock import request_clock
from app.services.plan_requests import explicit_constraints, apply_constraints
from app.domain.plan_preferences import PlanPreferences
from app.services.views import plan_view
import pytest


def test_private_conversation_versions_and_account_isolation(tmp_path):
    training=demo_store(tmp_path/'data.json')
    store=ConversationStore(ProfileStore(training))
    store.save('account-a',0,{'turns':[{'role':'user','text':'Synthetic draft'}]})
    assert store.read('account-b')['turns']==[]
    assert ConversationStore(ProfileStore(training)).read('account-a')['version']==1
    with pytest.raises(ConversationConflict):store.save('account-a',0,{'turns':[]})

def test_half_marathon_tomorrow_forty_miles_retains_dated_intent(tmp_path):
    clock=request_clock('America/Sao_Paulo','UTC',datetime(2026,11,9,0,30,tzinfo=timezone.utc))
    constraints=explicit_constraints('I want to do a half marathon tomorrow and be around 40 miles',clock)
    assert constraints['weekOffset']==1
    preferences=PlanPreferences.model_validate(apply_constraints({'mileageMiles':30,'weekFeel':'recovery'},constraints)).model_dump()
    assert preferences['mileageMiles']==40
    assert preferences['datedRunMiles']['2026-11-09']==pytest.approx(13.1094,abs=.001)
    snapshot=demo_store(tmp_path/'data.json').snapshot();snapshot.as_of='2026-11-08';snapshot.sleep=[];snapshot.load=[];snapshot.activities=[]
    plan=plan_view(snapshot,preferences,week_offset=1)
    assert plan['targetMiles']==40
    monday=plan['days'][0]
    assert monday['date']=='2026-11-09'
    assert sum(s.get('distanceMeters',0) for s in monday['sessions'] if s['sport']=='running')/1609.344==pytest.approx(13.1094,abs=.01)

def test_conversation_restores_and_retries_do_not_duplicate(tmp_path,monkeypatch):
    app=create_app(demo_store(tmp_path/'data.json'));client=TestClient(app)
    monkeypatch.setattr(coach,'enabled',lambda:True);monkeypatch.setattr(coach,'service_origin',lambda:'https://example.test')
    calls=[]
    async def ask(question,context,origin):
        calls.append(context)
        return {'answer':json.dumps({'answer':'Synthetic draft','preferences':{'mileageMiles':40}}),'model':'test'}
    monkeypatch.setattr(coach,'ask',ask)
    body={'question':'Around 40 miles','proposePlan':True,'sessionVersion':0,'requestId':'12345678-1234-1234-1234-123456789012'}
    first=client.post('/api/coach',json=body);assert first.status_code==200
    again=client.post('/api/coach',json=body);assert again.status_code==200
    assert len(calls)==1
    loaded=client.post('/api/coach',json={'question':'load','action':'load'}).json()['session']
    assert loaded['version']==1 and len(loaded['turns'])==2
    assert loaded['reply']['preferences']['mileageMiles']==40
    assert loaded['revisions'][0]['constraints']['mileageMiles']==40
    assert loaded['revisions'][0]['draftVersion']==1
    assert app.state.store.snapshot().plan_preferences.get('mileageMiles')!=40

def test_explicit_acceptance_records_provenance_and_rejects_stale_draft(tmp_path):
    app=create_app(demo_store(tmp_path/'data.json'));client=TestClient(app)
    store=ConversationStore(app.state.profiles)
    preferences=PlanPreferences(mileageMiles=40).model_dump()
    store.save('local-development',0,{'turns':[],'reply':{'preferences':preferences,'proposal':{'requestConflict':False}}})
    body={**preferences,'conversationVersion':1,'weekOffset':0}
    assert client.post('/api/plan',json=body).status_code==200
    session=store.read('local-development')
    assert session['accepted'] and session['acceptances'][0]['draftVersion']==1
    assert session['acceptances'][0]['preferences']['mileageMiles']==40
    assert client.post('/api/plan',json=body).status_code==409

def test_conflicting_proposal_cannot_be_silently_accepted(tmp_path):
    app=create_app(demo_store(tmp_path/'data.json'));client=TestClient(app)
    store=ConversationStore(app.state.profiles);preferences=PlanPreferences(mileageMiles=40).model_dump()
    store.save('local-development',0,{'turns':[],'reply':{'preferences':preferences,'proposal':{'requestConflict':True}}})
    before=app.state.store.snapshot().plan_preferences.copy()
    assert client.post('/api/plan',json={**preferences,'conversationVersion':1}).status_code==409
    assert app.state.store.snapshot().plan_preferences==before


def test_acceptance_cannot_change_proposal_week(tmp_path):
    app=create_app(demo_store(tmp_path/'data.json'));client=TestClient(app)
    store=ConversationStore(app.state.profiles);preferences=PlanPreferences(mileageMiles=40).model_dump()
    store.save('local-development',0,{'weekOffset':1,'turns':[],'reply':{'preferences':preferences,'proposal':{'requestConflict':False}}})
    before=app.state.store.snapshot().plan_preferences.copy()
    assert client.post('/api/plan',json={**preferences,'conversationVersion':1,'weekOffset':0}).status_code==409
    assert app.state.store.snapshot().plan_preferences==before


def test_forced_constraints_only_fire_on_unmistakable_wording():
    clock=request_clock('America/Sao_Paulo','UTC',datetime(2026,11,12,19,0,tzinfo=timezone.utc))
    # Tomorrow is mentioned, but the half marathon isn't for tomorrow.
    assert explicit_constraints('No, keep the half marathon for the weekend. Tomorrow should be short',clock)=={}
    assert explicit_constraints('I want a half marathon this weekend. Tomorrow I will take it easy',clock)=={}
    # One run's distance is not the weekly total.
    assert explicit_constraints('Let me do about 8 miles tomorrow',clock)=={}
    assert explicit_constraints('I could do a long run of about 16 miles',clock)=={}
    assert explicit_constraints('This week I want to target about 40 miles',clock)=={'mileageMiles':40.0}
    assert explicit_constraints('Tomorrow I am running a half marathon',clock)['datedRunMiles']=={'2026-11-13':pytest.approx(13.1094,abs=.001)}
