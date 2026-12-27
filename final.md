# Final report: four ways to give an agent Notion

27 December 2026. 120 runs of one LangChain Deep Agent on `nvidia/nemotron-3.5-super-vl-120b-a12b`, each arm built as it would be for production. `report.md` has the research and the earlier trials.

## Summary

**Start with a shell and `curl` (`bash`) behind a gateway that holds the key.** It got all 20 of its runs without subagents right, and used the fewest tokens on the three small tasks. Consider **code mode** (`code`) when a task reads many pages and speed matters: it was about three times as fast as `bash` on the large task.

| Without subagents | `bash` | `cli` | `code` | `mcp` |
|---|---|---|---|---|
| Right answers, of 20 | **20** | 19 | 18 | 18 |
| Wrong answers | 0 | 1 | 0 | 0 |
| No answer | 0 | 0 | 2, model endpoint errors | 2, ran out of steps |
| Tokens used per right answer | **13,636** | 15,335 | 20,286 | 137,143 |

The last row counts all tokens, including runs that failed. Two runs that ran out of steps make up most of `mcp`'s.

## Results by task

Median of the right answers, five runs per cell. All runs used the same frozen prompts.

| Total tokens | `bash` | `cli` | `code` | `mcp` |
|---|---|---|---|---|
| Lookup: one fact on one page | **4,363** | 5,057 | 9,484 | 11,503 |
| Paper: find one page by its text | **10,969** | 11,238 | 16,147 | 31,217 |
| Sellers: compare all pages | **7,170** | 13,241 | 16,186 | 29,281 |
| Suppliers: read 40 pages | 30,486 | **21,144** | 23,180 | 125,816 |

| Seconds | `bash` | `cli` | `code` | `mcp` |
|---|---|---|---|---|
| Lookup | 12 | 16 | 16 | 12 |
| Paper | 51 | 53 | 33 | 34 |
| Sellers | 39 | 44 | 30 | 40 |
| Suppliers | 95 | 185 | **34** | 103 |

- **`mcp` costs most because every result stays in the conversation.** It can't trim a search result or combine pages before the model sees them, so each later call carries them all.
- **Caching narrows the gap but doesn't close it.** On the large task, 66% of `mcp`'s input came from cache. Leaving cached tokens out, it still used a median of 53,486, against 19,450 to 30,486 for the others.
- **`code` was fast because its scripts read pages in parallel.** The two shell guides show a loop that reads them one at a time, and `ntn` makes two requests per page. A parallel loop might close much of that gap. We haven't tested one.

## What went wrong

- **Filtering by keyword missed answers.** Three runs, two `cli` and one `code`, searched the 40 reviews for words like "failed" and missed three that said "did not pass". They reported 3 suppliers instead of 6, with a confident wrong total. All three were in the subagent set, but none had delegated. The same thing that saves tokens, not showing the model everything, can hide the answer.
- **Typed page IDs skipped a page.** One `cli` run copied IDs by hand and left out a source, as in the pilot. The guide says to loop over the search results, but the agent didn't always do so.
- **`mcp` ran out of steps twice.** It read the 40 pages one at a time until our limit of 60 steps, using over 800,000 tokens each time without an answer. The other three runs read them in batches.
- **NVIDIA's endpoint failed three runs:** two `code` and one `cli`. That is the service, not the arm. They were not rerun.

On the large task, counting all three subagent settings (15 runs per arm):

| | `bash` | `mcp` | `code` | `cli` |
|---|---|---|---|---|
| Right | **15** | 13 | 12 | 12 |
| Wrong | 0 | 0 | 1 | 2 |
| Ran out of steps | 0 | 2 | 0 | 0 |
| Endpoint error | 0 | 0 | 2 | 1 |

## Which arms are code mode?

In code mode, the model writes a script that calls tools, and only what the script prints comes back to it.

