"""Check the LangSmith side with a stand-in client. Nothing is sent."""

import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

from notion_bash_agent import bench, tracing


class FakeClient:
    """Keeps finished runs and scores. LangChainTracer calls create_run and update_run."""

    otel_exporter = None

    def __init__(self):
        self.runs, self.scores, self.queued, self.projects = {}, {}, [], []
        self.examples = []

    def has_dataset(self, **kwargs):
        return False

    def create_dataset(self, name):
        pass

    def read_dataset(self, **kwargs):
        return SimpleNamespace(id=uuid4())

    def list_examples(self, **kwargs):
        return []

    def create_examples(self, examples, **kwargs):
        self.examples = examples
        return {"example_ids": [str(uuid4()) for _ in examples]}

    def create_project(self, name, **kwargs):
        self.projects.append(name)
        return SimpleNamespace(id=uuid4())

    def create_run(self, **run):
        self.runs[str(run["id"])] = run

    def update_run(self, run_id, **run):
        self.runs[str(run_id)] |= run

    def flush(self):
        pass

    def create_feedback(self, run_id, *, score, **kwargs):
        self.scores[str(run_id)] = score

    def list_annotation_queues(self, **kwargs):
        return []

    def create_annotation_queue(self, **kwargs):
        return SimpleNamespace(id=uuid4())

    def add_runs_to_annotation_queue(self, queue_id, run_ids):
        self.queued += map(str, run_ids)


def bench_run(out, task, traces):
    asyncio.run(bench.run_all(out, 1, 30, ["bash"], [task], "none", traces))
    return json.loads((out / f"{task}-bash-1.json").read_text())


def test_a_run_is_traced_with_cached_tokens_and_scored(api, tmp_path):
    client = FakeClient()
    traces = tracing.Traces({n: (t.question, t.expected) for n, t in bench.TASKS.items()}, client)
    record = bench_run(tmp_path, "lookup", traces)
    assert record["error"] is None
    assert client.projects == [f"{tmp_path.name}-bash-none"]
    assert client.scores == {record["trace_id"]: 0}
    root = client.runs[record["trace_id"]]
    assert root["name"] == "lookup-bash-none"
    [model_call] = [run for run in client.runs.values() if run["run_type"] == "llm"]
    message = model_call["outputs"]["generations"][0][0]["message"]
    assert message["kwargs"]["usage_metadata"]["input_token_details"] == {"cache_read": 4}


def test_answers_the_check_cannot_judge_are_queued(tmp_path):
    client = FakeClient()
    traces = tracing.Traces({}, client)
    traces.projects["x"] = uuid4()
    run_id = uuid4()
    traces.score("x", run_id, None, finished=True)
    assert (client.queued, client.scores) == ([str(run_id)], {})
    traces.score("x", run_id, None, finished=False)
    assert client.scores == {str(run_id): 0}


def test_langsmith_problems_do_not_affect_a_run(api, tmp_path):
    class Broken:
        def tracer(self, *args):
            raise ConnectionError

    record = bench_run(tmp_path, "lookup", Broken())
    assert (record["status"], record["trace_id"]) == ("ok", None)


def test_known_keys_are_masked_at_any_depth(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "secret")
    deep = "a secret"
    for _ in range(30):
        deep = {"x": [deep]}
    masked = json.dumps(tracing.mask(deep))
    assert "secret" not in masked
    assert "[NVIDIA_API_KEY]" in masked
