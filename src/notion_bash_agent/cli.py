"""Run one task and print the answer and token usage."""

import argparse
import asyncio
import json
import os
from collections.abc import AsyncIterator
from typing import Any, get_args
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage

from notion_bash_agent.agent import Arm, Subagents, open_agent

TOKEN_KINDS = ("input_tokens", "cached_tokens", "output_tokens", "total_tokens")


class Usage(BaseCallbackHandler):
    """Record the tokens of every finished model call, subagents' included.

    LangChain's own handler has no cached counts here: the NVIDIA client leaves them
    out of `usage_metadata`, but keeps the server's raw usage in `response_metadata`.
    """

    run_inline = True  # before other handlers, so LangSmith also gets the cached count

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self._agents: dict[UUID, str] = {}

    def on_chat_model_start(self, serialized, messages, *, run_id, metadata=None, **kwargs):
        self._agents[run_id] = (metadata or {}).get("lc_agent_name") or "main"

    def on_llm_end(self, response, *, run_id, **kwargs):
        message = response.generations[0][0].message
        tokens = call_tokens(message)
        self.calls.append({"agent": self._agents.pop(run_id, "main"), **tokens})
        if message.usage_metadata:
            message.usage_metadata["input_token_details"] = {"cache_read": tokens["cached_tokens"]}

    def totals(self) -> dict[str, int]:
        return {kind: sum(call[kind] for call in self.calls) for kind in TOKEN_KINDS}


def call_tokens(message: BaseMessage) -> dict[str, int]:
    raw = message.response_metadata.get("token_usage") or {}
    return {
        "input_tokens": raw.get("prompt_tokens", 0),
        "cached_tokens": (raw.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
        "output_tokens": raw.get("completion_tokens", 0),
        "total_tokens": raw.get("total_tokens", 0),
    }


async def stream_task(
    arm: Arm,
    task: str,
    usage: Usage,
    subagents: Subagents = "none",
    config: dict[str, Any] | None = None,
) -> AsyncIterator[dict[str, list[BaseMessage]]]:
    """Yield all messages so far after each step, so a failed run keeps its transcript.

    The main agent's are under `""`, and each subagent's under its own key.
    `config` can add LangChain run settings, such as more callbacks.
    """
    config = {"recursion_limit": 60} | (config or {})
    config["callbacks"] = [usage, *config.get("callbacks", [])]
    transcripts: dict[str, list[BaseMessage]] = {"": []}
    async with open_agent(arm, subagents) as agent:
        async for namespace, state in agent.astream(
            {"messages": [("user", task)]},
            config=config,
            stream_mode="values",
            subgraphs=True,
        ):
            if "messages" in state:
                transcripts["|".join(namespace)] = state["messages"]
                yield transcripts


async def run(arm: Arm, task: str, subagents: Subagents) -> None:
    usage, transcripts = Usage(), {}
    async for transcripts in stream_task(arm, task, usage, subagents):
        pass
    print(transcripts[""][-1].text)
    print("\nmodel calls:", len(usage.calls))
    print("usage:", json.dumps(usage.totals(), indent=2))


def check_setup(parser: argparse.ArgumentParser) -> None:
    if not os.environ.get("NVIDIA_API_KEY"):
        parser.error("NVIDIA_API_KEY is missing: start this with ./run.sh, which reads .env")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arm", choices=get_args(Arm), help="how to reach Notion")
    parser.add_argument("task")
    parser.add_argument("--subagents", choices=get_args(Subagents), default="none")
    args = parser.parse_args()
    check_setup(parser)
    asyncio.run(run(args.arm, args.task, args.subagents))
