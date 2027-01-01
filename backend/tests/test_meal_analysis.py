import io
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from app.main import create_app
from app.services import meals, media, coach
from app.store.memory import demo_store, Snapshot

ESTIMATE = dict(calories=600, caloriesLow=400, caloriesHigh=900, proteinG=30, carbsG=70, fatG=20, explanation='Approximate portions.')
def photo():
    output = io.BytesIO(); Image.new('RGB', (30, 20), 'red').save(output, format='JPEG'); return output.getvalue()
def fixture(tmp_path):
    store = media.PrivateMediaStore(media.MemoryObjects())
    store.upload('local-development', 'a'*32, photo(), 'image/jpeg', 'health', None)
    return store, TestClient(create_app(demo_store(tmp_path/'overlay.json'), media_store=store))
def test_selected_only_owned_health_photos(tmp_path):
    store, _ = fixture(tmp_path)
    result = meals.selected_photos(store, 'local-development', ['a'*32])
    assert len(result) == 1 and set(result[0]) == {'mediaType','data'}
    for owner, ids in [('other-owner', ['a'*32]), ('local-development', ['a'*32]*2), ('local-development', ['b'*32])]:
        with pytest.raises(media.MediaError): meals.selected_photos(store, owner, ids)
    store.upload('local-development', 'c'*32, photo(), 'image/jpeg', 'thought', None)
    with pytest.raises(media.MediaError): meals.selected_photos(store, 'local-development', ['c'*32])
def test_explicit_analysis_and_failure_leave_logs_unchanged(tmp_path, monkeypatch):
    store, client = fixture(tmp_path)
    monkeypatch.setenv('COACH_ENABLED','true')
    calls=[]
    async def analyze(photos, caption):
        calls.append((photos, caption)); return ESTIMATE
    monkeypatch.setattr(meals,'analyze',analyze)
    before = client.get('/api/notes').json()['notes']
    assert client.post('/api/meal-analysis',json={'mediaIds':['a'*32], 'caption':'Synthetic meal'}).json() == ESTIMATE
    assert calls[0][1] == 'Synthetic meal'
    assert client.get('/api/notes').json()['notes'] == before
    assert client.post('/api/meal-analysis',json={'mediaIds':[]}).status_code == 422
    async def fail(*_): raise coach.CoachUnavailable()
    monkeypatch.setattr(meals,'analyze',fail)
    assert client.post('/api/meal-analysis',json={'mediaIds':['a'*32]}).status_code == 503
    assert client.get('/api/notes').json()['notes'] == before
    assert store.get('local-development','a'*32)[1]
def test_estimate_range_validation():
    for change in [dict(calories=-1), dict(caloriesLow=700), dict(caloriesHigh=500), dict(proteinG=float('nan'))]:
        with pytest.raises(ValueError): meals.MealEstimate(**(ESTIMATE|change))
def test_coach_only_gets_reviewed_numeric_estimates():
    def note(source='photo-estimate-reviewed', **extra):
        return dict(kind='meal',date='2026-11-08',body='PRIVATE CAPTION',data=dict(calories=600, proteinG=30, nutritionSource=source, mediaIds=['PRIVATE-ID']),**extra)
    snapshot=Snapshot({'asOf':'2026-11-08','notes':[note(), note('manual'),note(deleted=True)]}, sample=False)
    context=meals.nutrition_context(snapshot)
    assert context['entries']==[{'date':'2026-11-08','calories':600,'proteinG':30}]
    assert 'PRIVATE' not in str(context)
def test_analysis_requires_auth_before_processing(tmp_path, monkeypatch):
    monkeypatch.setenv('AUTH_REQUIRED', 'true')
    monkeypatch.setenv('ALLOWED_EMAIL', 'athlete@example.com')
    _, client = fixture(tmp_path)
    assert client.post('/api/meal-analysis', json={'mediaIds':['a'*32]}).status_code == 401

def test_text_only_analysis_requires_description(tmp_path, monkeypatch):
    _, client = fixture(tmp_path)
    monkeypatch.setattr(coach, 'enabled', lambda: True)
    seen = []
    async def analyze(photos, caption):
        seen.append((photos, caption))
        return ESTIMATE
    monkeypatch.setattr(meals, 'analyze', analyze)
    assert client.post('/api/meal-analysis', json={'mediaIds': [], 'caption': 'Two eggs'}).status_code == 200
    assert seen == [([], 'Two eggs')]
    assert client.post('/api/meal-analysis', json={'mediaIds': [], 'caption': '  '}).status_code == 422
