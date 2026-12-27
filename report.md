# MCP, bash and code mode for a Notion agent

26 December 2026

## Summary

This is the research and the early trials, in the order they happened. The final results are in [`final.md`](final.md), and replace the early numbers here.

- **Final result, 27 December:** over 120 runs, a shell with `curl` (`bash`) behind a gateway was the best default. It got 20 of 20 right without subagents, at 13,636 tokens per right answer. `mcp` used 137,143. `code` was about three times as fast as `bash` when reading 40 pages.
- **Code mode:** published work suggests it uses far fewer tokens than plain MCP, and our final run agrees. The evidence that it beats a shell is weaker. Our `code` arm is code mode. `bash` and `cli` also run code the model writes, but as shell commands with no typed functions.
- **Guides:** a short guide in the prompt was the cheapest change with the clearest effect.
- **Caching:** the endpoint caches long prompts by itself, which helps `mcp` and `code` most.
- **Subagents:** still unanswered. In the final run, the main agent mostly did the work itself.
- **Keys:** in 4 of 6 early `bash` runs, the agent printed the Notion token. Keys now stay out of the shells.

## Setup

This describes the early trials. The containers and shared guides came later.

One minimal LangChain Deep Agent runs the same task in four ways:

| Arm | Tools the model sees | Notion access |
|---|---|---|
| `mcp` | `execute` plus 24 Notion tools | Local `@notionhq/notion-mcp-server` 2.7.0 |
| `bash` | `execute` only | `curl` against the Notion REST API |
| `code` | `execute` plus `eval` | The same MCP tools, callable only from JavaScript the model writes |
| `cli` | `execute` only | Notion's official CLI, `ntn` 0.23.38 |

The `code` and `cli` arms were added after the smoke test. The `code` arm also gets parsed tool results and return hints for five read tools. The other arms get no such hints.

The model is `nvidia/nemotron-3.5-super-vl-120b-a12b` on NVIDIA's free endpoint. We avoided Nemotron 3 Ultra because Deep Agents 0.7.56 has a built-in profile for it that adds prompt text and favours domain tools over the shell, which could bias the comparison.

## Smoke test

Task: "List the pages you can see". One run per arm, both at the same time.

| | `mcp` | `bash` |
|---|---|---|
| Model calls | 4 | 3 |
| Input tokens | 30,439 | 2,728 |
| Output tokens | 365 | 703 |
| Total tokens | 30,804 | 3,431 |
| Average input tokens per model call | 7,610 | 909 |
| Time | 33 s | 20 s |

Both arms correctly reported that no pages were shared with the integration.

The likely cause of the gap is that the 24 tool definitions are sent with every model call. The test says nothing yet about tasks that return page content, where large API responses could change the result.

## First comparison on real pages

The test pages are one Notion parent page with nine subpages, built from this report. Each arm ran each task once, with the four arms running at the same time.

1. **Lookup:** "How many total tokens did the mcp arm use in the first smoke test?"
2. **Find and read:** "Which paper is by Abhishek Rai, and what caution is noted about it?"
3. **Many pages:** "Which sources sell a related product, and what caution is noted for each?"

Each cell shows total tokens, model calls and seconds:

| Task | `mcp` | `bash` | `code` | `cli` |
|---|---|---|---|---|
| 1. Lookup | 25,474 / 3 / 24 | 29,081 / 7 / 38 | 16,404 / 3 / 31 | 14,770 / 5 / 29 (rerun) |
| 2. Find and read | 49,004 / 5 / 56 | 22,345 / 6 / 64 | **Wrong:** 44,395 / 6 / 123 | 54,004 / 12 / 110 |
| 3. Many pages | 196,558 / 13 / 101 (rerun) | **Wrong:** 22,332 / 5 / 65 | 37,525 / 4 / 68 | 72,924 / 12 / 87 |
| Correct answers | 3 of 3 | 2 of 3 | 2 of 3 | 3 of 3 |

- **Both wrong answers were false negatives.** `code` said there was no paper by Abhishek Rai, and `bash` said no page listed sources that sell a product. Both pages were there. Transcripts weren't saved, so we don't know why.
- **Low token counts can mean a wrong answer.** `bash` was cheapest on task 3 because it gave up, so tokens should only be compared between correct answers.
- **Two first attempts gave no answer and were rerun once.** `mcp` on task 3 failed with a read timeout from NVIDIA's endpoint. `cli` on task 1 reached our 180-second limit, for an unknown reason. Tokens from failed attempts aren't counted.
- **The smoke test gap didn't hold on the lookup.** `bash` used slightly more tokens than `mcp` there, because it needed 7 model calls instead of 3.

## Research on code mode

In code mode, also called programmatic tool calling, intermediate results stay in the script. Only its final output returns to the model.

