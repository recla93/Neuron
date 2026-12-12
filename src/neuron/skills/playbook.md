# Neuron — Playbook

Persistent semantic memory across conversations.
Every exchange leaves traces in a graph; connections accumulate over time,
enriching responses with context that would otherwise be lost between sessions.

Works with any MCP-compatible client: Claude, GPT-4, Gemini, Ollama, or any
OpenAI-compatible endpoint.

---

## Flow Overview

```
User message arrives
      │
      ▼
[PRE]  neuron_pre_turn(topic, keywords)      ← single call: status + compact context
      │   Inject compact context into reasoning before responding
      ▼
      │   What sits AROUND the problem, with its history — a past decision, a bug solved once
      ▼
[RESPOND]  Generate response
      │
      ▼
[POST]  Extract concepts → neuron_store_turn → neuron_confirm (if context was useful)
```

---

## PRE — Load Context (before every response)

Run at the start of each turn, before generating the response.

### Shortcut — single call (recommended for all providers)
```
neuron_pre_turn(
  topic="<3-5 word summary of user message>",
  keywords=["<2-4 extracted keywords>"],
  max_tokens=200
)
```
Returns status + compact context in one call. Output example:
```
[neuron] ctx=backend turn=14 nodes=42 links=31(active 18)
links:kotlin_flow-[s]->coroutines|spring_boot-[m]->di | nodes:kotlin_flow(22),spring_boot(18)
```
Use this instead of separate `status` + `get_context` calls.

### Alternative — explicit steps (if you need separate control)

**Step 1 — Status check (first turn only)**
```
neuron_status
```
If `turn_count == 0` and `nodes == 0`: graph is empty, skip to RESPOND.

**Step 2 — Load context**
```
neuron_get_context(
  topic="<3-5 word summary of user message>",
  keywords=["<2-4 extracted keywords>"],
  depth=1,
  format="compact",
  max_tokens=150
)
```

**Inject context silently into your reasoning** before composing the response.
Do not show it to the user. Use it as invisible cognitive substrate:
- Referenced nodes → concepts already established in this relationship
- Links → known connections to leverage or extend
- High-salience nodes → what the user cares about most

> **Context inheritance:** if the active context has no results, `get_context`
> and `pre_turn` automatically search parent contexts (e.g. `default`).
> Results are annotated with `(from:<parent>)` when inherited.

### Skip PRE if
- Turn is purely procedural ("ok", "thanks", "yes/no" with no content)
- Graph is empty (first turn ever)

---

## POST — Save Turn (after responding)

Run after generating the response, for significant exchanges only.

### When to save
Save if the exchange introduced:
- New concepts, domain, or intent
- A question answered with substantive content
- A discovered connection worth remembering

**Skip** if the turn was: pure acknowledgement, reformatting, copy-paste,
or a one-word answer with no semantic content.

### Step 1 — Extract concepts

**Native extraction (Claude, GPT-4, Gemini, capable models):**
Extract internally before calling store_turn:

```json
{
  "topic": "main topic in 3-5 words",
  "domain": "free-form label, e.g. AI, backend, frontend, gaming, architecture, general — any works",
  "intent": "question|task|exploration|clarification|feedback",
  "sentiment": "neutral|positive|critical|urgent",
  "keywords": ["kw1", "kw2", "kw3", "kw4"],
  "entities": ["people", "technologies", "frameworks"],
  "tags": ["optional free labels"],
  "links": [
    {
      "source": "new_keyword",
      "target": "existing_keyword",
      "link_type": "cause-effect|analogy|evolution|contrast|deepening|instance-of",
      "weight": "strong|medium|tangential",
      "rationale": "brief explanation in 10-15 words"
    }
  ]
}
```

Keywords: abstract and generalizable. "contextual memory" not "the way you remember things".

Link weights:
- `strong` → same semantic area, direct impact on current reasoning
- `medium` → indirect but useful connection
- `tangential` → speculative, expires after 5 inactive turns

**Fallback (models that cannot do native extraction):**
```
neuron_auto(text="<full user message + assistant response>")
```
This runs heuristic NLP extraction server-side. Less precise but always works.
Not announced by default (tool diet): callable by name, or set `NEURON_TOOLS=all`.

