from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

import graph_updated as g
from tools import web_search as ws
from tools import youtube as yt


class FakeLLM:
    """Answers each structured schema with a fixed value, and plain calls with text."""

    def __init__(self, general):
        specs = g.Specs(battery=1, camera=0, performance=1, display=0, price=1)
        self.answers = {
            g.ClassifyGeneralQueryResponse: g.ClassifyGeneralQueryResponse(is_general_question=general),
            g.ClassifyConstraints: g.ClassifyConstraints(constraints=g.ClassifySubConstraints()),
            g.Products: g.Products(products=["Phone A"]),
            g.ClassifyAllProductsSpecs: g.ClassifyAllProductsSpecs(
                products_specs=[g.ProductSpecs(name="Phone A", specs=specs)]),
            g.ClassifyNormalizedConstraints: g.ClassifyNormalizedConstraints(normalized_constraints=specs),
        }

    def with_structured_output(self, schema):
        return SimpleNamespace(invoke=lambda _messages: self.answers[schema])

    def invoke(self, _messages):
        return AIMessage("final answer")


def run(monkeypatch, general):
    monkeypatch.setattr(g, "llm", FakeLLM(general))
    monkeypatch.setattr(g, "llm_with_tools", FakeLLM(general))
    inp = {"messages": [{"role": "user", "content": "q"}], "memories": []}
    return [n for step in g.graph.stream(inp, stream_mode="updates") for n in step]


def test_general_query_skips_research(monkeypatch):
    assert run(monkeypatch, True) == ["classify_query", "general_query_node"]


def test_product_query_runs_every_research_stage(monkeypatch):
    assert run(monkeypatch, False) == [
        "classify_query", "intent_node", "youtube_fetch", "youtube_structured",
        "specs_fetch", "specs_structured", "normalize_constraints", "winner"]


class FakeYouTube:
    def __init__(self, ids):
        self.ids, self.searches = ids, 0

    def search(self):
        def list_(**kw):
            self.searches += 1
            items = [{"id": {"videoId": i}, "snippet": {"title": i}} for i in self.ids]
            return SimpleNamespace(execute=lambda: {"items": items})
        return SimpleNamespace(list=list_)

    def channels(self):
        reply = {"items": [{"snippet": {"title": "Chan"}}]}
        return SimpleNamespace(list=lambda **kw: SimpleNamespace(execute=lambda: reply))


def test_youtube_search_covers_all_channels_and_removes_duplicates(monkeypatch):
    fake = FakeYouTube(["v1"])
    monkeypatch.setattr(yt, "build", lambda *a, **k: fake)
    found = yt.search_youtube_videos("phones")
    assert [v["video_id"] for v in found] == ["v1"] * len(yt.predermined_channels)


def test_youtube_search_stops_early_when_enough_videos(monkeypatch):
    fake = FakeYouTube(["v1", "v2"])
    monkeypatch.setattr(yt, "build", lambda *a, **k: fake)
    yt.search_youtube_videos("phones")
    assert fake.searches == len(yt.predermined_channels)  # "long" search not needed


def test_youtube_search_reports_no_results(monkeypatch):
    monkeypatch.setattr(yt, "build", lambda *a, **k: FakeYouTube([]))
    assert all("No videos found" in v["message"] for v in yt.search_youtube_videos("x"))


def test_transcript_is_joined(monkeypatch):
    class T(list):
        language_code = "en"
    parts = T([SimpleNamespace(text="good"), SimpleNamespace(text="phone")])
    monkeypatch.setattr(yt.YouTubeTranscriptApi, "fetch", lambda *a, **k: parts)
    assert yt.get_transcript.invoke({"video_id": "v"})["transcript"] == "good phone"


@pytest.mark.parametrize("error", [ValueError("x"), yt.TranscriptsDisabled("v")])
def test_transcript_failure_returns_text_not_an_exception(monkeypatch, error):
    def fail(*a, **k):
        raise error
    monkeypatch.setattr(yt.YouTubeTranscriptApi, "fetch", fail)
    assert "v" in yt.get_transcript.invoke({"video_id": "v"})


def test_web_search_requests_sourced_answers(monkeypatch):
    seen = {}

    def search(query, **kw):
        seen.update(kw, query=query)
        return "answer"
    monkeypatch.setattr(ws, "client", SimpleNamespace(search=search))
    assert ws.web_search.invoke({"query": "iPhone 15 specs"}) == "answer"
    assert seen["output_type"] == "sourcedAnswer"
