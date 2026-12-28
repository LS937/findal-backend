from contextlib import nullcontext
from types import SimpleNamespace

import pytest


class FakeGraph:
    def __init__(self, fail=False):
        self.fail = fail
        self.state = None

    async def astream(self, state, config, stream_mode):
        self.state = state
        yield "debug", {"payload": {"name": "winner"}}
        if self.fail:
            raise RuntimeError("llm down")
        for node, text in [("specs_fetch", "hidden"), ("winner", "Buy "), ("winner", "X")]:
            yield "messages", (SimpleNamespace(content=text), {"langgraph_node": node})


class FakeMemory:
    def __init__(self, broken=False):
        self.broken, self.saved, self.filters = broken, [], None

    def search(self, query, filters):
        self.filters = filters
        if self.broken:
            raise RuntimeError("qdrant down")
        return {"results": [{"id": "1", "memory": "likes Sony"}]}

    def add(self, messages, user_id):
        if self.broken:
            raise RuntimeError("qdrant down")
        self.saved.append((user_id, messages))


@pytest.fixture
def worker(store, monkeypatch):
    import queue_setup.worker as w
    monkeypatch.setattr(w.MongoDBSaver, "from_conn_string", lambda uri: nullcontext("cp"))
    monkeypatch.setattr(w, "get_current_job", lambda: SimpleNamespace(id="job1"))

    def setup(graph, memory):
        monkeypatch.setattr(w, "compile_graph_with_cp", lambda cp: graph)
        monkeypatch.setattr(w, "mem_client", memory)
        return w

    return setup


def test_streams_only_answer_nodes_and_saves_memory(worker, store):
    graph, memory = FakeGraph(), FakeMemory()
    worker(graph, memory).process_query("q", "u1", "c1")
    assert store.get_events("job1") == [
        {"type": "debug", "node": "winner"}, {"type": "token", "content": "Buy "},
        {"type": "token", "content": "X"}, {"type": "done", "final": "Buy X"}]
    assert store.is_complete("job1")
    assert memory.filters == {"user_id": "u1"}
    assert "likes Sony" in graph.state["memories"][0]
    assert memory.saved[0][0] == "u1"


def test_memory_outage_does_not_block_the_answer(worker, store):
    worker(FakeGraph(), FakeMemory(broken=True)).process_query("q", "u1", "c1")
    assert store.get_events("job1")[-1] == {"type": "done", "final": "Buy X"}


def test_failure_is_reported_and_reraised(worker, store):
    w = worker(FakeGraph(fail=True), FakeMemory())
    with pytest.raises(RuntimeError):
        w.process_query("q", "u1", "c1")
    assert store.get_error("job1") == "llm down"
    assert store.get_events("job1")[-1]["type"] == "error"
    assert store.is_complete("job1")


def test_stream_store_resumes_from_index_and_expires(store):
    for i in range(3):
        store.add_event("j", {"i": i})
    assert store.get_events("j", 2) == [{"i": 2}]
    assert store.get_total_events("j") == 3
    assert not store.is_complete("j")
    assert 0 < store.redis.ttl("stream:j") <= 3600
