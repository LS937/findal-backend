import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

BODY = {"message": "hi", "userId": "u1", "chatId": "c1"}


@pytest.fixture
def api(store, monkeypatch):
    import agent_updated
    calls = []

    def enqueue(func, **kwargs):
        calls.append((func, kwargs))
        return SimpleNamespace(id="job1")

    monkeypatch.setattr(agent_updated.queue, "enqueue", enqueue)
    client = TestClient(agent_updated.app)
    client.calls = calls
    return client


def events(response):
    return [json.loads(x[6:]) for x in response.text.splitlines() if x.startswith("data: ")]


@pytest.mark.parametrize("field", ["message", "userId", "chatId"])
def test_missing_field_is_rejected_and_not_queued(api, field):
    body = {k: v for k, v in BODY.items() if k != field}
    r = api.post("/chat", json=body)
    assert r.status_code == 422
    assert r.json()["detail"][0]["loc"] == ["body", field]
    assert api.calls == []


def test_null_user_is_rejected(api):
    assert api.post("/chat", json={**BODY, "userId": None}).status_code == 422


def test_chat_streams_events_in_order(api, store):
    sent = [{"type": "debug", "node": "winner"}, {"type": "token", "content": "नमस्ते"},
            {"type": "done", "final": "नमस्ते"}]
    for e in sent:
        store.add_event("job1", e)
    store.mark_complete("job1")
    r = api.post("/chat", json=BODY)
    assert r.headers["content-type"].startswith("text/event-stream")
    assert events(r) == sent


def test_chat_passes_the_request_to_the_worker(api, store):
    store.mark_complete("job1")
    api.post("/chat", json=BODY)
    func, kwargs = api.calls[0]
    assert func == "queue_setup.worker.process_query"
    assert (kwargs["message"], kwargs["user_id"], kwargs["chat_id"]) == ("hi", "u1", "c1")


def test_worker_error_reaches_the_client(api, store):
    store.set_error("job1", "boom")
    assert events(api.post("/chat", json=BODY)) == [{"type": "error", "message": "boom"}]


def test_crashed_job_reaches_the_client(api, monkeypatch):
    import agent_updated
    job = SimpleNamespace(is_failed=True, exc_info="worker died")
    monkeypatch.setattr(agent_updated.queue, "fetch_job", lambda _id: job)
    assert events(api.post("/chat", json=BODY)) == [{"type": "error", "message": "worker died"}]


def test_health(api):
    assert api.get("/health").json() == {"status": "healthy", "redis": "connected", "queue_size": 0}


def test_cors_allows_only_the_frontend(api):
    ok = api.get("/health", headers={"Origin": "http://localhost:3000"})
    bad = api.get("/health", headers={"Origin": "http://evil.example"})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "access-control-allow-origin" not in bad.headers