- **`code` is code mode.** The Notion tools are loaded into a JavaScript sandbox as functions, and the model writes scripts against them.
- **`bash` and `cli` are close.** The model also writes code that can loop and filter, but as shell commands. It has no typed functions to call, so it must know the endpoints or commands. That is what their guides are for.
- **`mcp` isn't.** It calls one tool at a time, and every result goes into the conversation.

In one run of the large task, a single script read all 40 pages and returned about 5,000 characters instead of roughly 30,000. The next two scripts reused that data with no more Notion calls. More scripts isn't always better, though: that run used 73,827 tokens, while one that read everything in two scripts used 20,495. Both were right.

**Load the tools up front, or let the agent search for them?** Our `code` arm loads its 5 tools up front, which suits a small, known set. For a very large API, [Cloudflare's server](https://blog.cloudflare.com/code-mode-mcp/) gives the model just two tools, `search()` and `execute()`. Cloudflare says that covers over 2,500 endpoints in about 1,000 tokens, against 1.17 million for one tool per endpoint. We haven't tested that approach.

## Subagents: no answer yet

The large task was meant to give subagents a fair chance, but **the main agent did the work itself in 36 of 40 runs**, although its prompt told it to delegate. So those runs mostly measure the same agent with a longer prompt, and can't show what a subagent saves.

It delegated in most runs of the earlier trial, when the prompts were shorter. One possible reason is that a detailed guide makes the agent feel able to do the job, but we haven't tested that.

For production, don't rely on a prompt to delegate. If the main agent must not do the work, don't give it the tools: let only the subagent have them.

## How to build each arm

**All of them**

- Keep keys out of the agent's reach. A gateway added the Notion token and only allowed four kinds of read call. The shells had no keys and no internet access.
- Give the agent a short guide with facts it can't guess. The key ones here: search matches titles only, and an empty search lists everything.
- Offer only the tools the job needs. Cutting `mcp` from 24 tools to 5 took its first prompt from about 7,360 tokens to 2,320, even with a guide added.
- Trace every run. LangSmith recorded tokens, cached tokens, scores and transcripts without changing what the model sees, and with known keys masked.

| Arm | Use it when | Build it with |
|---|---|---|
| `bash` | There is a simple HTTP API and you can run a locked-down shell. The best default here | Example commands that trim results with `jq`, and a loop over search results. Consider parallel reads |
| `code` | Tasks read or combine many items, or time matters | Hints for what each tool returns, since MCP servers often don't say. Parallel reads in one script |
| `cli` | The vendor's CLI does something the API makes hard | A pinned version and its API version set. Here it added little over `curl`, and was slower |
| `mcp` | You can't run a shell or scripts, or need ready-made tools and approvals per call | Few tools, a step limit, and a cap on result size. Avoid it for reading many pages |

For `bash`, `cli` and `code`, tell the agent to read the text itself when wording matters, rather than filter by keyword.

## How far to trust this

- One model, one small workspace of 10 pages, then 50, and four questions. Five runs per cell show large differences, not small ones: `bash` and `cli` are close.
- The guides were tuned on the first three tasks in a 12-run pilot, which isn't counted here. The large task was held out until the prompts were frozen.
- `code` also gets hints about what tools return. The other arms don't.
- Of the 115 answers, the automatic check left 49 open. Claude Code marked those right after reading them. They are in LangSmith's review queue for the owner to confirm.
- NVIDIA's free endpoint has no price per token, so tokens stand in for cost.
- The local MCP server is no longer maintained by Notion. Its hosted one may do better.

**Docker images:** these runs used Debian-based images. The repo now uses Wolfi, a smaller base with newer tools such as `curl` and `jq`, and no `perl`. The benchmark hasn't been repeated on it.

## If this goes further

1. Give the tools only to the subagent, then repeat the large task. That would answer the subagent question.
2. Try parallel reads in the `bash` guide.
3. Add a line about reading rather than filtering, and see if the wrong totals stop.
