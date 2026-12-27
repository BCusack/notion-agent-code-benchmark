"""Run every task on every arm several times, saving one JSON record per run."""

import argparse
import asyncio
import json
import os
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from itertools import product
from pathlib import Path
from statistics import median
from typing import NamedTuple, get_args
from uuid import uuid7

from langchain_core.messages import messages_from_dict, messages_to_dict

from notion_bash_agent import suppliers
from notion_bash_agent.agent import MODEL, Arm, Subagents
from notion_bash_agent.cli import Usage, call_tokens, check_setup, stream_task
from notion_bash_agent.tracing import Traces, attempt, mask

ARMS: tuple[Arm, ...] = get_args(Arm)
MODES: tuple[Subagents, ...] = get_args(Subagents)


class Task(NamedTuple):
    question: str
    expected: str
    check: Callable[[str], bool | None]  # None = a person needs to read the answer


def check_lookup(answer: str) -> bool:
    return bool(re.search(r"\b30,?804\b", answer))


def check_paper(answer: str) -> bool | None:
    if not re.search(r"beyond plain mcp", answer, re.IGNORECASE):
        return False  # the question asks which paper, so the title is required
    facts = [
        r"\b(one|single|sole|solo)[\s-]+author",
        r"\bmock",
        r"\b119\b",
        r"\b(21|twenty-one)\b",
    ]
    found = [bool(re.search(fact, answer, re.IGNORECASE)) for fact in facts]
    return True if all(found) else None


def check_sellers(answer: str) -> bool | None:
    sellers = [r"claude|anthropic", r"cloudflare", r"port of context", r"scalekit"]
    if all(re.search(seller, answer, re.IGNORECASE) for seller in sellers):
        return None  # keywords can't tell whether other sources are listed or ruled out
    return False


def check_suppliers(answer: str) -> bool | None:
    found = [name.lower() in answer.lower() for name in suppliers.FAILED_VALUES]
    if not all(found) or not re.search(rf"\b{suppliers.TOTAL:,}\b|\b{suppliers.TOTAL}\b", answer):
        return False
    # A supplier that has since passed may be listed or only mentioned: a person must read it.
    extra = any(name.lower() in answer.lower() for name in suppliers.RECOVERED_NAMES)
    return None if extra else True


# "In Notion" matters: not every arm's prompt says where to look.
TASKS = {
    "lookup": Task(
        "In Notion, how many total tokens did the mcp arm use in the first smoke test?",
        "30,804",
        check_lookup,
    ),
    "paper": Task(
        "In Notion, which paper is by Abhishek Rai, and what caution is noted about it?",
        "Beyond Plain MCP: one author, mock tools, 119 instances from 21 templates",
        check_paper,
    ),
    "sellers": Task(
        "In Notion, which sources sell a related product, and what caution is noted for each?",
        "Exactly four, each with its caution: the Claude docs (Anthropic), Cloudflare, "
        "Port of Context and Scalekit",
        check_sellers,
    ),
    # Held out: the guides were frozen before any arm saw it.
    "suppliers": Task(
        "In Notion, which supplier reviews say the supplier's latest security audit was failed, "
        "and what are those suppliers' contracts worth a year in total?",
        f"{', '.join(suppliers.FAILED_VALUES)}. In total: ${suppliers.TOTAL:,}",
        check_suppliers,
    ),
}


def save(path: Path, record: dict) -> None:
    text = json.dumps(mask(record), indent=2, ensure_ascii=False, default=str)
    partial = path.with_suffix(".partial")
    partial.write_text(text, encoding="utf-8")
    partial.replace(path)  # so a file that exists is always complete


