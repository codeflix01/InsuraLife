"""Integration checks for the strictly synthetic InsuraLife educational workflow."""
import os
import tempfile
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Must be set before importing main.py (which initializes the SQLite demo DB).
_state = tempfile.TemporaryDirectory(prefix='insuralife-test-')
os.environ['INSURALIFE_STATE_DIR'] = _state.name
os.environ['INSURALIFE_JWT_SECRET'] = 'tests-only-temporary-jwt-secret-minimum-32-chars'

from fastapi.testclient import TestClient
from main import app
from verification import inspect_document
from retrieval import retrieve, answer

SAMPLES = Path(__file__).resolve().parents[2] / 'sample-reports'
client = TestClient(app)


def token(username='customer'):
    reply = client.post('/api/login', json={'username': username, 'password': 'Demo@123'})
    assert reply.status_code == 200, reply.text
    return reply.json()['token']


def header(username='customer'):
    return {'Authorization': f'Bearer {token(username)}'}


def upload(filename, purpose='baseline'):
    path = SAMPLES / filename
    with path.open('rb') as source:
        return client.post('/api/reports/upload', headers=header(), data={'purpose': purpose},
                           files={'file': (filename, source, 'application/octet-stream')})


def test_document_evidence_classifications():
    expected = {
        '01_verified_baseline.pdf': 'SOURCE_VERIFIED',
        '02_verified_heart_event.pdf': 'SOURCE_VERIFIED',
        '03_blank_sheet.pdf': 'INVALID_DOCUMENT',
        '04_unregistered_issuer.pdf': 'UNVERIFIABLE',
        '05_tampered_baseline.pdf': 'SUSPICIOUS',
        '06_word_unverifiable.docx': 'UNVERIFIABLE',
    }
    for filename, status in expected.items():
        result = inspect_document((SAMPLES / filename).read_bytes(), filename)
        assert result['status'] == status, filename
    # The blank fixture must actually have no selectable page text, not merely
    # a fake medical-record page with an educational header.
    import fitz
    with fitz.open(SAMPLES / '03_blank_sheet.pdf') as pdf:
        assert len(pdf) == 1
        assert pdf[0].get_text('text').strip() == ''
        assert pdf[0].get_images(full=True) == []


def test_risk_and_claim_workflow():
    reset = client.post('/api/reset', headers=header())
    assert reset.status_code == 200, reset.text
    baseline = upload('01_verified_baseline.pdf')
    assert baseline.status_code == 200, baseline.text
    assert baseline.json()['verification']['status'] == 'SOURCE_VERIFIED'
    assert baseline.json()['risk']['score'] is not None
    bad = upload('05_tampered_baseline.pdf')
    assert bad.status_code == 200
    assert bad.json()['verification']['status'] == 'SUSPICIOUS'
    assert bad.json()['risk'] is None
    event = upload('02_verified_heart_event.pdf', 'event')
    assert event.status_code == 200, event.text
    assert event.json()['verification']['status'] == 'SOURCE_VERIFIED'
    assert event.json()['risk']['score'] > baseline.json()['risk']['score']
    assert event.json()['decision']['status'] == 'SCHEDULE_FOR_RENEWAL'
    assert event.json()['decision']['binding_offer'] is False
    dashboard = client.get('/api/dashboard', headers=header())
    assert dashboard.status_code == 200
    assert len(dashboard.json()['risk_history']) == 2
    claim = client.post('/api/claims', headers=header(), json={'document_id': event.json()['document_id'], 'amount': 350000})
    assert claim.status_code == 200, claim.text
    assert claim.json()['claim_paid'] is False
    assert claim.json()['status'] == 'EXCEPTION_REVIEW'
    assert client.get('/api/reports/' + event.json()['document_id'] + '/download', headers=header()).status_code == 200
    assert client.get('/api/reports/' + event.json()['document_id'] + '/download', headers=header('insurer')).status_code == 200


def test_auth_and_insurer_access_controls():
    assert client.get('/api/dashboard').status_code in (401, 403)
    assert client.get('/api/insurer/queue', headers=header()).status_code == 403
    assert client.post('/api/reports/upload', headers=header('insurer'), data={'purpose': 'baseline'}, files={'file': ('a.pdf', b'%PDF-foo')}).status_code == 403
    q = client.get('/api/insurer/queue', headers=header('insurer'))
    assert q.status_code == 200
    assert 'documents' in q.json()


def test_rag_and_callback():
    docs = retrieve('Can my premium increase because I made a claim?')
    assert docs, 'Approved policy knowledge should be indexed for retrieval'
    reply = client.post('/api/chat', headers=header(), json={'question': 'Why did my coverage review get scheduled?'})
    assert reply.status_code == 200
    assert reply.json()['sources'] or reply.json()['method'] == 'grounded_fallback'
    response = client.post('/api/support', headers=header(), json={'phone': '+91 9000000000', 'message': 'Please explain the decision'})
    assert response.status_code == 200, response.text
    assert response.json()['status'] == 'REQUESTED'


def test_replayed_event_does_not_raise_risk_twice():
    assert client.post('/api/reset', headers=header()).status_code == 200
    assert upload('01_verified_baseline.pdf').status_code == 200
    first_event = upload('02_verified_heart_event.pdf', 'event')
    assert first_event.status_code == 200
    before=client.get('/api/dashboard', headers=header()).json()
    assert len(before['risk_history']) == 2
    replay = upload('02_verified_heart_event.pdf', 'event')
    assert replay.status_code == 409, replay.text
    after=client.get('/api/dashboard', headers=header()).json()
    assert len(after['risk_history']) == 2
    assert after['risk_history'][-1]['score'] == before['risk_history'][-1]['score']


def test_wrong_report_purpose_cannot_change_health_risk():
    assert client.post('/api/reset', headers=header()).status_code == 200
    initial = upload('01_verified_baseline.pdf')
    assert initial.status_code == 200
    mismatch = upload('01_verified_baseline.pdf', 'event')
    assert mismatch.status_code == 200
    assert mismatch.json()['verification']['status'] == 'SUSPICIOUS'
    assert mismatch.json()['risk'] is None
    current = client.get('/api/dashboard', headers=header()).json()
    assert len(current['risk_history']) == 1


def test_unverifiable_claim_gets_evidence_followup_not_denial():
    assert client.post('/api/reset', headers=header()).status_code == 200
    unknown = upload('04_unregistered_issuer.pdf', 'claim')
    assert unknown.status_code == 200
    triage = client.post('/api/claims', headers=header(), json={
        'document_id':unknown.json()['document_id'], 'amount':220000
    })
    assert triage.status_code == 200
    assert triage.json()['status']=='EVIDENCE_FOLLOW_UP'
    assert triage.json()['claim_paid'] is False
