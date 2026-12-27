"""Build the agent. Every arm gets a shell; they differ in how they reach Notion."""

import asyncio
import json
import os
import urllib.request
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Literal

from deepagents import (
    FilesystemMiddleware,
    GeneralPurposeSubagentProfile,
    HarnessProfile,
    ProviderProfile,
    SubAgent,
    create_deep_agent,
    register_harness_profile,
    register_provider_profile,
)
from deepagents.backends.protocol import ExecuteResponse
from deepagents.backends.sandbox import BaseSandbox
from langchain_core.tools import BaseTool, StructuredTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from langchain_quickjs import CodeInterpreterMiddleware

Arm = Literal["mcp", "bash", "code", "cli"]
Subagents = Literal["none", "isolated", "fork"]

# Not Nemotron 3 Ultra: Deep Agents' built-in profile for it adds prompt text and nudges.
MODEL = "nvidia:nvidia/nemotron-3.5-super-vl-120b-a12b"
BASE_PROMPT = "Complete the task using your tools. Be concise."
# The guides state the same Notion facts, each in the arm's own syntax. They are condensed
# from developers.notion.com: the full docs are too big to load (`ntn api v1/search --docs`
# alone prints about 100,000 characters).
SEARCH_FACTS = """It matches page and data source titles only, never page text, so searching for \
a topic or a name in the text finds nothing. If you don't know the title, leave out the query to \
list everything you can access, then read the pages that could matter. With fewer than \
100 results that list is complete, so don't search again after it."""
TITLES = (
    """'.results[] | [.object, .id, ((.title // (.properties[] | select(.type == "title") """
    """| .title)) | map(.plain_text) | add)] | @tsv'"""
)
MCP_PROMPT = f""" Use the Notion tools for Notion.

- `API-post-search` searches. {SEARCH_FACTS} Use `page_size` 100.
- `API-retrieve-page-markdown` reads a page. Its title isn't included: take it from the search \
results. To read several pages, call it for all of them at once, and check none is left out.
- `API-query-data-source` returns a data source's rows."""
CODE_PROMPT = f""" Use the Notion tools in `eval` scripts for Notion. Run one script at a time, \
and do several steps in each: print only what you need.

- `tools.APIPostSearch({{page_size: 100}})` searches; add `query` to match titles. {SEARCH_FACTS} \
Print only IDs and titles, not whole results. A page's title: \
`Object.values(page.properties).find(p => p.type === "title").title.map(t => t.plain_text).join("")`
- `tools.APIRetrievePageMarkdown({{page_id}})` reads a page. Its title isn't included: take it from \
the search results. Read several pages in one script with `Promise.all`, over the search results \
rather than typed IDs.
- `tools.APIQueryDataSource({{data_source_id, page_size: 100}})` returns a data source's rows."""
BASH_PROMPT = f""" Use bash with `curl` and `jq` for Notion. The API is at $NOTION_URL, and \
headers are already set for you.

- Search: `curl -s $NOTION_URL/search -d '{{"page_size": 100}}' | jq -r {TITLES}` prints each \
type, ID and title. Add `"query": "some title"` to search. {SEARCH_FACTS}
- Read a page: `curl -s $NOTION_URL/pages/<id>/markdown | jq -r .markdown`. Its title isn't \
included: take it from the search results.
- Read several pages in one command by piping the search above into a loop, rather than typing \
IDs: `... | while IFS=$'\\t' read -r type id title; do echo "== $title"; \
curl -s $NOTION_URL/pages/$id/markdown | jq -r .markdown; done`
- Query a data source's rows: `curl -s $NOTION_URL/data_sources/<id>/query -d '{{"page_size": 100}}'`"""
CLI_PROMPT = f""" Use bash with the Notion CLI, `ntn`, and `jq` for Notion. It is already \
authenticated.

- Search: `ntn api v1/search page_size:=100 | jq -r {TITLES}` prints each type, ID and title. Add \
`query="some title"` to search. {SEARCH_FACTS}
- Read a page, with its title: `ntn pages get <id>`. It prints Markdown, not JSON.
- Read several pages in one command by piping the search above into a loop, rather than typing \
IDs: `... | while IFS=$'\\t' read -r type id title; do ntn pages get $id </dev/null; echo; done`
- Query a data source's rows: `ntn api v1/data_sources/<id>/query page_size:=100`
- `ntn api` picks the method itself. `key=value` adds a string to the body and `key:=json` adds \
other JSON."""
PROMPTS: dict[Arm, str] = {
    "mcp": MCP_PROMPT,
    "bash": BASH_PROMPT,
    "code": CODE_PROMPT,
    "cli": CLI_PROMPT,
}
# Without this the model may never delegate, and there would be nothing to compare.
DELEGATE_PROMPT = (
    " Give the Notion work to a subagent with the `task` tool, then answer from its report."
)
# The only MCP tools offered, of the server's 24: the read calls the gateway allows. The server
# doesn't say what they return, and scripts need to know.
RETURNS = {
    "API-post-search": "{results: [{object, id, url, properties}], has_more, next_cursor}",
    "API-get-block-children": (
        "{results: [{id, type, has_children, [type]: {rich_text: [{plain_text}]} "
        "or {title} for child_page}], has_more, next_cursor}"
    ),
    "API-retrieve-a-page": (
        "{id, url, parent, properties: {[name]: {type, title?: [{plain_text}]}}}"
    ),
    "API-retrieve-page-markdown": "{id, markdown, truncated}",
    "API-query-data-source": "{results: [{id, url, properties}], has_more, next_cursor}",
}