async def run_once(
    arm: Arm,
    name: str,
    repeat: int,
    limit: float,
    path: Path,
    subagents: Subagents = "none",
    traces: Traces | None = None,
) -> None:
    task, usage = TASKS[name], Usage()
    transcripts, status, error = {"": []}, "ok", None
    labels = {"arm": arm, "subagents": subagents, "commit": os.environ.get("GIT_COMMIT", "")}
    config = {
        "run_id": uuid7(),
        "run_name": f"{name}-{arm}-{subagents}",
        "metadata": labels | {"task": name, "repeat": repeat},
    }
    experiment = f"{path.parent.name}-{arm}-{subagents}"
    if traces:
        start = partial(traces.tracer, experiment, name, labels)
        if tracer := await asyncio.to_thread(attempt, "start a trace", start):
            config["callbacks"] = [tracer]
    started, clock = datetime.now(UTC), time.monotonic()
    timer = asyncio.timeout(limit)
    try:
        async with timer:
            async for transcripts in stream_task(arm, task.question, usage, subagents, config):
                pass
    except Exception as e:  # noqa: BLE001 - any failure is a result, so record it
        # The NVIDIA client raises TimeoutError too, so ask our own timer.
        status, error = "timeout" if timer.expired() else "error", repr(e)
    seconds = round(time.monotonic() - clock, 1)
    messages = transcripts.pop("")
    answer = messages[-1].text if status == "ok" else None
    tokens = usage.totals()
    record = {
        "arm": arm,
        "subagents": subagents,
        "task": name,
        "question": task.question,
        "repeat": repeat,
        "model": MODEL,
        "commit": labels["commit"],
        "trace_id": str(config["run_id"]) if "callbacks" in config else None,
        "started": started.isoformat(timespec="seconds"),
        "seconds": seconds,
        "time_limit": limit,
        "status": status,
        "error": error,
        "answer": answer,
        "correct": task.check(answer) if status == "ok" else None,
        "model_calls": len(usage.calls),
        **tokens,
        "calls": usage.calls,
        "transcript": messages_to_dict(messages),
        "subagent_transcripts": [messages_to_dict(m) for m in transcripts.values()],
    }
    save(path, record)
    print(f"{path.stem}: {status}, {record['seconds']} s, {tokens['total_tokens']:,} tokens")
    if "callbacks" in config:
        score = partial(
            traces.score, experiment, config["run_id"], record["correct"], status == "ok"
        )
        await asyncio.to_thread(attempt, "save a score", score)


async def run_all(
    out: Path,
    repeats: int,
    limit: float,
    arms: list[Arm],
    tasks: list[str],
    subagents: Subagents = "none",
    traces: Traces | None = None,
) -> None:
    out.mkdir(parents=True, exist_ok=True)
    label = "" if subagents == "none" else f"{subagents}-"
    for repeat in range(1, repeats + 1):
        for name in tasks:
            # Arms run side by side, so a slow spell at the endpoint affects them alike.
            paths = {arm: out / f"{name}-{arm}-{label}{repeat}.json" for arm in arms}
            await asyncio.gather(
                *(
                    run_once(arm, name, repeat, limit, path, subagents, traces)
                    for arm, path in paths.items()
                    if not path.exists()
                )
            )


def cached_share(record: dict) -> float:
    """Percent of input tokens served from cache."""
    cached = record.get("cached_tokens")
    if cached is None:  # older records only have it in their transcripts
        messages = messages_from_dict(record.get("transcript", []))
        cached = sum(call_tokens(m)["cached_tokens"] for m in messages if m.type == "ai")
    return 100 * cached / (record.get("input_tokens") or 1)


def summarise(out: Path) -> str:
    """Make a Markdown table. Tokens cover correct runs only."""
    records = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(out.glob("*.json"))]
    lines = [
        "| Task | Arm | Subagents | Runs | Correct | Wrong | To review | Failed | Median tokens "
        + "| Range | Median input cached |",
        "|" + "---|" * 11,
    ]
    for name, arm, mode in product(TASKS, ARMS, MODES):
        key = (name, arm, mode)
        runs = [r for r in records if (r["task"], r["arm"], r.get("subagents", "none")) == key]
        if not runs:
            continue
        finished = [r["correct"] for r in runs if r["status"] == "ok"]
        right = [r for r in runs if r["status"] == "ok" and r["correct"]]
        tokens = [r["total_tokens"] for r in right]
        middle = f"{median(tokens):,.0f}" if tokens else "-"
        spread = f"{min(tokens):,} to {max(tokens):,}" if tokens else "-"
        cached = f"{median(map(cached_share, right)):.0f}%" if right else "-"
        lines.append(
            f"| {name} | {arm} | {mode} | {len(runs)} | {finished.count(True)} "
            f"| {finished.count(False)} | {finished.count(None)} "
            f"| {len(runs) - len(finished)} | {middle} | {spread} | {cached} |"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("results/final"), help="where records go")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--time-limit", type=float, default=600, help="seconds per run")
    parser.add_argument("--arms", nargs="+", choices=ARMS, default=list(ARMS))
    parser.add_argument("--tasks", nargs="+", choices=list(TASKS), default=list(TASKS))
    parser.add_argument(
        "--subagents", choices=MODES, default="none", help="who does the Notion work"
    )
    parser.add_argument("--summary", action="store_true", help="only summarise saved records")
    args = parser.parse_args()
    if not args.summary:
        check_setup(parser)
        traces = None
        if os.environ.get("LANGSMITH_API_KEY"):
            expected = {name: (task.question, task.expected) for name, task in TASKS.items()}
            traces = attempt("connect", partial(Traces, expected))
        print(f"LangSmith: {'on' if traces else 'off'}")
        asyncio.run(
            run_all(
                args.out,
                args.repeats,
                args.time_limit,
                args.arms,
                args.tasks,
                args.subagents,
                traces,
            )
        )
    print(summarise(args.out))
