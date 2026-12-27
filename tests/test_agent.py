"""Check what actually reaches the model, using the stand-in in conftest.py."""

import asyncio
import json

import pytest

from notion_bash_agent import agent, bench
from notion_bash_agent.cli import Usage, stream_task


def run(arm, subagents="none"):
    usage = Usage()

    async def go():
        async for _ in stream_task(arm, "hi", usage, subagents):
            pass

    asyncio.run(go())
    return usage


@pytest.mark.parametrize(
    ("arm", "tools"),
    [
        ("mcp", {"execute", "API-post-search"}),
        ("bash", {"execute"}),
        ("code", {"execute", "eval"}),
        ("cli", {"execute"}),
    ],
)
def test_only_expected_tools(api, arm, tools):
    requests, calls = api
    calls.append(("execute", {"command": "echo hello; echo oops >&2; exit 3"}))
    assert run(arm).totals() == {
        "input_tokens": 20,
        "cached_tokens": 8,
        "output_tokens": 2,
        "total_tokens": 22,
    }
    assert {t["function"]["name"] for t in requests[0]["tools"]} == tools
    result = json.dumps(requests[1]["messages"][-1])
    for expected in ("hello", "[stderr] oops", "Exit code: 3"):
        assert expected in result


def test_each_run_starts_with_a_clean_shell(api):
    requests, calls = api
    calls.append(("execute", {"command": "touch left-over; echo files: $(ls)"}))
    run("bash")
    assert "files: left-over" in json.dumps(requests[1]["messages"][-1])
    requests.clear()
    calls[0] = ("execute", {"command": "echo files: $(ls)"})
    run("bash")
    assert "files:\\n" in json.dumps(requests[1]["messages"][-1])


def test_every_guide_states_the_same_notion_facts():
    for prompt in agent.PROMPTS.values():
        assert agent.SEARCH_FACTS in prompt


def test_code_arm_scripts_get_parsed_results(api):
    requests, calls = api
    script = "(await tools.APIPostSearch({query: 'x'})).results[0].query + '!'"
    calls.append(("eval", {"code": script}))
    run("code")
    prompt = json.dumps(requests[0]["messages"][0])
    assert "APIPostSearch" in prompt
    assert "Returns {results" in prompt
    assert "x!" in json.dumps(requests[1]["messages"][-1])


def delegate(api, arm, subagents):
    """Run a task where the main agent delegates and the subagent runs one command."""
    requests, calls = api
    calls.append(("task", {"description": "look it up", "subagent_type": "notion"}))
    calls.append(("execute", {"command": "echo from the shell"}))
    usage = run(arm, subagents)
    main, first, second, last = requests
    return usage, main, first, second, last


@pytest.mark.parametrize("arm", bench.ARMS)
@pytest.mark.parametrize("subagents", ["isolated", "fork"])
def test_subagents_have_the_arms_tools_and_are_counted(api, arm, subagents):
    usage, main, first, second, _ = delegate(api, arm, subagents)
    names = [{t["function"]["name"] for t in r["tools"]} for r in (main, first)]
    assert names[0] - {"task"} == names[1] - {"task"}
    assert "from the shell" in json.dumps(second["messages"][-1])
    assert [call["agent"] for call in usage.calls] == ["main", "notion", "notion", "main"]
    assert usage.totals()["total_tokens"] == 44


@pytest.mark.parametrize("arm", bench.ARMS)
def test_a_fork_starts_with_the_main_agents_exact_prompt(api, arm):
    _, main, first, _, _ = delegate(api, arm, "fork")
    assert first["tools"] == main["tools"]
    assert first["messages"][:-1] == main["messages"]


@pytest.mark.parametrize("arm", bench.ARMS)
def test_an_isolated_subagent_gets_the_arms_prompt_but_not_the_task(api, arm):
    _, main, first, _, _ = delegate(api, arm, "isolated")
    system, user = first["messages"]
    assert "task" not in {t["function"]["name"] for t in first["tools"]}
    assert agent.BASE_PROMPT in json.dumps(system)
    assert agent.DELEGATE_PROMPT not in json.dumps(system)
    assert agent.DELEGATE_PROMPT in json.dumps(main["messages"][0])
    assert "look it up" in json.dumps(user)


def test_code_arm_scripts_cannot_reach_files_or_the_network(api):
    """Scripts run in the container that holds the model and tracing keys."""
    requests, calls = api
    hidden = "[typeof fetch, typeof process, typeof require].join()"
    calls.append(("eval", {"code": hidden}))
    calls.append(("eval", {"code": "await import('fs')"}))
    calls.append(("eval", {"code": "await __lc_fs('readFile', {path: '/etc/passwd'})"}))
    run("code")
    results = [json.dumps(r["messages"][-1]) for r in requests[1:]]
    assert "undefined,undefined,undefined" in results[0]
    assert "<error" in results[1]
    assert "<error" in results[2]
    assert "root:" not in results[2]
