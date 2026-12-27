# notion-bash-agent

A token usage experiment: one minimal LangChain Deep Agent, four ways to reach Notion. Run the same task through each arm and compare tokens.

| Arm | Tools the model sees | Notion access |
|---|---|---|
| `mcp` | `execute` plus 5 Notion read tools | Local `@notionhq/notion-mcp-server`, pinned in `package.json` |
| `bash` | `execute` only | `curl` against the Notion REST API |
| `code` | `execute` plus `eval` | The same MCP tools as `mcp`, callable only from JavaScript run by `eval` |
| `cli` | `execute` only | Notion's CLI, `ntn`, pinned in `package.json` |

Every arm goes through the gateway, which holds the Notion token. The `mcp` and `code` shells can't reach it.

## Layout

- `src/notion_bash_agent/agent.py`: model, prompts, tools and `open_agent(arm)`
- `src/notion_bash_agent/cli.py`: runs one task, prints the answer, model calls and usage
- `src/notion_bash_agent/bench.py`: the benchmark runner, its tasks and answer checks
- `src/notion_bash_agent/suppliers.py`: the large task's made-up pages and expected answer
- `src/notion_bash_agent/tracing.py`: LangSmith dataset, experiments, scores and key masking
- `src/notion_bash_agent/gateway.py`: proxy that adds the Notion token and only allows read calls
- `src/notion_bash_agent/shell.py`: runs the model's commands inside a shell container
- `compose.yaml`, `Dockerfile`, `run.sh`: the containers, and how to start a run
- `tests/conftest.py`: a local stand-in for the model API, the shell container and the Notion MCP tools

## Commands

- Checks: `uv run ruff check && uv run pytest` (no keys, containers or cost)
- Run a task: `./run.sh notion-bash-agent {mcp|bash|code|cli} "task"` (calls NVIDIA's rate-limited free API and real Notion, and LangSmith if its key is set)
- Run the benchmark: `./run.sh notion-bash-bench` (real runs; see `--help`)
- Let a subagent do the Notion work: add `--subagents isolated` or `--subagents fork`
- Summarise saved records: `uv run notion-bash-bench --summary` (no keys or cost)
- Stop the containers: `docker compose down`

## Rules

- The goal is to learn how to architect each arm in a production build. Each arm has the short guide it would have in production. All four state the same Notion facts (`SEARCH_FACTS`), in the arm's own syntax.
- Keep the comparison fair: apart from how Notion is reached and the docs for that, all arms should stay the same. Anything that adds tools or prompt text to one arm changes the result, so save its runs in a new folder.
- Keep Deep Agents' default file and subagent tools out of the model's view. They add about 10,000 characters of tool definitions per call.
- `FilesystemMiddleware` raises an error unless `read_file` is in `tools`, so it is listed there and hidden with `excluded_tools` in the harness profile. That profile is registered for `nvidia` only: another provider needs its own.
- Don't switch to Nemotron 3 Ultra without handling Deep Agents' built-in profile for it, which adds prompt text and middleware that favour domain tools over the shell.
- `tool_token_limit_before_evict=None` is deliberate. Large tool results must stay in context to be counted.
- `langchain-nvidia-ai-endpoints` leaves cached tokens out of `usage_metadata`. The server's own counts are in `response_metadata["token_usage"]`, which `Usage` in `cli.py` reads.
- `Usage` must run before LangSmith's handler (`run_inline`), because it adds the cached count that LangSmith reads.
- The `suppliers` task is held out: don't tune prompts using its results.
- Give each subagent `model` by name. If it inherits the built model, Deep Agents doesn't find our `nvidia` profile, and `read_file` appears in the subagent's tools.
- `for_code()` adapts the MCP tools for the `code` arm: it parses their JSON text, rewrites `type` lists that crash `langchain-quickjs` 0.4.3, and adds the `RETURNS` hints. The other arms get no such hints, so say so when reporting results.
- The benchmark records failures and never reruns them by itself. To rerun one, delete its file in `results/`, and say so when reporting results.
- Deep Agents changes quickly. Check the installed version's signatures before using an API from memory.
- Use uv and Python 3.14.

## Safety

- Each key goes to one container only. Never give a shell container a key, the Docker socket, or a network with internet access.
- Never run `docker compose config` without `--no-interpolate`, or `docker inspect` on `runner` or `gateway`: they print the keys.
- Only add a call to the gateway's allowlist if it reads.
- Use a read-only Notion integration shared with test pages only.
- Never commit or print `.env`.
- LangSmith receives the tasks, answers and Notion content of traced runs, with known keys masked.
- Never commit `results/`: transcripts contain Notion content.

## Status

The final run of 120 is done: `final.md` has the results and the recommended design for each arm. `report.md` has the research and the three earlier trials, which ran before the containers. Any more real runs need the owner's go-ahead.
