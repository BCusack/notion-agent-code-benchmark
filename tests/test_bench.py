"""Check the benchmark runner against the stand-in in conftest.py."""

import asyncio
import json

import pytest

from notion_bash_agent import bench, suppliers


def bench_run(out, limit=30, arms=("bash",), repeats=1, subagents="none"):
    asyncio.run(bench.run_all(out, repeats, limit, list(arms), ["lookup"], subagents))
    return {p.stem: json.loads(p.read_text()) for p in out.glob("*.json")}


def test_saves_a_record_per_run_and_skips_finished_ones(api, tmp_path):
    requests, _ = api
    records = bench_run(tmp_path, arms=bench.ARMS, repeats=2)
    assert set(records) == {f"lookup-{arm}-{n}" for arm in bench.ARMS for n in (1, 2)}
    for record in records.values():
        assert record["status"] == "ok"
        assert record["answer"] == "done"
        assert record["correct"] is False
        assert record["model_calls"] == 1
        assert record["total_tokens"] == 11
        assert [m["type"] for m in record["transcript"]] == ["human", "ai"]
    sent = len(requests)
    (tmp_path / "lookup-mcp-1.json").unlink()
    bench_run(tmp_path, arms=bench.ARMS, repeats=2)
    assert len(requests) == sent + 1


def test_keys_are_removed_from_records(api, monkeypatch, tmp_path):
    _, calls = api
    monkeypatch.setenv("NVIDIA_API_KEY", "nv_secret")
    calls.append(("execute", {"command": "echo token=nv_secret"}))
    bench_run(tmp_path)
    text = (tmp_path / "lookup-bash-1.json").read_text()
    assert "nv_secret" not in text
    assert "token=[NVIDIA_API_KEY]" in text


def test_our_time_limit_keeps_the_partial_transcript(api, tmp_path):
    _, calls = api
    calls.append(("execute", {"command": "sleep 4"}))
    record = bench_run(tmp_path, limit=2)["lookup-bash-1"]
    assert record["status"] == "timeout"
    assert record["answer"] is None
    assert record["correct"] is None
    assert record["total_tokens"] == 11
    assert [m["type"] for m in record["transcript"]] == ["human", "ai"]


def test_client_timeouts_are_errors_and_other_arms_carry_on(api, monkeypatch, tmp_path):
    real = bench.stream_task

    async def flaky(arm, *args):
        if arm == "mcp":
            raise TimeoutError("read timeout")
        async for transcripts in real(arm, *args):
            yield transcripts

    monkeypatch.setattr(bench, "stream_task", flaky)
    records = bench_run(tmp_path, arms=("mcp", "bash"))
    assert records["lookup-mcp-1"]["status"] == "error"
    assert "read timeout" in records["lookup-mcp-1"]["error"]
    assert records["lookup-bash-1"]["status"] == "ok"


PAPER = "'Beyond Plain MCP'. Caution: one author, mock tools, 119 test instances from 21 templates."
SUPPLIERS = f"{', '.join(suppliers.FAILED_VALUES)}: ${suppliers.TOTAL:,} in total"
SELLERS = "Claude docs (Anthropic), Cloudflare, Port of Context and Scalekit"


@pytest.mark.parametrize(
    ("task", "answer", "correct"),
    [
        ("lookup", "It used **30,804** tokens.", True),
        ("lookup", "30804", True),
        ("lookup", "It used 130,804 tokens.", False),
        ("lookup", "", False),
        ("paper", PAPER, True),
        ("paper", PAPER.replace("one author", "a single-author study"), True),
        ("paper", "'Beyond Plain MCP', which used mock tools.", None),
        ("paper", PAPER.replace("Beyond Plain MCP", "arXiv 2601.00001"), False),
        ("paper", "No paper by Abhishek Rai was found.", False),
        ("sellers", SELLERS, None),
        ("sellers", "Cloudflare and Scalekit", False),
        ("suppliers", SUPPLIERS, True),
        ("suppliers", f"{SUPPLIERS}. {suppliers.RECOVERED_NAMES[0]} has since passed.", None),
        ("suppliers", SUPPLIERS.replace(next(iter(suppliers.FAILED_VALUES)), "Acme"), False),
        ("suppliers", SUPPLIERS.replace(f"{suppliers.TOTAL:,}", "1"), False),
    ],
)
def test_answer_checks(task, answer, correct):
    assert bench.TASKS[task].check(answer) is correct


def test_summary_counts_tokens_of_correct_runs_only(tmp_path):
    runs = [("ok", True, 100), ("ok", True, 300), ("ok", False, 1), ("ok", None, 2)]
    runs.append(("timeout", None, 3))
    for n, (status, correct, tokens) in enumerate(runs):
        record = {"task": "lookup", "arm": "mcp", "status": status}
        record |= {"correct": correct, "total_tokens": tokens}
        record |= {"input_tokens": 50, "cached_tokens": 25}
        (tmp_path / f"{n}.json").write_text(json.dumps(record))
    row = bench.summarise(tmp_path).splitlines()[-1]
    assert row == "| lookup | mcp | none | 5 | 2 | 1 | 1 | 1 | 200 | 100 to 300 | 50% |"


def test_summary_finds_cached_tokens_in_older_records(api, tmp_path):
    record = bench_run(tmp_path)["lookup-bash-1"]
    for key in ("subagents", "cached_tokens", "calls", "subagent_transcripts"):
        del record[key]
    (tmp_path / "lookup-bash-1.json").write_text(json.dumps(record | {"correct": True}))
    assert bench.summarise(tmp_path).endswith("| 11 | 11 to 11 | 40% |")


def test_subagent_runs_get_their_own_files_and_transcripts(api, tmp_path):
    _, calls = api
    calls.append(("task", {"description": "look it up", "subagent_type": "notion"}))
    bench_run(tmp_path, subagents="fork")
    record = json.loads((tmp_path / "lookup-bash-fork-1.json").read_text())
    assert record["model_calls"] == 3
    assert record["cached_tokens"] == 12
    assert [m["type"] for m in record["transcript"]] == ["human", "ai", "tool", "ai"]
    [helper] = record["subagent_transcripts"]
    assert helper[-1]["data"]["content"] == "done"
    assert "| lookup | bash | fork | 1 |" in bench.summarise(tmp_path)


def test_the_large_tasks_pages_match_its_answer():
    assert len(suppliers.PAGES) == len({page["title"] for page in suppliers.PAGES}) == 40
    text = {p["title"].removeprefix("Supplier review: "): p["content"] for p in suppliers.PAGES}
    assert len(suppliers.FAILED_VALUES) == len(suppliers.RECOVERED_NAMES) == 6
    for name, value in suppliers.FAILED_VALUES.items():
        assert f"${value:,}" in text[name]
        assert "latest one" not in text[name]
    for name in suppliers.RECOVERED_NAMES:
        assert "was passed after" in text[name]
