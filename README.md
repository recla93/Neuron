<!-- ════════════════════════════════════════════════════════════════════ -->
<!--                            NEURON · README                            -->
<!-- ════════════════════════════════════════════════════════════════════ -->

<div align="center">

<img src="assets/neuron-logo.png" alt="Neuron logo" width="360">

<h1>🧠 Neuron</h1>

<h3>Persistent semantic memory for AI — an MCP server that lets any LLM <em>remember</em>.</h3>

<p>
Neuron gives your AI a brain that lasts beyond a single chat. Every exchange becomes
concepts, links and vector embeddings in a living graph — so the model recalls what
you discussed yesterday, connects ideas across topics, and gets smarter the more you use it.
</p>

<br>

<!-- ── identity badges ─────────────────────────────────────────────── -->
<img alt="version"  src="https://img.shields.io/badge/version-7.1.0-7c8cff?style=flat-square">
<img alt="license"  src="https://img.shields.io/badge/license-PolyForm_NC_or_Internal_Use-4be1a0?style=flat-square">
<img alt="python"   src="https://img.shields.io/badge/python-3.10_--_3.14-3776AB?style=flat-square&logo=python&logoColor=white">
<img alt="protocol" src="https://img.shields.io/badge/protocol-MCP-000000?style=flat-square">
<img alt="platform" src="https://img.shields.io/badge/platform-Windows_·_macOS_·_Linux-8b93b8?style=flat-square">
<img alt="status"   src="https://img.shields.io/badge/status-beta-ffb84d?style=flat-square">

<br><br>

<!-- ── nav buttons ─────────────────────────────────────────────────── -->
<a href="#-quickstart"><img alt="Quickstart" src="https://img.shields.io/badge/⚡_Quickstart-1a2350?style=for-the-badge"></a>
<a href="#-how-it-works"><img alt="How it works" src="https://img.shields.io/badge/🧠_How_it_works-1a2350?style=for-the-badge"></a>
<a href="INSTALL.md"><img alt="Install" src="https://img.shields.io/badge/📥_Install-2ea44f?style=for-the-badge"></a>
<a href="docs/DEVELOPER.md"><img alt="Docs" src="https://img.shields.io/badge/📖_Docs-1a2350?style=for-the-badge"></a>
<a href="CHANGELOG.md"><img alt="Changelog" src="https://img.shields.io/badge/📜_Changelog-1a2350?style=for-the-badge"></a>

</div>

---

## ✨ What is Neuron?