| Source | Finding | Caution |
|---|---|---|
| [Rai, Nov 2026](https://arxiv.org/abs/2611.19123) | 70–90% fewer tokens than plain MCP across three open-weight models. Success with Nemotron 3 Nano rose from 36.1% to 55.5% | One author, mock tools, 119 test instances from 21 templates |
| [Patel et al. (PwC), Aug 2026](https://arxiv.org/abs/2608.06370) | Matched or beat JSON tool calling in 11 of 14 models | In the parallel-call test, it only saved tokens above about 26 calls |
| [Claude docs](https://platform.claude.com/docs/en/agents-and-tools/tool-use/programmatic-tool-calling) | About 38% fewer billed input tokens on a 75-tool benchmark | Vendor's own figures. Cost rose about 8% on tasks with one or two sequential calls per turn |
| [Cloudflare, Feb 2026](https://blog.cloudflare.com/code-mode-mcp/) | Over 2,500 API endpoints behind two tools, in about 1,000 tokens | Vendor's own figures |
| [Port of Context, Mar 2026](https://portofcontext.com/blog/cli-vs-mcp-vs-code-mode) | Average tokens per Stripe task: CLI 59,296, MCP 42,248, code mode 24,577 | Sells code mode. One invoice task made up most of the CLI total |
| [Scalekit](https://www.scalekit.com/blog/mcp-vs-cli-use) | MCP used 4–32 times as many tokens as a CLI on GitHub tasks | Sells an MCP gateway. Did not test code mode |

Three points matter for this project:

1. **The best option depends on the task.** A shell is hard to beat on simple lookups. Code mode helps most with many calls or large results that can be filtered.
2. **Return types matter.** In Rai's study, removing the description of what each tool returns cut Nemotron 3 Nano's success from 55.5% to 16.0%. Our model is a larger relative, so the effect may differ.
3. **The `bash` arm is already close to code mode.** It can loop over and filter `curl` output in one command, although its prompt doesn't suggest it.

## Deep Agents code mode with the Notion tools

We checked `langchain-quickjs` 0.4.3, the Deep Agents interpreter, against the 24 Notion tools without calling a model.

| What the model is sent | Characters |
|---|---|
| JSON tool definitions (`mcp` arm) | 23,685 |
| Code stubs, plus the interpreter's 1,011-character base prompt | 12,786 |

These are characters, not tokens. The code figure excludes the definition of the `eval` tool itself and the return hints added later.

- **It crashes on three tools:** `API-patch-block-children`, `API-create-a-data-source` and `API-update-a-data-source`. The package can't handle schemas whose `type` is a list. Rewriting those as `anyOf` avoids the crash, and the code figure above includes that change. The `code` arm does this.
- **It has no return types:** all 24 tools show `unknown`. The `code` arm adds hints for five read tools.
- **Results arrive as wrapped text:** MCP results reach the script as text blocks, although the interpreter's prompt says they are already typed. The `code` arm parses them.
- **Approvals don't apply:** [tools called from code skip `interrupt_on` checks](https://docs.langchain.com/oss/python/deepagents/interpreters). A read-only Notion integration matters even more here.

## Next steps proposed after the first comparison

1. Build a runner that repeats each task, checks the answers, and saves token counts and full transcripts.
2. Record timeouts and failed attempts instead of rerunning by hand.
3. Use the transcripts to find out why `code` and `bash` missed pages that were there.
4. Run `code` with and without the return hints.

## Benchmark trials

Two trials of 12 runs each on 26 December 2026, one run per task and arm. The second put "In Notion," in front of each question. No run failed. Each cell has total tokens, then the share of input that was cached. ✗ is a wrong answer.

| Trial | Task | `mcp` | `bash` | `code` | `cli` |
|---|---|---|---|---|---|
| 1 | Lookup | 28,118 (47%) | 28,098 (0%) | 15,228 (29%) | 56,979 (24%) |
| 1 | Paper | 106,295 (62%) ✗ | 29,181 (32%) | 4,475 (0%) ✗ | 44,247 (21%) |
| 1 | Sellers | 70,222 (63%) | 5,140 (0%) ✗ | 170,823 (72%) | 35,249 (64%) |
| 2 | Lookup | 25,772 (34%) | 15,961 (29%) | 16,123 (28%) | 20,144 (23%) |
| 2 | Paper | 75,563 (65%) ✗ | 109,034 (55%) | 160,311 (63%) | 41,558 (11%) |
| 2 | Sellers | 108,027 (65%) | 45,765 (63%) | 67,357 (60%) | 60,131 (46%) ✗ |

- `mcp` gave the paper's arXiv number and caution but not its title, which the owner counts as wrong.
- The sellers answers were marked by Claude Code from reading them, because the runner can't mark them.
- With one run per cell, these can't rank the arms.

## Why `cli` struggled

Its prompt only named `ntn api v1/...` and `ntn api ls`. In the six trial runs:

- Every run listed all endpoints near the start, which adds about 3,400 characters to every later prompt.
- Most then guessed: `--body` isn't a flag, `ntn api POST /v1/search` isn't valid, and some endpoints they tried can't be called that way. The first lookup lost six calls to this.
- Search matches titles only, but the agent searched for words that appear inside pages. In the wrong sellers answer it never opened the source pages, and said the information wasn't there.

`cli` now has a short guide in its prompt, condensed from [Notion's CLI docs](https://developers.notion.com/cli/reference/commands.md). See the results below. The full docs are too large to give it: `ntn api v1/search --docs` alone prints about 103,000 characters.

## Prompt caching

An earlier version of this report said caching couldn't be measured. That was wrong: the client keeps the server's counts in each message's metadata, so the saved transcripts already had them.

- **The endpoint caches without being asked.** 53% of all input tokens in the 24 runs came from cache: `code` 63%, `mcp` 61%, `bash` 44% and `cli` 32%.
- **It caches in steps of 4,336 tokens.** Every count was a multiple of that, up to 17,344. None of the 67 calls with a prompt shorter than 4,336 tokens had a cache hit.
- **So big prompts look worse than they are.** `mcp` starts at about 7,400 tokens because of its tool definitions, and could reuse 4,336 of them on its first call. `bash` and `cli` start at about 500, so their early calls can't be cached.
- **Hits aren't guaranteed.** Some calls with a long enough shared start got none.

## Guides and subagents

A third trial of 30 runs on 26 December 2026, after `bash` and `cli` got short guides. One run per cell, showing total tokens. The `mcp` and `code` figures without a subagent are from trial 2, because those arms hadn't changed.

| Task | Subagent | `mcp` | `bash` | `code` | `cli` |
|---|---|---|---|---|---|
| Lookup | none | 25,772 | 5,053 | 16,123 | 4,750 |
| Lookup | isolated | 27,462 † | 14,763 | failed | 14,596 |
| Lookup | fork | 55,810 | 7,209 † | 66,923 | 21,782 |
| Paper | none | 75,563 ✗ | 27,398 | 160,311 | 23,687 |
| Paper | isolated | 161,353 ✗ † | 20,685 | 56,599 | 38,028 † |
| Paper | fork | 107,389 | 22,040 | 78,751 | 32,528 |
| Sellers | none | 108,027 | 21,214 | 67,357 | 78,819 |
| Sellers | isolated | 97,264 | 23,852 | 67,947 † | 34,586 |
| Sellers | fork | 59,575 | 31,064 | 119,333 | 45,251 |

✗ is a wrong answer, again `mcp` leaving out the paper's title. † means the main agent ignored the instruction to delegate and did the work itself. "Failed" was a read timeout at NVIDIA's endpoint. It wasn't rerun. Claude Code marked the sellers answers from reading them.

**The guides helped, `bash` most.**

| Three tasks, no subagent | Before | After |
|---|---|---|
| `bash` | 170,760 | 53,665 |
| `cli` | 121,833, one wrong | 107,256, all right |

- Both arms now answer the lookup in two tool calls.
- `bash` also moved to a newer API version, which its Markdown endpoint needs, so not all of its gain comes from the text.
- The `cli` sellers run still wandered: it listed every endpoint and looked for databases before reading the pages. That one run is most of its total.

**Subagents didn't clearly save tokens.** Of the 18 finished runs that delegated, 10 used more tokens than the same arm without a subagent and 8 used fewer.

- On the lookup, delegating always cost more. The job is too small to be worth handing over.
- On the two larger tasks, it went either way. With one run per cell, that is within normal variation.
- The main agent skipped delegating in 5 of 24 runs. Three others wasted a call by leaving out which subagent to use.

**A fork does reuse the cache, but only in arms with big prompts.** Its first call got 4,336 cached tokens in all six `mcp` and `code` runs. In `bash` and `cli` it got none, because the shared part is only about 1,000 tokens. A fork's prompt is also larger, so this didn't make it cheaper overall.

## What this suggests for a production build

These are early signs from single runs, not rankings.

- **Give the agent a short guide.** It was the cheapest change and had the clearest effect.
- **Don't add a subagent for small lookups.** Consider one when a task reads a lot that the main agent doesn't need to keep.
- **Keep the key away from the shell.** In 4 of 6 earlier `bash` runs the agent printed the Notion token, which sent it to the model provider. After the prompt said not to, none of the 18 `bash` and `cli` runs did. A prompt is not a safeguard, though. In production, a proxy could add the key outside the agent's reach.

## Limits

- Cached tokens are what NVIDIA's server reports. The free endpoint has no price per token, so we can't say what caching saves in money.
- The model is described as early access and the endpoint is shared, so results may shift over time.
- The `code` arm's return hints are extra help that the other arms don't get.
- The test pages are short and few. Larger pages and databases could change the results.
