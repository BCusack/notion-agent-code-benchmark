# The final run

Updated 27 December 2026. **Done: see `final.md` for the results.** The plan is kept here for reference. Read `AGENTS.md` for the project rules and `report.md` for results so far.

## Decisions by the owner

- A paper answer without the title "Beyond Plain MCP" is wrong.
- The goal is to learn how to architect each arm in a production build.
- `cli` may need docs or context, so it now has a short `ntn` guide in its prompt. This replaces an earlier decision not to give it an example. `bash` gets a matching guide.
- Use Docker to set the NVIDIA key, make more use of LangSmith, put all fixes and arm optimisations in first, then do a final run and write `final.md`.

## Setup on a new machine or checkout

1. Install Docker and run `uv sync`.
2. The owner needs to create `.env` from `.env.example`. It is not in git, and agents must not read it.
3. Check with `uv run ruff check && uv run pytest`. This needs no keys.

## Goal

Compare each arm as it would be built for production, with enough repeats to trust the result, and write it up in `final.md`.

## 1. Docker: each key only where it's needed

| Container | Holds | Can reach |
|---|---|---|
| `runner`: the agent and benchmark, plus the MCP server | NVIDIA and LangSmith keys | The internet, `gateway` and the shells |
| `gateway`: small proxy that adds the Notion token | Notion token | Notion only, by its own allowlist |
| One shell per arm: `curl`, `jq` and `ntn` | No keys | `gateway` only for `bash` and `cli`. Nothing for `mcp` and `code`, whose Notion access is their tools |

- Compose fills in each key from `.env`, one service at a time. `.env` is never copied into an image or mounted.
- The gateway allows only the read calls the tasks need: search, read a page or its blocks, and query a data source. All arms go through it, so they share the same limits.
- The model's commands run in its arm's shell container, through a small command service there. The runner doesn't get the Docker socket, which would give it control of the host.
- Files and processes are cleared between runs. Until now, `/tmp` was shared by all arms.
- Never run `docker compose config` on this project without `--no-interpolate`: it prints the keys.

## 2. Arm optimisations

| Arm | Change | Why |
|---|---|---|
| `mcp` | Offer only the read tools the tasks need, not all 24. Add a short guide | Every call carries all the definitions. It searched for page text, which never matches, and left out the paper's title |
| `code` | Same tools and guide. Tell it to read many pages in one script, one `eval` at a time | One paper run took 18 calls, mostly searches that can't match |
| `cli` | Say `ntn api v1/...` already picks the method, and to list then read pages in one command | One sellers run spent 6 of its 10 calls on empty searches and syntax errors |
| `bash` | Point at the gateway, with no token header. Trim search results with `jq` (`cli` does too) | Shorter commands, smaller results and no token to leak |

All four guides state the same Notion facts, such as search matching titles only. Only the syntax differs.

## 3. Other fixes

- Use a longer read timeout for NVIDIA. Still record failures, and never rerun them silently.
- Report cached tokens in LangChain's standard field, so LangSmith shows them too.

## 4. LangSmith

- One trace per run, labelled with arm, subagent mode, task, repeat and commit.
- The tasks and expected answers become a dataset, with one experiment per arm and mode, so arms can be compared side by side.
- Automatic checks are saved as scores. Answers they can't judge go to a review queue for the owner.
- Known keys are masked before anything is sent.
- Traces contain the test pages' text, so this sends it to LangSmith. The local records in `results/` stay the source for `final.md`, because basic traces are kept for 14 days.

## 5. Run

1. Check everything with a stand-in model and Notion. No keys.
2. Pilot: 12 real runs, the three existing tasks once per arm. Fix problems, then freeze the prompts.
3. Final: 120 real runs in `results/final/`.
   - 80 without subagents: 4 arms, 4 tasks, 5 repeats.
   - 40 with subagents: the new large task only, 4 arms, isolated and fork, 5 repeats.
4. Write `final.md`: correct answers, tokens, cached share, time, failures, and a recommended production design for each arm.

The new large task needs 40 made-up test pages in Notion, from `suppliers.py`. Add them after the other 60 runs, so the three existing tasks still search the same small set of pages. The prompts are frozen before any arm sees it, so it also tests whether the guides work beyond the tasks they were tuned on.

## Tasks and expected answers

The test pages are under "Agent token experiment" in Notion, shared with the `notion-bash` connection. Don't edit them between runs.

| Task | Correct if the answer has |
|---|---|
| In Notion, how many total tokens did the mcp arm use in the first smoke test? | 30,804 |
| In Notion, which paper is by Abhishek Rai, and what caution is noted about it? | Beyond Plain MCP; one author, mock tools, 119 instances from 21 templates |
| In Notion, which sources sell a related product, and what caution is noted for each? | Exactly four: the Claude docs (Anthropic), Cloudflare, Port of Context and Scalekit, each with its caution |

For the third task, answers may mention the two research papers as excluded, so a person reviews them.

## Things we learned

- NVIDIA's endpoint sometimes times out. The client's default read timeout ended one `mcp` run.
- Users report a limit of about 40 requests a minute. Four arms at once worked. More parallel runs are untested.
- Cache hits can carry over between runs, so the order and timing of runs may affect the cached share.
