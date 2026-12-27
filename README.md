# notion-bash-agent

A minimal [Deep Agent](https://docs.langchain.com/oss/python/deepagents) with only Notion and Bash, for comparing token usage. Run the same task each way:

| Arm | How it reaches Notion |
|---|---|
| `mcp` | The read tools of Notion's local MCP server, plus a shell that can't reach Notion |
| `bash` | Only a shell, calling the Notion API with `curl` and `jq` |
| `code` | The same MCP tools, but only callable from JavaScript the model writes, plus a shell that can't reach Notion |
| `cli` | Only a shell, calling Notion's official CLI, `ntn` |

Each arm's prompt has a short guide with the same facts about Notion.

**Results:** see [`final.md`](final.md).

## Setup

You need Docker, with Compose.

1. Create a **read-only** integration at <https://www.notion.so/profile/integrations> and share a few test pages with it.
2. Copy `.env.example` to `.env`. Add a free NVIDIA key from <https://build.nvidia.com> and your Notion token.
3. To see runs in LangSmith, add its key too. This sends it the tasks, answers and any Notion content the agent reads.

## Run

`run.sh` builds and starts the containers, then runs a command in the `runner` container:

```bash
./run.sh notion-bash-agent mcp "List the pages you can see"  # or bash, code, cli
docker compose down                                          # stop the containers
```

## Benchmark

```bash
./run.sh notion-bash-bench --tasks lookup paper sellers  # 3 tasks x 4 arms x 5 repeats = 60 runs
./run.sh notion-bash-bench --summary                     # only summarise saved records
```

Each run is saved as a JSON file in `results/final/`, with its answer, token counts and transcript. Restarting skips runs that already have a file, including failed ones. To rerun one, delete its file. If you change the questions or an arm's prompt, use a new folder with `--out results/<name>` so old and new records don't mix.

The fourth task, `suppliers`, needs 40 made-up pages in Notion. `python -m notion_bash_agent.suppliers` prints them.

### Subagents

By default one agent does everything. With `--subagents`, the main agent is told to hand the Notion work to a subagent with the same tools:

- `isolated`: the subagent sees only the instructions the main agent writes for it.
- `fork`: the subagent also gets the conversation so far, and its prompt starts exactly like the main agent's so the server can reuse its cache. Deep Agents marks this mode as experimental.

```bash
./run.sh notion-bash-bench --repeats 1 --subagents isolated
```

Token counts include the subagent's calls. These records have the mode in their file name, so they can share a folder with the others.

Some answers need a person to check them. These have `"correct": null` and `"status": "ok"`, and count as "To review" in the summary. Change `null` to `true` or `false` in the file, then run `--summary` again.

`results/` is not in git because transcripts contain Notion content. Keys are removed before saving, but only where they appear exactly as in `.env`.

### LangSmith

With `LANGSMITH_API_KEY` set, each run is also a trace. The tasks are a dataset called `notion-bash-agent`, and each arm and subagent mode is an experiment on it. Answers the automatic check can't judge go to a review queue. A LangSmith problem is printed and doesn't stop a run.

## Reading the numbers

- The model is `nvidia/nemotron-3.5-super-vl-120b-a12b` on NVIDIA's free trial endpoint, which is rate limited. NVIDIA's servers see the task and any Notion content the agent reads.
- `input_tokens` is the whole prompt, and `cached_tokens` is the part of it that the server reused from an earlier request. The summary shows the cached share of input.
- Results vary between runs, so repeat each task and check the answers are correct.
- Notion no longer maintains the local MCP server and says its hosted one uses far fewer tokens. Results here don't represent Notion MCP in general.

## Safety

This is an experiment, not a finished product. Use a Notion workspace or pages you'd be happy to share: whatever the agent reads goes to the model provider, and to LangSmith if you turn it on.

The model's commands run in containers that hold no keys and have no internet access:

| Container | Holds | Can reach |
|---|---|---|
| `runner`: the agent, benchmark and MCP server | NVIDIA and LangSmith keys | Everything |
| `gateway`: adds the Notion token, and only allows the read calls the arms need | Notion token | Notion |
| `shell-bash`, `shell-cli` | Nothing | `gateway` |
| `shell-mcp`, `shell-code` | Nothing | Nothing |

In the `code` arm, the model's JavaScript runs inside the `runner` container, in a QuickJS sandbox with no access to files, the network or the environment beyond the Notion read tools.

The gateway limits what the agent can do, but not which pages it can read: that is up to what you share with the integration. Pages can also contain text that tries to steer the agent.

Each run starts with its shell's files and processes cleared. Don't run `docker compose config` without `--no-interpolate`: it prints the keys.

## Checks

```bash
uv run ruff check && uv run pytest
```

## License

[MIT](LICENSE)