Neuron is a **local-first [MCP](https://modelcontextprotocol.io) server** that gives large
language models **long-term, associative memory**. Point any MCP client at it (Claude,
Cursor, OpenCode, VS Code, ChatGPT via a bridge, and more) and across every conversation
Neuron builds a **concept graph**:

- every meaningful turn stores **facts** (a decision, a fix, an idea, how you work) indexed by
  **concepts** with multilingual **vector embeddings** and typed **semantic links**, organized
  into topic **contexts**;
- retrieval finds the *right* fact even without an exact hit: vector similarity to the message,
  a bonus when the message names one of the fact's concepts, shared wording, and a newer fact on
  the same subject brought beside the old one;
- when a question comes back, the answer from last time comes back with it (**already seen**);
- it runs **local-first** (one `.db` file per context, nothing leaves your machine) and can
  optionally back a **shared team memory** on Turso Cloud where several people write into the
  same brain at once.

It is for **anyone who works with AI**: developers in every phase of their work, and anyone
who uses an MCP client as their assistant.

> **In one line:** stop re-explaining context to your AI every session. Neuron remembers.

### Neuron and Gray Matter

Neuron comes with **[Gray Matter](https://github.com/recla93/gray-matter)**, its orchestrator and access point,
installed by default (you can opt out during the install). Gray Matter gives Neuron:

- **hooks**: the memory is recalled before every message and the save is checked after,
  without the model having to remember to ask;
- **one access point**: your clients register a single server, which serves Neuron and any
  module added later;
- the **control center**, a local web view of the memory.

Neuron also works alone, as a plain MCP server: see [Option C](#option-c--standalone-mcp-no-gateway).

---

## 🌟 Highlights

|  | Feature | What it means for you |
|---|---|---|
| 🧩 | **Associative memory** | Facts recalled by meaning and by the concepts a message names; concepts linked by typed, Hebbian-reinforced links that fade when unused. |
| 🌐 | **Any MCP client** | Claude Desktop/Code, Cursor, OpenCode, VS Code, Windsurf, Zed, Cline/Roocode, Continue, Cody, Amazon Q — plus ChatGPT via an HTTP bridge. |
| 💾 | **Local-first, zero setup** | Embedded libSQL with native `vector_distance_cos()`. One file. No server, no port, no cloud required. |
| 👥 | **Shared team brain (optional)** | Flip on Turso Cloud and everyone writes into one graph — atomic, concurrent, no one's save clobbers another's. |
| 🎯 | **Quality at the door** | A curation gate drops filler, folds duplicates and canonicalizes links, so the graph stays clean instead of bloating. |
| 📖 | **Typed facts** | The unit of memory is a fact — a decision, a fix, an idea, who you are, how you work — one sentence with its why, indexed by concepts. Append-only: a newer fact supersedes an older one, nothing is evicted. |
| 🕰️ | **See your memory** | The control center's **Grafi** view shows concepts, facts, the knowledge base and the bridges as one interactive graph; a self-contained HTML visualizer replays the memory turn by turn. |
| 🩺 | **Batteries-included tooling** | Cross-platform CLI (`neuron register` / `doctor` / `console`), the shared web control center (`neuron gui`), and a full test suite. |

---

## 🧠 How it works

Neuron runs a simple **two-step loop** around every substantial turn:

```
        ┌─────────────────────────────────────────────────────────┐
        │  1. pre_turn(topic)                                     │
        │     → loads the facts that matter BEFORE you reply      │
        └─────────────────────────────────────────────────────────┘
                              │  the model answers, now informed
                              ▼
        ┌─────────────────────────────────────────────────────────┐
        │  2. store_turn(facts=[{kind, text, concepts}])          │
        │     → saves what is worth not repeating, as facts       │
        └─────────────────────────────────────────────────────────┘
```

Each **fact** is one sentence with its why and a kind (`progress`, `decision`, `fix`,
`fact`, `idea`, `user`, `habit`, `procedure`, `pending`); a newer fact can **supersede** an older one, which stays on
disk but leaves recall, and `retire` takes one out with no replacement (reversible). A `progress`
fact followed by three newer ones on its subject is shown as **outdated**: the state moved on. Facts are indexed by **concepts**: each concept is a **node**
(keyword + embedding + salience + domain), each
relationship a **typed link** (`cause-effect`, `analogy`, `evolution`, `contrast`,
`deepening`, `instance-of`). Links that keep co-activating get **reinforced**; idle tangential
ones get **pruned**; concepts you stop touching lose salience and fade to **dormant**. Facts
never fade: they leave recall only when superseded or retired. Fact recall scores each active
fact by cosine similarity to the message, plus a bonus when the message names one of its
concepts, plus shared wording; concepts (nodes) are ranked by similarity, salience and recency.
The thresholds are measured on the sets in [`bench/`](bench/) (see **Benchmarks** below).

---

## ⚡ Quickstart

### Option A — One-click installer (recommended)

The installer sets up **Neuron + Gray Matter** in a single venv (it fetches Gray Matter
for you), registers the gateway in your MCP clients, and creates a Desktop shortcut to
the control center.

```bash
git clone https://github.com/recla93/Neuron.git
cd Neuron
```

| Platform | Action |
|---|---|
| **Windows** | Double-click **`install.cmd`** (or `.\install.ps1` from a terminal) |
| **macOS** | Double-click **`install.command`** (or `sh install.sh` from a terminal) |
| **Linux** | `sh install.sh` from a terminal |

No Python? The installer bootstraps it (winget on Windows, brew/apt on Linux/macOS).
Pre-built `pyturso` wheels are bundled — no C/Rust compiler needed.

### Option B — pip (source checkout, to develop Neuron)

Development happens in the umbrella repo, which holds Neuron and its modules:

```bash
git clone https://github.com/recla93/GrayMatterEnvironment.git
cd GrayMatterEnvironment/neuron
pip install -e ".[dev]"        # editable install with test deps
pip install "neuron[cloud]"    # optional: Turso Cloud support
```

### Option C — Standalone MCP (no gateway)

If you prefer Neuron without Gray Matter:

```json
// ~/.config/opencode/opencode.json  (or your client's MCP config)
{
  "mcp": {
    "neuron": { "command": ["python", "-m", "neuron"], "type": "local" }
  }
}
```

Or register across all clients at once:

```bash
neuron register                # registers in Claude Desktop, Cursor, VS Code, etc.
neuron doctor                  # verify registrations, fix stale entries
```

📖 Full instructions, the manual path and troubleshooting live in **[INSTALL.md](INSTALL.md)**.

---

## 🔌 Mounting in an MCP client

> **🧠 Recommended: the Gray Matter gateway**, installed with Neuron by default.
> [Gray Matter](https://github.com/recla93/gray-matter) registers **one** server
> in your clients and runs Neuron (and any other module) as warm managed workers — plus
> the memory hooks, a context cache and cross-store bridges.
> One command does everything (register, hooks, plugins, manifest):
> `gray-matter install`. AI agents: follow [`INSTALL-AI.md`](INSTALL-AI.md).
> The table below is the **standalone** path.

Neuron is a **local stdio MCP server** — your client launches it as a subprocess. "Mounting"
just means registering that launch command; on Windows the installer can do it for you.

| Client | How to mount | Notes |
|---|---|---|
| **Claude Desktop, Cursor, OpenCode** | auto-registered by `install.ps1` (or `neuron register`) | restart the client |
| **Claude Code, VS Code, Zed, Windsurf, Cline/Roocode, Continue, Cody, Amazon Q** | add the launch command (`python -m neuron`) | local stdio |
| **ChatGPT / OpenAI** | via an HTTP bridge — see the **[Bridge guide](docs/BRIDGE.md)** | Developer Mode, paid plans |

Ready-made JSON snippets for every client live in [`clients/`](clients/). Example — OpenCode
(`~/.config/opencode/opencode.json`):

```json
{
  "mcp": {
    "neuron": { "command": ["python", "-m", "neuron"], "type": "local" }
  }
}
```

---

## 💾 Storage: local, or shared on Turso Cloud

Neuron resolves its storage tier automatically, in this order:

1. **Turso Cloud** — when `TURSO_DATABASE_URL` + `TURSO_AUTH_TOKEN` are set. Memory is shared
   across machines and people; `vector_distance_cos()` runs server-side.
2. **Local pyturso** — embedded libSQL, native vector search, one local file *(the default)*.
3. **stdlib sqlite3** — last-resort fallback, Python-side cosine similarity.

One connection layer serves all three, so working solo vs. as a team is **just a connection
string** — no code changes. Turn on the cloud in one step:

```bash
pip install "neuron[cloud]"
neuron connect                      # prompts, live-tests the connection, saves to .env
```

👥 Running a whole team on one brain? See the **[Team guide](docs/TEAM.md)**.

---

## 🕰️ Graph Visualizer

The everyday view is the control center: `neuron gui` (or `gray-matter gui`) → **Grafi**
shows Neuron's concepts and facts, NeuRAG's nodes and the bridges together; click a concept
to read its active facts, drag from a concept to a knowledge node to create a bridge.

From a source checkout there is also a **self-contained HTML visualizer**:
`neuron manage --visualize` or `python scripts/generate_graph_html.py`. It reads through
Neuron's own engine (so it sees the cloud too) and gives you:

salience-sized, domain-colored nodes · Hebbian-thickened edges · drift-link styling ·
dormant fading · neighborhood highlight · search · domain/type filters · an **insights panel**
(hubs, most-salient, dormant, strongest synapses, cross-context bridges) · a **Replay slider**
that animates your memory growing turn by turn · and an Obsidian-style 🎨 appearance editor.

---

## 🧰 MCP tools

Tool names are bare (`pre_turn`, not `neuron_pre_turn`). MCP clients prefix them
with the server name (`mcp__neuron__pre_turn`, or `mcp__gray-matter__pre_turn`
behind the gateway). Admin tools are callable but not announced unless
`NEURON_TOOLS=all`.

<details>
<summary><strong>The core loop</strong></summary>

| Tool | Description |
|---|---|
| `pre_turn(topic)` | **Before replying** — the facts relevant to the topic, each with its `#id`, plus the stimulus |
| `store_turn(facts=[{kind, text, concepts}])` | **After replying** — save 0-3 facts; `supersedes=<#id>` replaces an older one; `links` and `references` optional |
| `confirm(facts=[#id])` | A recalled fact helped (`keywords` boosts concepts; negative `confidence` refutes) |

</details>

<details>
<summary><strong>Search, curation & contexts</strong></summary>

| Tool | Description |
|---|---|
| `status` / `summary` | Graph state · top nodes and recent links |
| `switch_context` / `list_contexts` | Switch / list domain contexts (e.g. `java/spring`) |
| `help` | One line per command; the playbooks are `neuron://skill/...` resources |
| `self_note(kind, text, ...)` | SELF (experimental, only with `self.flag` in the graphs folder): the model's portrait or an episode in its own context `self/<model>`; `off=true` stops it for the session |

</details>

<details>
<summary><strong>Admin (not announced by default)</strong></summary>

| Tool | Description |
|---|---|
| `get_context(topic, ...)` | Related nodes/links; `format=compact` for injection (`pre_turn` covers it in the loop) |
| `find_candidates(keywords)` | Similar existing keywords |
| `forgotten` / `recall` | Concepts idle for N turns (`facts=true`: dormant facts, what a flash shows) · bring an archived node back |
| `dismiss(keywords)` | Negative feedback: lower salience and trust of misleading associations |
| `merge(canonical, aliases)` / `consolidate` | Absorb duplicates into one · merge near-duplicates by cosine |
| `retire(facts)` | Take facts out of recall with no replacement; `restore=true` brings them back |
| `export` | Export the graph as JSON |

`dedup`, `flash`, `reset`, `prune`, `introspect`, `vector_search`, `skill`, `auto` and `extract`
were removed in 7.1.0 (see the [CHANGELOG](CHANGELOG.md)).

</details>

---

## 🏗️ Architecture

```
neuron/
├── src/neuron/
│   ├── server.py        # MCP server: 17 tools, handshakes, skill delivery
│   ├── models.py        # Dataclasses: Node, Link, Graph
│   ├── db.py            # 3-tier DB: Turso Cloud → pyturso → sqlite3
│   ├── registry.py      # Multi-context graph registry (java/spring, python/django)
│   ├── extraction.py    # SemanticExtractor: keyword/topic/domain (0 LLM tokens)
│   ├── search.py        # Fact recall (cosine + named concepts + wording), linear scan
│   ├── stimulus.py      # Spreading activation, flash, auto-link
│   ├── curation.py      # Quality gate: drops verbs, paths, phrases at write time
│   ├── funnel.py        # Skill delivery: signpost + packaged skill files
│   ├── clients.py       # MCP client registration (7 clients, TOML/JSON/JSONC)
│   ├── connect.py       # Turso Cloud onboarding (connect → probe → save)
│   ├── config.py        # Centralized paths & slug (SSOT, no circular imports)
│   ├── console.py       # Dev Console: one-shot or watch mode graph snapshot
│   └── skills/          # Packaged skill files (playbook, curated memory)
└── tests/               # Test suite (unit tests, mocked — no network)
```

**Key design decisions:**

- **Multi-context graph**: contexts form a tree (`java` → `java/spring`) with inheritance.
- **Curation gate**: bad keywords (verbs, paths, phrases) are dropped or remapped at write time.
- **3-tier DB**: Turso Cloud → pyturso (native vector SQL) → sqlite3 (stdlib fallback).
- **0-token extraction**: keyword/topic/domain extraction via regex + heuristics, no LLM calls.
- **Spreading activation**: BFS on the graph to propagate importance from seed nodes.

---

## 📏 Benchmarks

`bench/run.py` writes a fixed memory (the `facts` of a set) through the public tool path, in a
throwaway graph, then asks each real message through the path the hook uses and checks which
expected facts come back. It runs on the real embedder and never touches your memory.

```bash
python neuron/bench/run.py --mode message
```

| Set | Facts | Messages | What it tests |
|---|---|---|---|
| `recall.json` | 34 | 22 | real messages, Italian |
| `recall_en_all.json` / `recall_en_text.json` | 34 | 22 | the same, in English |
| `recall_proc.json` | 41 | 14 | procedures recalled when the task is named |
| `recall_tried.json` | 30 | 24 | rejected ideas proposed again in other words |

Results are kept in [`bench/results/`](bench/results/). On `recall.json`, message mode:

| Run | Expected facts found | Messages complete | Unexpected facts / message | Facts on off-topic messages |
|---|---|---|---|---|
| F0, node recall (v1 set) | 14/31 (0.45) | 10/20 | 0.90 | 3 |
| F2, fact recall (v1 set) | 16/31 (0.52) | 11/20 | 0.50 | 0 |
| N7, current (v2 set) | 21/33 (0.64) | 14/22 | 0.73 | 0 |

On the v1 set, vector similarity alone at the same floor found 16/31 expected facts; with the
named-concept bonus, 19/31 (2026-11-08, noted in `search._search_facts`).

**Limits.** The sets are small: one fact or one message moves a rate by 3 to 5 points. Some thresholds
(cross-project recall, the unnamed-concept penalty, the context vote) were tuned on a few hundred
real messages judged blind; those are private conversations and are not in the repository. Each
search is a linear scan (numpy for facts, `vector_distance_cos` with no vector index for
concepts): fine for a personal memory, not sized for a large team graph.

---

## 🛠️ Development

```bash
pip install -e ".[dev]"
python -m pytest tests/ -v        # unit tests (fastembed/mcp/turso mocked — no network)
python -m build                   # wheel + sdist (CI verifies this on every push)
```

**Self-checks** (no install needed):

```bash
python -c "from neuron.embedder import demo; demo()"; echo "OK"   # embedder routing
python scripts/neuron_console.py                                    # graph health snapshot
python scripts/neuron_console.py --watch                           # live monitoring
```

**Environment tuning** (for dev/experiments):

```bash
NS_GRAPHS_DIR=/tmp/neuron-test python -m neuron   # isolated store
NEURON_SLUG=neuron5 python -m neuron               # side-by-side with another install
```

Architecture, the DB layer, per-client config and cloud/bridge internals are documented in
**[docs/DEVELOPER.md](docs/DEVELOPER.md)**; release & CI mechanics in
[docs/RELEASING.md](docs/RELEASING.md). Requires **Python 3.10–3.14**.

---

## 🗺️ Documentation map

| Doc | What's in it |
|---|---|
| **[INSTALL.md](INSTALL.md)** | Every install path (Windows one-click → manual → source) + troubleshooting |
| **[INSTALL-AI.md](INSTALL-AI.md)** | Automated install+register instructions for AI agents |
| **[docs/DEVELOPER.md](docs/DEVELOPER.md)** | Architecture, memory dynamics, DB layer, per-client config |
| **[docs/TEAM.md](docs/TEAM.md)** | Running a shared team brain on Turso Cloud |
| **[docs/BRIDGE.md](docs/BRIDGE.md)** | Exposing Neuron over HTTP for ChatGPT / remote connectors |
| **[CHANGELOG.md](CHANGELOG.md)** | The full v5 "Synapse" story, release by release |

---

## 👤 Author

<div align="center">

**Neuron** is designed and built by **Claudio Costantino**.

<a href="https://www.linkedin.com/in/clacosta1999/"><img alt="LinkedIn" src="https://img.shields.io/badge/LinkedIn-Claudio_Costantino-0A66C2?style=for-the-badge&logo=linkedin&logoColor=white"></a>
<a href="https://github.com/recla93/Neuron"><img alt="GitHub" src="https://img.shields.io/badge/GitHub-recla93/Neuron-181717?style=for-the-badge&logo=github&logoColor=white"></a>

<sub>Found Neuron useful? A ⭐ on the repo genuinely helps.</sub>

</div>

---

## 🧩 Neuron and its modules

Neuron is the memory. Gray Matter is the orchestrator that connects it, and any module added
later, to your clients through a **single** connector, so your client registers once.

| Project | What it does |
|---|---|
| 🧠 **[Neuron](https://github.com/recla93/Neuron)** ← you are here | Semantic memory — facts, concepts, links. It <b>learns</b>. |
| ⚡ **[Gray Matter](https://github.com/recla93/gray-matter)** | The orchestrator and access point, installed with Neuron — hooks, one connector, warm workers, control center. |
| 📚 **[NeuRAG](https://github.com/recla93/neurag)** | Hierarchical knowledge vault — nodes, chunks, triggers. It <b>keeps</b>. Paused for now. |

<sub>Whoever is installed first owns the session handshake: the gateway
when it is present, otherwise the standalone tool — so the model is never
told to call tools that are not there.</sub>

---

## 📜 License

**PolyForm Noncommercial 1.0.0 or PolyForm Internal Use 1.0.0**, at your choice: free for noncommercial use, and for your company's internal business operations. Under Noncommercial you may also share copies and changes, for noncommercial purposes; Internal Use does not allow distribution. Neither license covers commercial products built on it, and neither is an OSI open-source license. See [LICENSE](LICENSE) and [LICENSE-INTERNAL-USE](LICENSE-INTERNAL-USE).

<div align="center"><sub>Built with 🧠 — because your AI shouldn't forget everything the moment you close the tab.</sub></div>