### Step 2 — Screen for duplicates (optional, recommended for long sessions)
```
neuron_find_candidates(keywords=["kw1", "kw2", "kw3"])
```
If a candidate matches your keyword with high similarity, reuse the existing
keyword name (merge, don't create a duplicate node).

### Step 3 — Store facts
Save what is worth not repeating, as facts: progress, decisions, fixes and
debug findings, details, ideas, and what you learned about the user and their
habits. One sentence each, with its why. 0-3 per turn; none on a trivial turn.
```
neuron_store_turn(facts=[
  {"kind": "decision", "text": "chose https over wss: Turso rejects the ws handshake",
   "concepts": ["turso", "websocket"]},
  {"kind": "habit", "text": "the user checks CI after a push: do not poll it",
   "concepts": ["ci"]}
])
```
Kinds: `progress`, `decision`, `fix`, `fact`, `idea`, `user`, `habit`, `procedure`
(the steps of a task, in order, once an outcome proved them: pass `evidence`,
or it is dropped with a note), `measure` ("<what> on <data>: <result>", one
result per fact), `limit` ("When/If <condition>: <limit>", with `level`: `hard` or
`soft`), `surprise` ("Expected <X>, got <Y>", plus the cause if known), `pending` (something left to do: shown first at the
project's next session start; close it with a fact that `supersedes` it).
A pending says what it waits on with `waits_on`: `ready` (the default: it can be
done now), `awaiting_input` (the user's decision or data), `scheduled` with
`due: "YYYY-MM-DD"` (hidden until that day), `external` (another project's:
counted, not listed). The session start lists blockers, then `[next]` (the
newest ready one), then the rest, `[awaiting input]` last. To change the state,
store the pending again with `supersedes=<its id>`.
A fact you store that works on an open pending puts it `in_progress` by itself
(the reply says `works on pending #id`): when that work is done, close it with a
fact that passes `supersedes=<its id>`. The handoff reply lists what is still
`in_progress`. A fact that says that work is finished (fixed, done,
released, merged...) closes it by itself; the next session starts show it as
`closed automatically` until a new handoff: if it is not done, store it again.
A recalled `[progress · outdated]` is a state that has moved on: trust the newer facts.
Pass `store_turn(context=...)` with the `ctx=` of the latest recall header
(`[neuron] ctx=graymatter`): in Claude Desktop one gateway serves every session,
and without it a fact can land in the project of another session's newest message.
A procedure holds every step of its task, the shared ones too (the gate in the
release procedure): it is recalled alone.
Its concepts name the task (`websearch`, `release`), never the tool or client
alone (`opencode`): a procedure gains in recall when the message names a whole
concept, and a tool's name is in every message about that tool.
A procedure's text opens with the general condition, then the steps, then the
alternatives by what you see, each marked proven or untried: "When web search
fails (any client, any error): 1) ...; 2) .... If DuckDuckGo returns a captcha:
... (untried)." The one case that proved it goes in `evidence`. Written as one
client's incident, it reads as valid for that case only.
`habit` or `procedure`? Would it help in a session where that task never comes
up? Yes: a `habit` (a rule, preference or prohibition, shown at every session
start). No: a `procedure` (how to do that one task, recalled when it is named).
A date in a fact carries its year (`14/11/2026`, not `14/11`): a bare day
reads as this year's once the year has turned.
An attempt that failed is worth a fact too: a `decision` whose gist starts with
`tried:` and holds the number that closed it (`tried: X -> 1/13, dropped`), so
the next model does not propose it again.
A fact can point to an earlier one with `link: {type, to}`: `disputes` (it
corrects that fact; recall shows it beside it), `solves` / `failed_for` (a
solution that worked / did not, for a procedure; recall lists it under the
procedure, failed ones marked, so nobody retries them), `comes_from` (it comes
from that earlier fact: a progress from the idea it applied, a decision from the
measure that drove it; a decision or fix whose chain of `comes_from` reaches an
idea, a progress and a measure, surprise or limit shows `arc: ...` in recall).
An unknown kind is dropped with a note. A citation of `#id` in
the text is only a mention.
At the end of a block of work (a goal reached, the user stopping, before a
long pause), pass `store_turn(handoff="<where the work stands>")`: 1-3 sentences
of state. It replaces the current handoff, and the next session opens with it
(`last:`). Not what is left: each open item is its own `pending` fact, and the
session start lists them itself (2026-12-09: a handoff that pointed to a local
list opened a session on items already closed; a fact on the `handoff` concept
is plain progress, models never passed the id that made it one).
Concepts are 1-5 nouns that index the fact; they become the turn's keywords.
Facts are never evicted. An update is a new fact that replaces the old one:
pass `supersedes="<id>"`, the `#id` that `pre_turn` shows next to each fact.

Optional extras, as before: `topic`, `keywords`, `links` (typed edges between
concepts), `domain`, `intent`, `sentiment`, `entities`, `tags`, `references`.

### Step 4 — Confirm useful context (optional but valuable)
If the context loaded in PRE directly influenced the response (you referenced
a stored connection, recalled a prior concept, or built on a previous link):
```
neuron_confirm(
  keywords=["kw_that_was_useful", "another_useful_kw"],
  boost=2
)
```
This boosts salience of useful nodes so they surface more prominently next time.
Skip if the PRE context had no impact on this response.

---

## Semantic Flashes (depth 2-3 exploration)

Every 5-7 turns, optionally probe for lateral connections:
```
neuron_get_context(
  topic="<current topic>",
  keywords=["<current keywords>"],
  depth=2,
  format="full",
  max_tokens=300
)
```
Depth 2-3 traverses 2-3 hops in the graph, surfacing unexpected analogies
and cross-domain sparks. Use the result to enrich the response with a
connection the user may not have considered — without forcing it.

---

## Token Budget

| Use case | format | max_tokens |
|---|---|---|
| Standard context injection | compact | 150 |
| Detailed exploration | full | 400 |
| Lateral flash | full | 300 |
| Summary/status | full | 600 |

---

## Smart Activation Rules

| Turn type | PRE | POST |
|---|---|---|
| Substantive exchange | yes | yes |
| Procedural ("ok", "thanks") | skip | skip |
| First turn, empty graph | skip | yes |
| Pure reformatting | yes | skip |
| Domain shift detected | yes | yes (switch_context first) |

---

## Context Switching

If the user's topic shifts sharply to a different domain:
```
neuron_switch_context(context="new_domain")
```
Then run PRE normally for the new context.
Cross-domain links are preserved automatically; the graph inherits from parent contexts.

---

## Available Tools

| Tool | When to use |
|---|---|
| `neuron_pre_turn` | PRE: status + context in one call (recommended shortcut) |
| `neuron_status` | First turn — check if graph has history (if not using pre_turn) |
| `neuron_get_context` | PRE: load context with fine-grained control. Params: `format`, `max_tokens`, `depth` |
| `neuron_store_turn` | POST: save keywords, links, metadata |
| `neuron_confirm` | POST: boost salience of nodes that were actually useful |
| `neuron_auto` | POST fallback: heuristic extraction from raw text |
| `neuron_find_candidates` | POST: screen for duplicate keywords before storing |
| `neuron_summary` | Overview of top nodes and recent links |
| `neuron_forgotten` | Find concepts not touched in N turns |
| `neuron_flash` | Enable/disable semantic flash mode |
| `neuron_switch_context` | Switch active domain context |
| `neuron_list_contexts` | List all available contexts |
| `neuron_prune` | Force pruning of expired tangential links |
| `neuron_export` | Export full graph as JSON (analytics only) |
| `neuron_reset` | Clear graph and restart |
| `neuron_extract` | Heuristic concept extraction from raw text (no store) |
| `neuron_consolidate` | Merge near-duplicate nodes, archive orphans |
| `neuron_merge` | Merge two specific nodes into one |
| `neuron_dedup` | Toggle automatic duplicate screening |
| `neuron_help` | One-line reference for every command |
| `neuron_skill` | Serve this playbook (or the curated skill) on demand |

---

## Provider Compatibility

This skill is provider-agnostic. The only differences between providers are:
1. whether `neuron_pre_turn` is callable as an MCP tool
2. whether native concept extraction (POST Step 1) is available

### PRE — who uses what

| Client / Provider | Recommended PRE |
|---|---|
| OpenCode | `neuron_pre_turn(topic, keywords)` — single MCP call |
| Claude Desktop | `neuron_pre_turn(topic, keywords)` |
| Claude Code | `neuron_pre_turn(topic, keywords)` |
| Cursor | `neuron_pre_turn(topic, keywords)` |
| Any client with MCP tool access | `neuron_pre_turn(topic, keywords)` |
| Client where pre_turn is unavailable | `neuron_status` → `neuron_get_context(format="compact")` |

`neuron_pre_turn` is available on all standard Neuron MCP server deployments (v3.3+).
It internally calls the same resolution logic as `neuron_get_context` — no difference in
output quality, just one fewer round-trip.

### POST — extraction by model capability

| Provider | Native extraction | Recommended |
|---|---|---|
| Claude (Anthropic) | full | native |
| GPT-4 / GPT-4o (OpenAI) | full | native |
| Gemini 1.5+ (Google) | full | native |
| Ollama local 7B+ | partial | neuron_auto fallback |
| Ollama local <7B | unreliable | neuron_auto |
| Any OpenAI-compatible | depends on model | neuron_auto if unsure |

When in doubt, use `neuron_auto` — it is always safe.

---

## Graph Health (quick reference)

| Signal | Healthy | Warning |
|---|---|---|
| strong+medium ratio | >40% | <20% = links too weak |
| Link type variety | 3+ types | 1 type = instance-of bias |
| Nodes per turn | 3-5 avg | >8 = keywords too granular |
| Pruned/total | <30% | >50% = too much noise |

Check with `neuron_summary` every ~20 turns.