# No default subagent (`task`), and hide read_file, which FilesystemMiddleware insists on.
register_harness_profile(
    "nvidia",
    HarnessProfile(
        excluded_tools=frozenset({"read_file"}),
        general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
    ),
)


# The client's default read timeout of 60 seconds ended a run while the endpoint was slow.
register_provider_profile("nvidia", ProviderProfile(init_kwargs={"timeout": 180}))


class RemoteShell(BaseSandbox):
    """Run commands in the arm's shell container, through `shell.py`."""

    def __init__(self, arm: Arm) -> None:
        self.url = os.environ.get("SHELL_URL", "http://shell-{arm}:8000").format(arm=arm)

    @property
    def id(self) -> str:
        return self.url

    def post(self, path: str, body: dict, timeout: float) -> dict:
        request = urllib.request.Request(self.url + path, json.dumps(body).encode())
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)

    def reset(self) -> None:
        self.post("/reset", {}, 30)

    def execute(self, command: str, *, timeout: int | None = None) -> ExecuteResponse:
        timeout = timeout or 120
        body = {"command": command, "timeout": timeout}
        return ExecuteResponse(**self.post("/execute", body, timeout + 30))

    def upload_files(self, files):
        raise NotImplementedError("the agent has no file tools")

    def download_files(self, paths):
        raise NotImplementedError("the agent has no file tools")


@asynccontextmanager
async def notion_tools() -> AsyncIterator[list[BaseTool]]:
    """The read tools of one Notion MCP server, which stays open for the whole run."""
    client = MultiServerMCPClient(
        {
            "notion": {
                "transport": "stdio",
                "command": "notion-mcp-server",
                "args": [],
                "env": {
                    "PATH": os.environ["PATH"],
                    "BASE_URL": os.environ.get("NOTION_GATEWAY", "http://gateway:8080"),
                    "NOTION_TOKEN": "added-by-the-gateway",
                },
            }
        }
    )
    async with client.session("notion") as session:
        yield [tool for tool in await load_mcp_tools(session) if tool.name in RETURNS]


def split_type_lists(schema: Any) -> Any:
    """Rewrite `type: [a, b]` as `anyOf`, because langchain-quickjs crashes on it."""
    if isinstance(schema, list):
        return [split_type_lists(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    schema = {key: split_type_lists(value) for key, value in schema.items()}
    if isinstance(types := schema.get("type"), list):
        return {"anyOf": [{**schema, "type": t} for t in types]}
    return schema


def for_code(tool: BaseTool) -> BaseTool:
    """Adapt an MCP tool for scripts: parsed JSON results and a return hint."""

    async def call(**arguments):
        content = await tool.ainvoke(arguments)
        text = "".join(block.get("text", "") for block in content)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text

    description = tool.description.splitlines()[0]  # the stubs only show the first line
    if returns := RETURNS.get(tool.name):
        description += f". Returns {returns}"
    return StructuredTool(
        name=tool.name,
        description=description,
        args_schema=split_type_lists(tool.args_schema),
        coroutine=call,
    )


@asynccontextmanager
async def open_agent(arm: Arm, subagents: Subagents = "none"):
    """Build the arm's agent, with a clean shell and its Notion tools open."""
    shell = RemoteShell(arm)
    await asyncio.to_thread(shell.reset)
    if arm in ("mcp", "code"):
        async with notion_tools() as tools:
            yield build_agent(arm, subagents, shell, tools)
    else:
        yield build_agent(arm, subagents, shell, [])


def build_agent(arm: Arm, subagents: Subagents, shell: RemoteShell, tools: list[BaseTool]):
    prompt = BASE_PROMPT + PROMPTS[arm]
    # Replaces the default file tools. None = don't offload big tool results.
    middleware: list[Any] = [
        FilesystemMiddleware(
            backend=shell,
            tools=["read_file", "execute"],
            tool_token_limit_before_evict=None,
        )
    ]
    if arm == "code":  # tools are callable from scripts, not directly
        middleware.append(
            CodeInterpreterMiddleware(
                ptc=[for_code(tool) for tool in tools],
                timeout=120,  # both limits match the shell's
                max_result_chars=100_000,
            )
        )
    helper: SubAgent = {
        "name": "notion",
        "description": "Finds information in Notion. Has the same tools as you.",
        "model": MODEL,  # by name, or our harness profile isn't found and read_file shows
        "mode": "fork" if subagents == "fork" else "isolated",
    }
    if subagents == "isolated":  # a fork inherits the prompt and middleware
        helper |= {"system_prompt": prompt, "middleware": middleware}
    if subagents != "none":
        prompt += DELEGATE_PROMPT
    return create_deep_agent(
        model=MODEL,
        tools=tools if arm == "mcp" else [],
        system_prompt=prompt,
        backend=shell,
        middleware=middleware,
        subagents=[helper] if subagents != "none" else [],
    )
