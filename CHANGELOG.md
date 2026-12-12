# Changelog — Neuron

## Unreleased
- **Atomization, phase 1: kinds `measure`, `limit`, `surprise`** and the fact
  link `comes_from` (src is the newer fact, dst the earlier one it comes from:
  a progress from its idea, a decision from the measure that drove it). A
  `limit` needs `level` (`hard` or `soft`), stored as the concept
  `level:hard` / `level:soft`; without it the fact is dropped with a note.
- **Breaking: an unknown kind and a procedure without `evidence` are dropped
  with a note**, no longer stored as kind `fact`. The legacy `episode`
  argument is unchanged.
- **A `measure` goes outdated like a `progress`**: 3 newer measures sharing a
  concept. Kinds are compared within themselves.
- **The arc**, computed at read time and never stored: a decision or fix whose
  `comes_from` chain reaches an idea, a progress and a measure, surprise or
  limit shows `arc: idea #a, progress #b, measure #c` in recall, and
  `store_turn` notes `arc complete for #id` when a link completes it.
- **Breaking: the default embedding model is Granite R2.**
  `DEFAULT_EMBED_MODEL` is `ibm-granite/granite-embedding-97m-multilingual-r2`
  (384-dim), as the installers already picked on every PC since 2026-12-10.
  A memory built with another model keeps it when its `.env` names it (every
  installer writes it); one that runs without `NS_EMBED_MODEL` and was built
  with mpnet now ignores its stored vectors: set
  `NS_EMBED_MODEL=sentence-transformers/paraphrase-multilingual-mpnet-base-v2`
  or run `scripts/reembed.py`. The message-vector file keeps its name per
  model (`msgvecs_768.f16` for mpnet). Next release: a MAJOR.
- **A tool deprecation policy** (`docs/RELEASING.md`): a tool or an argument
  is announced in a MINOR and removed only in the next MAJOR.
- **Cross links survive a corrupt file.** An unreadable `_cross_links.json`
  is moved to `_cross_links.json.corrupt` with a warning; it used to load
  empty and be overwritten by the next save, which is now atomic.
- **A vector of another width is embedded again**, not truncated: a cosine
  over half a vector meant nothing. The neutral-phrase check skips it too.
- **`pending(project)`, the user's review** (not announced to models): every
  open pending of a context, in the session start's order, then the
  scheduled ones by their day and the external ones, which the start only
  counts. An unknown context is refused. `gray-matter pending` calls it.
- **Removed: `GraphRegistry.reset`**, with no caller since 7.1.0, and blind to
  the fact tables.
- **SELF drafts the episode on a correction.** When a fix supersedes or a
  fact disputes an earlier one, the `[self]` invitation carries a ready
  `self_note` call: the corrected fact as what was expected, the correction as
  what was right. The model keeps it, rewrites it or ignores it. The
  once-a-day mark of each invitation is kept in `self_invited.json` beside the
  graphs: a daemon restart no longer invites twice in a day.
- **SELF's mirror is per model.** With SELF on, each `store_turn` appends the
  ids it saved to `self_facts.jsonl` beside the graphs (a fact records its
  client, not its model); the handoff's mirror counts only that model's
  progress facts, and adds how many pendings its facts closed automatically
  came back. An episode now comes back at similarity 0.45, not 0.55: the
  first two real episodes were missed at 0.547 and 0.531 by the messages they
  are about, unrelated ones scored 0.19-0.27.
- **`bench/self_ab.py`: SELF with and without.** The same model answers each
  task of `self_ab_tasks.json` with the SELF lines the live recall gives and
  without them; a judge call checks the answer against what was right.
- **SELF, phase 1 (off by default): the model's own notes.** With a file
  `self.flag` in the graphs folder (empty = every model, else one model id per
  line), each model version gets a context `self/<model>`: a portrait (at most
  600 chars, a new one replaces the old and keeps it as a version) and episodes
  (situation, what it did, what was right), written with the new `self_note`
  tool, listed only with the flag. The first `pre_turn` of a session shows the
  portrait; any `pre_turn` shows at most one episode close to the topic.
  `store_turn` adds at most one `[self]` invitation, once a day per kind: after
  a handoff (rewrite the portrait, with a minimal mirror: progress facts
  followed within 7 days by a fix on two of their concepts), after a
  correction, after a pending closed. An episode keeps its situation in its
  text, so the `git commit` hook finds it.
  `self/` contexts never enter the contexts line, the inbox, or cross-project
  recall. `self_note(off=true)` switches it off for the session.
- **The README says what the code does.** It listed nine tools removed in
  7.1.0 (`dedup`, `flash`, `reset`, `prune`, `introspect`, `vector_search`,
  `skill`, `auto`, `extract`); it credited fact recall with salience and
  recency ranking, which only concepts have; it said the Noncommercial license
  does not allow redistribution, which it does for noncommercial purposes. A
  new Benchmarks section gives the method, the sets, the stored results and
  their limits. A comment in `search.py` no longer promises a native vector
  index: none is created.
- **Two writers no longer share one temp file.** The recall-warm thread and an
  inline save wrote the same `_recall_vectors.bin.tmp`; each writer now has
  its own, removed when the replace fails; one left by a killed writer goes
  after an hour.
- **Five silent failures now say so**: the active context not restored or not
  persisted, the Turso Cloud contexts not listed by `manage`, an unreadable
  tunnel config, a failed graveyard recall. The other `except: pass` blocks
  (closing, rollback, console setup, migrations) stay quiet on purpose.
- **The pending list is a queue.** The next pending is the oldest ready one,
  not the newest: a pending just stored jumped to the head of the session
  start over the work already in line. Work in progress still comes first.
- **A turn of links alone says so, and a repeat saves nothing.** It now answers
  "links: N saved" instead of "facts: 0 saved — ... Pass facts=", which a model
  read as a failure and resent 42 times; a turn that only repeats stored links
  answers "nothing new" and opens no turn.
- **A turn of links alone is stored.** A `store_turn` with only `links` (no
  facts, no keywords) was refused for "no usable keywords"; the ends of its
  links are now its keywords. An error reply no longer ends with "saved in
  '<context>'": in the memory harness that pair read as success and the model
  retried the same call 35 times.
- **A fact says who saw the result.** The `text` field of `store_turn` now asks
  that a result the model did not see itself say whose it is ("the user
  reports..."). In the memory harness a run the user only claimed was stored
  as "verified live".
- **Reporting the state at session start saves nothing.** The first `pre_turn`
  of a session now ends by saying that the state it shows is already stored,
  and that a turn which only reports it saves nothing. In the memory harness
  (no Stop hook) every "dove eravamo" turn stored a "session resumed" fact
  restating the pendings it had just read.
- **The use bonus is gone.** `NEURON_FACT_USE_BONUS` and the score term for a
  fact's own use rate (ADR-021) are removed: off by default, measured, never
  adopted. A `pre_turn` call that still passes `arm` is ignored.
- **A fact that says a pending is done closes it.** A project fact at granite
  cosine 0.92 to an open pending, whose text has a completion word (fixed,
  done, released, merged...) not negated, deferred or partial, closes it. The
  session starts show `closed automatically` until the next handoff, so a
  wrong one is seen and stored again. On the 26 live pairs above 0.92, it
  closes 16, all rightly; the others stay in progress.
- **A pending you work on is in progress.** A progress, decision or fix
  close to an open pending (cosine 0.90 on granite) puts it `in_progress`: it
  shows first as `[next]`, the reply says `works on pending #id` and how to
  close it, and the handoff reply lists what is still in progress. In
  simulated chats the model finished pendings and never closed them. On 422
  live facts, a hand-judged sample above the threshold was related to its
  pending 23 of 23; a wrong take only reorders, closing stays explicit.
- **The handoff is a form.** `store_turn(handoff="<where the work stands>")`
  stores the handoff and replaces the current one, no id needed. Models never
  passed `supersedes`, so every handoff they wrote was stored as plain progress
  and the chain stood still from 08/12. What is left is not in it: the session
  start lists the live pendings. A free-text fact on the `handoff` concept is
  plain progress unless it passes `supersedes=<the current one>`.
- **Pendings have a state.** A pending passes `waits_on`: `ready` (default),
  `awaiting_input`, `scheduled` with `due` (hidden until that day) or
  `external` (counted, not listed). The session start shows the blockers, then
  `[next]` (the newest ready one), then the rest, `[awaiting input]` last.
  Of the 11 open pendings, 4 waited on the user, 2 on a date and 1 belonged to
  another project, all listed as if ready.
- **The session opens on what happened after the handoff.** Beside the current
  handoff, `last:` now carries every progress or decision newer than it (up to
  5, newest first). From 08/12 no session wrote a new handoff while work went
  on, and a model's handoff without `supersedes` is stored as plain progress:
  the next session opened on 08/12 with one newer step and took closed items
  as open.
- **A new pending is always shown.** Past the cap of 8, the list keeps the plan
  order but always holds the blockers and the 2 newest. Oldest first alone hid
  every new pending: in a simulated chat the next session never saw the one it
  had just finished, so it could not close it (now it closes it).
- **A closed pending says who closed it.** When a project fact closes a pending
  (`supersedes=<pending id>`), the pending graph now keeps a `closes` link from
  that fact, readable with `Graph.closed_by()`. Before, the pending only turned
  `superseded`: 61 closed pendings could not say which fact closed them.
- **A handoff holds the state, not a pointer.** The `store_turn` kind text and
  the playbook say it: a handoff never sends the next session to a file for the
  open items, each one is its own `pending` fact. A handoff that pointed to a
  local list opened a session on items already closed.
- **A long reply is read at its head and its tail.** `confirm` embedded the
  first 40 lines of the reply; it now embeds the first 40 and the last 40, where
  the answer to the user is (~1.1 s with granite, within the hook's 4 s).
- **`uv sync` works on this repo.** The `gui` extra named `gray-matter`, which
  is not on PyPI; uv resolves every extra, so the whole sync failed (Glama's
  build of this repo stopped there). The extra is gone: `neuron gui` installs
  Gray Matter itself when it is missing.
- **Every tool says what it does to the memory.** MCP annotations (title,
  read-only, destructive, idempotent, local) on all 17 tools, and fuller
  descriptions for `export`, `list_contexts`, `summary` and `find_candidates`.
  Annotations are metadata: no prompt tokens. A `glama.json` names the
  maintainer for the Glama registry.
- **Neuron leads, Gray Matter orchestrates.** The README presents Neuron as the
  memory for anyone who works with AI, with Gray Matter installed by default as
  the orchestrator and access point (hooks, one connector, control center), and the quickstart clones
  this repo. The installer's first choice reads "Neuron + Gray Matter".
- **A project session is not asked to move for a word it shares.** The ctx
  check's vote for another project now counts only when that project's closest
  fact beats the session's own. Two graymatter messages naming Gray Matter
  voted `qwen` (0.861) on its one fact about Gray Matter, while graymatter's
  own scored 0.871: the session was asked a needless question.
- **Thresholds follow the embedder.** Every similarity threshold was tuned on
  mpnet's cosine scale. `models.sim()` carries one to the active model's scale
  (quantile matching, `scripts/calibrate_embed.py`), `gap()` carries margins
  and bonuses by the scale's slope, `tuned()` takes a value measured on the
  bench. The installers default to MiniLM-L12 below 12 GB of RAM.
- **Granite R2, the balanced embedder.** `ibm-granite/granite-embedding-97m-
  multilingual-r2` (Apache 2.0) loads from its own ONNX. On the recall bench it
  finds mpnet's useful facts (91 vs 91) showing 312 instead of 348, at MiniLM's
  memory; "already seen" fires a little less (22 vs 31 of 189 messages, precision
  0.68 vs 0.63). A third choice in the installers' embedder menu.
- **"Already seen".** A fact can carry a `situation`: the user's question or
  problem it answers, as they would raise it again. `pre_turn` matches the
  message against the situations alone and shows at most one fact the recall
  missed, as `already seen: "<situation>" -> <fact>`. A generic situation, one
  near many past messages, must be closer to fire: the user's messages are kept
  as vectors only, locally. On 44 judged picks from held-out turns, 24 useful of
  35 against 15 of 22 for a plain threshold. `scripts/backfill_situation.py`
  fills existing facts. See `NEURON_DEJAVU_*` in docs/CONFIGURATION.md.
- **Use seen in the reply.** Gray Matter's Stop hook sends the reply; a shown
  fact the reply says again, by words or by meaning, counts in a new column,
  `used_reply`, apart from `confirmed`. On 120 judged turns the word match
  alone caught 0.11 of real uses, with meaning 0.33 at 0.73 precision.
- **Fewer off-topic facts in the recall.** `pre_turn` now takes 0.10 off a
  fact when neither the message nor the new `around` argument (the previous
  exchange, sent by Gray Matter's hook) names all the words of one of its
  concepts. `around` only counts for that check: the embedding still sees the
  message alone. On 200 real messages, judged blind, useful/useless facts
  went from 75/377 to 78/270. `NEURON_FACT_UNNAMED_PENALTY=0` turns it off.
- **Concepts in the user's words too.** `store_turn` asks for the user's own
  word for the subject beside the English concepts (`logo` beside `brand`):
  a message names a concept only in the words it uses, and Italian messages
  missed English concepts. Learning such aliases from co-occurrence was
  measured first and was noise.

## 7.1.0 (2026-12-03)
- **A daily update notice** in the session-start hook (shipped by Neuron, the
  same file in every client): once a day the first session names the
  installed tools that have a newer release, with the release page. One
  anonymous GET, silent offline, never downloads or installs;
  `GM_NO_UPDATE_CHECK=1` turns it off.
- **A paused NeuRAG is not announced** by the session-start hook or the
  OpenCode handshake: `knowledge_query` is offered only with
  `GM_WITH_NEURAG=1`, the gateway's own rule.
- **A stale `build/` no longer ships deleted modules.** After the removals
  below a local install still put `engine.py` and `modes.py` back into the
  venv, from setuptools' old `build/lib`. The installers remove it first,
  and set `PYTHONSAFEPATH=1` so no Python they start imports from the folder
  they were launched in.
- **A link to no node goes at load.** A copy of nodes between contexts
  (26/11) carried 38 links whose ends never arrived (graymatter 34, default
  3, studio/bash 1). Loading a graph now drops a link with an end that is no
  node, and saves; drift links keep their far end in another context and
  stay.
- **`store_turn`'s answer no longer reports pruned links.** The model has
  no use for "pruned: N", re-read on every later step of the turn.
- **Seven hidden tools are gone: `dedup`, `flash`, `reset`, `prune`,
  `introspect`, `vector_search`, `skill`.** None is called by Gray Matter,
  the GUI, the CLI or a hook; they were reachable only by hand. `reset`
  wiped a graph. The settings they toggled keep their defaults (dedup and
  flash on), the link prune still runs on every turn, and the skill texts
  stay available as `neuron://skill/...` resources.
- **No MMR re-ranking in `get_context`.** It ran only at depth 2 or more;
  `pre_turn` always asks depth 1, so the loop never used it. The node
  ranking weights stay: they order every `pre_turn`.
- **The `auto` and `extract` tools are gone.** A zero-token fallback that
  guessed a turn's keywords and domain from raw text, from before facts.
  Hidden since 13/09 and called by nothing; with them go `_auto_link`,
  `_refine_domain`, the topic-shift check and `NEURON_TOPIC_SHIFT_THRESHOLD`.
- **`engine.py` and `scripts/run_interactive.py` are gone.** A standalone
  chat engine with its own graph and six LLM clients (1362 lines) that
  nothing else imported: the MCP server never used it.
- **An unknown fact kind no longer loses the call.** The schema listed the
  kinds as an enum, and clients check it before Neuron sees the call: one
  `detail`, or a `pending` against a cached older schema, lost every fact
  of the call (6 times). The kinds stay in the description; an unknown one
  is stored as `fact` with a note, as it already was.
- **`store_turn` announces fewer fields.** `keywords`, `domain` and
  `references` are no longer declared (8, 0 and 0 of 545 calls since 21/11
  passed them). They are still accepted.
- **Outdated progress takes only the places left free.** A progress fact
  three newer ones on its concepts have overtaken already went after the
  current facts; it still took a place, and 53 of the 78 progress facts
  older than a week had been shown. Now it fills only the places the current
  facts leave; it is never removed, and comes back when it is all that
  answers, or by its `#id`.
- **`switch_context` creates a context only when asked.** It was the one way
  a model still made a context out of nothing ('ai', a sentence with a
  colon). It now takes `store_turn`'s gate: an existing context, or
  `new_context=true`; otherwise "not switched" with the names that look alike.
- **Every `store_turn` says where its facts went, and why.** One JSON line in
  `<graphs>/placements.jsonl`: the context, `via` (the model's `context=`,
  the session's context, or the shared pointer) and the fact ids. Until now
  nothing recorded it, so the rate of facts in the wrong context could not be
  measured.
- **Offline scripts refuse to write while the graphs are open elsewhere.**
  `move_facts`, `rename_context` and `reembed` check for another process
  holding a graph file (Windows) before writing: a running daemon would
  write the moved rows back, and its lock stopped a script only halfway.
- **A gist cut at its limit ends at a whole word.** 23 live gists sat at 120
  characters, cut mid-word ('release runs s +').
- **No plain sqlite3 writer on the live graph.** The auto-switch counter was
  loaded at every worker start, and saved by `auto` on every call, through a
  plain writable `sqlite3` connection to the live graph: its close
  checkpoints and deletes the WAL, after which the engine's `-tshm`
  describes frames that are gone (likely the 02/12 "set aside as .stale" at
  a worker start). It now loads read-only and saves through the store's own
  connection, and only when it changes.
- **A failed save applies nothing and loses nothing.** On the local tier the
  engine's connection is cached and its `close()` does nothing, but the
  rollback after a failed save ran only on the remote tier: the open
  transaction was committed by the next save. And the graveyard buffer was
  emptied before the commit, so archived nodes were lost when the save
  failed after it. Both are now done after the commit / on every tier.
- **A context name must be a file name.** A model passed a sentence with a
  colon as a context; on NTFS the colon opened an alternate data stream, so
  that graph (57 facts, 22-23/11) lived inside a 0-byte file, out of reach of
  backups, `list_contexts` and the recall. A new context with `<>:"\|?*` or
  over 40 characters is refused with the reason; existing files still load.
  Backups of such a file get a plain name, and `move_facts` keeps a moved
  fact's date (stamped today, an old progress opened the target's sessions).
- **Two recall extras nobody used are gone.** The "other contexts:" line was
  shown 195 times in the Claude Code transcripts and followed by a switch 0
  times, mostly on one generic word ('ollama' 31, 'merge' 12); the match
  still feeds the "topic far from" warning (119 shown, 9 switches). The
  store-time note "#new is similar to #old" (`NEURON_FACT_SIMILAR`) was shown
  54 times and followed by a `supersedes` 0 times, and its cosine cannot tell
  a restatement from the next step of one story.
- **Concepts merge only when they are the same concept.** Measured on the
  live graph (1216 concepts, every pair at cosine >= 0.90 read by hand), a
  merge was right 21/25 at >= 0.95, 24/48 at 0.90-0.95 and 2/12 sampled at
  0.85-0.90: `consolidate`'s 0.85 merged about five wrong pairs per right
  one. Its default is now 0.95, and both it and the write-time semantic
  dedup (0.90 kept: it would lose 'test isolation' -> 'isolated test')
  skip the three wrong patterns found: a name under 5 letters (java ~ jev),
  different numbers (adr-012 ~ adr-023; 'neuron 7.1' -> 'neuron 7', one of
  the 4 real merges in the transcripts), a narrower name (memoria ~
  memoria-a-fatti). Above 0.95: 18 right of 19. Auto-consolidation stays
  off by default (`NS_CONSOLIDATE_AUTO`).
- **A concept named in most messages weighs less (`NEURON_NAMED_IDF=1.5`, on
  by default).** The named-concept bonus is scaled by the concept's rarity, so
  'neuron', named almost everywhere, no longer pulls its facts into every
  recall. Bench (28/11): recall 64 -> 67%, noise 0.73 -> 0.64; English 61 ->
  67%, noise 0.82 -> 0.59; procedures noise 0.43 -> 0.36. Blind judgment on 30
  of the 112 real recalls it changes (of 300): better 9, worse 3, the same 18.
  `NEURON_NAMED_IDF=0` gives the flat bonus back.
- **Recall is 5x faster, with the same answers.** A profile of `pre_turn` on
  the live graph (1,211 nodes) found the time in pure-Python dot products
  (27M multiplications per 5 calls) and in folding the accents of every fact
  on every call. The vector scores are now one numpy matrix product (float64,
  like the sum it replaces), each text's vector is converted once, and a
  fact's lexical keys are cached. Live, from the daemon: `pre_turn` 620 ->
  136 ms, the flash lookup 393 -> 84 ms, the hook's recall 639 -> 126 ms;
  the replay on 300 real messages changed 0 recalls.
- **A decision newer than every progress opens the session.** "Teaser
  dropped, next APRM" was a decision, and the session opener showed only
  progress facts, so it started from an older state.
- **A handoff retires the current one only when it names it.** The `handoff`
  concept alone was a free label: a progress fact that merely talked about
  the handoff retired the real one, twice. A new handoff now passes
  `supersedes=<the current handoff's id>` (compare-and-set); without it the
  concept is dropped, the fact is stored as plain progress, and the store
  result says so. The first handoff needs no id.
- **The OpenCode plugin tells the memory hook the session's folder.** It ran
  the memhook with no `cwd`, so under OpenCode's background service (whose
  own folder is often `System32`) every recall, failure lookup and save check
  landed in the inbox, whatever project the session worked in. The folder now
  comes from `session.get({sessionID}).location.directory` (OpenCode 2.3.2),
  else the plugin instance's location. Measured on a real service-mode turn
  from a project folder: recall context `inbox` -> the project's. It also
  remembers a session's `switch_context` and passes it on, so the hook follows
  the user's choice (see Gray Matter's changelog, ctx check).
- **The OpenCode plugin sees the tools' names again.** OpenCode 2.x names a
  tool in `session.tool.input.started`; its `session.tool.called` carries only
  the id and the input, so the name was empty (seen live with a debug log) and
  the plugin missed `switch_context`, the failed tool's name for the failure
  recall and every written file. It now keeps the name by call id. It also
  collects the files the turn writes (`write`/`edit`, `path` in V2,
  `filePath` in V1 parts) for Gray Matter's path vote, and still sends them
  after a short ack ("si', parti"), the turn that often writes.
- **`pre_turn` votes for a project when asked (`ctx_vote`)**: the project of the
  message's closest fact, cosine >= 0.55 (`NEURON_CTX_VOTE_SIM`), messages of 3
  words or more, as a `ctx-vote:` line Gray Matter counts and strips. Works
  from the inbox too; never names the inbox, user or pending graphs.
- **`move_facts(facts, source, target)`** (not announced to models: Gray
  Matter's ctx check calls it): a session moved out of the inbox takes its
  facts along. Each is stored again in the project with its kind, text,
  concepts and gist, and the inbox copy is superseded by it.

## 7.0.0 (2026-11-27)
- **Another project's concept is offered when the message names it, or is
  closer to it than an acknowledgement.** Short concept names attract any
  short text: `ollama` came back as an "other contexts" hint on "va bene,
  procedi pure" (0.70). Now it needs the message to name it, or to beat four
  neutral phrases by 0.15 (`NEURON_CROSS_NEUTRAL_MARGIN`). Measured: acks with
  a hint 17 -> 6 of 20, real turns 81 -> 80 of 340; "come configuro ollama"
  keeps its hint.
- **`NEURON_NAMED_IDF`, an experiment, off by default.** It scales the named
  bonus by the concept's rarity: better on every bench set, but it moved half
  of the real recalls in the replay; a blind judgment decides.
- **No far-topic warning on a message of two words.** Its vector is one
  word's, and a lone word matches at random: "Si, ritirali" matched mocoder's
  `ollama` at 0.81 and the session was told to move. Below 3 words (topic
  and the caller's keywords together) the topic is not known, and the
  warning stays silent.
- **`store_turn` asks for the session's project.** The schema of `context`
  says to pass the `ctx=` of the latest recall header: one gateway can serve
  several sessions.
- **A fact keeps its own concepts in a turn of several facts.** A turn keeps
  at most 8 keywords; the concepts of the last facts fell past that cap,
  found no keyword, and the fact was indexed under the whole turn's keywords,
  which are the other facts' concepts. Live, the fifth pending of a batch got
  `blocker` and showed as a blocker. A concept past the cap now stays on its
  fact; a fact whose concepts curation refused keeps its own words.
- **`retire`: a fact leaves the memory with no replacement.** The only way
  out was `store_turn` with `supersedes`, which needs a new fact in its place:
  for junk or a test residue, a tombstone that was noise itself. `retire`
  moves the status of the given facts to `retired`, in whatever context they
  live, and `restore` brings them back; the row is never deleted. An admin
  tool, not announced to the model (retiring takes memory away):
  `gray-matter gm-neuron retire '{"facts": ["#id"]}'`. `concepts` retires
  nodes with no active fact: to the graveyard, links dropped (`recall`
  brings one back); a node that still holds facts is refused.
- **An old state is labelled outdated.** A `progress` fact is a snapshot; on
  the live probes an old one led 2 questions of 9 ("GTX 1080", a release of
  the night before) and a model takes the first fact as true. Once 3 newer
  progress facts share one of its concepts it shows as
  `[progress · outdated]` and goes after the current facts, never removed
  (`NEURON_OUTDATED_AFTER`, 0 = off). Computed at read time: no migration.
  Other kinds never age so: a fix or a decision holds until disputed.
- **A project's recall brings one fact of another project when it is very
  close.** It used to name only a concept there ("other contexts: [arbor]
  risk"). Now the single closest fact of any other project joins the list
  (every own fact stays) at the place of its score, labelled with its
  project (`(arbor: risk)`); last, the hook's trim cut it on the very message
  where it was the best fact. It comes when its cosine
  alone (no bonus) is at least 0.60 (`NEURON_CROSS_FACT_SIM`, 0 = off).
  Measured on 282 real messages against every other project's facts, judged
  blind: at 0.60, 19 of 21 useful (0.55: 29/39), on 7% of the messages; the
  replay of 1274 recalls changed 13, none lost a fact. Restricted to `fix` and
  `procedure` facts it fired on 1 message: what helps across projects is
  mostly ideas and decisions. Never in the flash, never in the inbox (which
  reads every graph already); `confirm` saves the graph it touched.
- **Pendings: what is left to do, shown first at every session start.** A fact
  of kind `pending` goes to one `pending` graph with its project as a concept;
  the session start of that project shows the open ones before the profile and
  "where we stopped" (the inbox shows every project's), in the order they were
  stored, a `blocker` concept first, `stale Nd` past 7 days and `+N more
  pending` past 8. A fact of the project closes one with `supersedes=<its id>`:
  the fact stays in the project's graph, the pending retires. Measured on real
  session openers, same context with and without the block: open items named
  in the reply 2.3 -> 9.0 of 11, none already done stated as open either way.
- **A version number names the same context**: `qwen3` -> `qwen`, `llm2` -> `llm`
  in the name check of `store_turn(context=...)`.
- **A scoped session's turn is saved in its own graph.** `registry.save()` with
  no context saved the shared pointer's graph, so a session working in another
  project (or the inbox) kept its facts in memory only, lost on the next
  restart; one fact was lost that way on 2026-11-27.
- **The procedure bonus is 0.25** (with mpnet: same 14/20 procedures found,
  unexpected facts 0.57 -> 0.43 per message); the named-concept bonus stays
  0.20. New bench baselines `N7-mpnet-K3-*`: recall.json 21/33, procedures 14/20.
- **The default embedding model is the multilingual mpnet, with 3 facts per
  recall.** On the bench `recall.json` 0.545 -> 0.636 and the procedures 0.60 ->
  0.70 with no expected fact lost; blind on 30 real messages 12 better, 5 worse.
  MiniLM-L12 stays the light second choice. The dimension follows the model
  (768 / 384), so `NS_EMBED_DIM` is only needed for another one; an install keeps
  the model its memory was built with (`config.saved_embed_model`).
- **The session start carries every habit and six facts about the user.** With
  13 habits and 36 user facts, 1000 characters held 9 habits and no user fact,
  and the rule left out was "every proposal states gain, loss, worth it". All
  habits now, then the user facts that proved useful, those with a gist, the
  newest (`NEURON_PROFILE_USER_FACTS`, 6; the cap is 2400 characters).
- **The session start lists the contexts** with their facts, so a fact that
  belongs to another project or topic goes there with `context=`.
- **A session of no project works in the `inbox`.** It writes there, never in a
  project's graph, and reads every graph, each fact labelled with its graph
  (`mocoder: release`). With the automatic switch off, these sessions (83% of
  the OpenCode history) wrote in whatever context was active.
- **`store_turn(context=...)` checks the name.** An existing context: saved
  there. An unknown one: saved in the inbox, with the existing names that
  spell the same subject (`springboot`, `Spring Boot`, `java/spring` ->
  `spring`, by words, so `reboot` is not `%boot%`) as a question;
  `new_context=true` creates it. The answer says where the facts went.
- **`scripts/triage_inbox.py` proposes a home for each inbox fact**, the graph
  whose facts it resembles most when it leads by a margin, and prints the
  `move_facts.py` commands; it moves nothing.
- **Habits and facts about the user live in one `user` graph, read from every
  context.** They lived in whatever context was active, so a session in another
  project lost the user's rules. The profile, the fact recall, `#id` lookups and
  `confirm` read the `user` graph next to the active one; `store_turn` writes
  `user` and `habit` facts there (`NEURON_USER_CONTEXT` renames it). The profile
  is ordered by date, not turn: each graph counts its own turns.
- **The recall cache keeps every graph in use.** It was pruned to the last
  graph's texts, and its file rewritten with them: with the project's graph and
  the user graph read on every message, the project's vectors were evicted and
  re-embedded in the background while its facts were skipped. The cache and
  `_recall_vectors.bin` now keep the texts of every graph the process uses.
  Merging the user's facts no longer drops the newer version of a fact shown
  beside its old one, and a word's rarity is counted over both graphs' facts.
  Measured on 600 real messages before and after the reorganisation of the
  contexts: facts from another project 4-5% -> 0, empty recalls 67 -> 45,
  facts per message 2.4 either way.
- **A call can carry its session's context (`_scope`).** Gray Matter passes the
  context of the session's project with each call; for that call it is the
  active one, and a `switch_context` inside it moves that session only. The
  shared `_active_context.txt` is left to sessions without a project: on
  2026-11-26 one session switched it and another session's facts went to the
  wrong graph.
- **No more automatic context switch.** The domain guessed per message moved
  the context after two turns, with one counter shared by every session: it
  made `backend` hold a whole project and `llm` another, and inside a project
  session it would have saved the second turn's facts in the domain's graph.
  Off by default, never inside a scoped call; `NEURON_AUTO_SWITCH=1` brings it
  back. In a project session the "topic far from this context" note says where
  there is more instead of offering a switch.
- **`store_turn` says where a fact goes.** Habits and facts about the user go to
  the user graph by themselves; knowledge true in any project goes to its topic
  with `context=<topic>`.
- **`scripts/move_facts.py` and `scripts/rename_context.py`.** Move facts
  between graphs with their concepts and links (their legacy `episodes` rows
  too, or a load turns them back into facts in the source), copy the concept
  nodes of moved facts (`--nodes`, `--retire` to graveyard the ones the source
  no longer uses), and rename a context with its rows, file and pointers. Dry
  run by default, a snapshot before writing; run them with the daemon stopped.
- **A function word no longer names a concept.** One word of a concept was
  enough for the recall bonus, so `del` named `hover-prima-del-clic` and a
  microphone fact came back on unrelated questions. Function words and common
  verbs are ignored; `_ignored_words.txt` in the graphs folder adds your own,
  one per line.
- **The `merge` tool moves the facts too.** It rewired links only: the facts of
  the absorbed concept stayed indexed under a deleted name, and its topic, tags
  and file references were lost; a node merged with itself was deleted. The tool
  and `consolidate` now share one merge, which keeps all of them, and the
  absorbed concept goes to the graveyard. A canonical that does not exist yet
  makes it a rename.
- **A concept with no link gets one from its facts.** After each `store_turn`,
  a concept with no link is linked to the concept it shares the most active
  facts with: on the live graph 345 isolated concepts became 148, the rest
  having no fact with another concept. The nearest vector was measured and
  rejected (`sed -> java` at cos 0.90).
- **Eviction at the cap takes the least connected concept.** At equal salience
  (half the graph sits at 0) it took the oldest, linked or not; now the order
  is salience, then no active fact, then fewest links, then age.
- **A concept's last link never expires.** Same-turn links are tangential and
  expired after 5 idle turns: on the live graph 344 of 1000 concepts had no
  link at all, out of the graph walk. An expired link now goes only while both
  its ends keep another one (drift links aside).
- **The `max_nodes` help text no longer promises an archive.** A concept
  evicted at the cap is deleted with its links (its facts stay); the
  graveyard only keeps keyword and salience.
- **"Full suite" in the mode selector is GM + Neuron** (see Gray Matter's
  changelog): NeuRAG is an add-on, `GM_WITH_NEURAG=1` adds it.
- **On Windows the suite lives in `%USERPROFILE%\GrayMatterEnvironment`**
  (option A, see Gray Matter's changelog): `config.default_suite()`, the session
  hook's copies and `install.ps1`; an existing suite under `%LOCALAPPDATA%` is
  kept. Tests now run with every user folder pointed at a temporary one.
- **The bench counts procedures shown where none is needed.** A set may carry
  `quiet`: real messages that need no procedure; `run.py` reports how many
  procedures they get. On the blind set of 2026-11-23 (141 real messages,
  labelled by a separate model): 71% of the expected procedures found on the
  bench memory; on a copy of the real memory, once the gate, commit and
  recall-measure procedures were stored there too, 6 of 10 found and 10 of 132
  quiet messages get one (ADR-022).
- **`INSTALL-AI.md` makes an AI agent ask first**: Neuron + GM or Neuron
  alone, and the embedding model, then the matching non-interactive command.
  Inside the umbrella repo it sends the agent to Gray Matter's, which covers
  the whole suite.
- **`install.ps1` no longer dies under an AI agent.** Its prompts ran
  `Read-Host` whenever the session was interactive, which an agent's
  `-NonInteractive` PowerShell is: the prompt threw and ended the install.
  Same fix as Gray Matter's installer (`Test-CanPrompt`, `Read-Answer`).
- **The OpenCode plugin recalls on a failed tool.** On `session.tool.failed` it
  runs Gray Matter's `memhook failure` with the tool, its input and the error,
  and adds what comes back to the next model call of the same turn, once (see
  Gray Matter's changelog, P3.11).
- **Concepts named in the same turn are no longer tied for good.** Their link
  is born tangential: it expires after a few turns in which neither concept is
  used, and becomes medium only when the pair comes back together. They were
  2131 of 2233 links, mostly never repeated, and Neuron rendered them inside
  the recall budget that the hook then dropped: a replay of 1359 real messages
  without them lost no fact and gained 13, shown in full. The three recall
  benches keep every number, with 4-6% fewer characters. The 1464
  never-repeated links of the live memory were removed once, through Neuron's
  own save path with the daemon stopped.
- **A handoff opens the next session.** A `progress` fact on the concept
  `handoff` (written at the end of a block of work, playbook rule) retires the
  previous active handoffs, so one is current, and takes the first slot of
  `last:`. In a real OpenCode session the two newest progress facts had been
  the day's last small steps, one already stale, and the model answered "where
  were we?" from a two-day-old plan; with the handoff it quoted it and answered
  with the current state (unpushed commits, what is not ready, what is next).
  It still checked the repo with ~9 tool calls: the line steers, it does not
  replace a model's own verification.
- **Session start says where the work stopped** (Fable's need 2): the first
  recall of a session carries a `last:` segment, the 2 newest active `progress`
  facts (of the newest 12; those on a concept the message names first), each
  with its day, once, outside the context budget, not repeated among the
  facts. On the 6 real session openers, each replayed on its day's memory: the
  state on 4 of 4 state questions ("where were we with Neuron?", "check the
  state"), 0 of 4 with the recall alone; ~2 unneeded lines (~250 chars, once a
  session) on the 2 other openers. ADR-020 D1 had been dropped on bench noise:
  the bench held no real openers.
- **Typed links between facts** (`fact_links`, append-only like
  `fact_concepts`): `store_turn` takes `link: {type, to}` per fact, with
  `disputes` (it corrects that fact), `solves` and `failed_for` (a solution
  that worked / did not, for a procedure). A link to an unknown id is refused
  with a note; the fact is kept. Recall shows a correction beside the fact it
  corrects, and lists a procedure's solutions under it: worked first, untried
  (kind `idea`) next, failed last and marked, each with its id; a linked fact
  is not shown a second time on its own. A citation of `#id` in a text is now
  only a mention: on 186 real messages the "notes" it produced (24 recalls,
  mostly progress logs citing an id) are gone. Of the live citations one was a
  real correction, migrated as a `disputes` link.
- **A procedure is always shown in full**, never as its gist, and a correction
  shows what it says, not only its id. Seven failure scenarios, two fresh Haiku
  runs each: the right next action 9/14 with the old rendering, 14/14 with the
  new one (a gist written on one error code made the model retry the failing
  tool; a bare `↳#id` made it follow the corrected fact).
- `store_turn` notes a procedure that does not open with its general
  condition ("When <symptom>: <steps>. If <what you see>: ...").
- **A fact kind `procedure`** (ADR-022, Neuron 7): the steps of a task, in
  order. Recalled by task, never in the session-start profile. `store_turn`
  takes it only with `evidence`, the outcome that proved it (a passed gate or
  smoke, a user correction, a commit); without it the fact is stored as `fact`
  with a note. The evidence is kept at the end of the text ("Proven by: ...").
- **A procedure gains in recall when the message names one of its concepts
  whole** (`NEURON_FACT_PROC_BONUS`, 0.20; every word of the concept, so
  "test" does not name `test suite`). Task bench `bench/recall_proc.json`:
  9/20 -> 12/20 expected found, noise 1.0 -> 0.5 per message, off-topic 0; the
  three recall sets unchanged. On 209 real messages over a copy of the real
  memory, judged blind: 5 better, 1 worse.
- The bench stops when a set fact is stored under another kind than the set's.
- **The session-start profile puts the rules first**: `habit` facts, then
  `user` facts, newest first in each. Newest first alone kept the oldest rules
  out of every session.
- **Restating a fact word for word with a gist fills a missing gist in place**
  (same id, same place in the profile). With gists on all 22 live profile
  facts, 9 fit in the 1000-character profile instead of 6, all six rules
  among them. The profile grows from 846 to 999 characters (about 40 tokens);
  the average recall shrinks slightly (976 -> 962 characters per message),
  since those facts now show their gist there too.
- **A recalled fact written two or more days ago shows its day** after its id
  (`#91f04dfe (14/11)`; `(14/11/2026)` from another year, also over a
  day the text gives without its year), unless what is shown already opens with a date
  (`NEURON_FACT_DATE_DAYS`, 2; not in the profile: rules do not age). Four
  real state changes in neutral wording, both orders, one fresh Haiku per
  case: with the day 8/8 right, without it 5/8, and 1/4 when the newer fact
  came first. On 209 real messages 81 of 348 recalled facts get a day, inside
  the same budget.
- A turn that only restates stored facts (to fill their gists) creates no
  same-turn links: 16 restatements had tied 81 unrelated concepts together.

## 6.12.0 (2026-11-16)
With Gray Matter 1.10.0 and NeuRAG 1.9.1.
- **Recall shows at most 2 facts instead of 3** (`NEURON_FACT_RECALL_K`). On the
  bench (set v2 and both English sets, both read modes) it finds the same facts
  and shows 1 to 3 fewer wrong ones; in the hook read mode precision goes from
  50% to 53% (v2) and from 47% to 52% (English).
- **Recall also weighs the wording shared with the message**
  (`NEURON_FACT_LEX_BONUS`, 0.15). The vector misses the fact a message only
  quotes: "serve un install.ps1 -Force" left the fact about `install.ps1 -Force`
  sixth. Each message word found in a fact weighs as much as it is rare among
  the active facts. On the three bench sets, with K=2: no expected fact lost, 2
  more found on the English sets (17 → 19 of 33), unexpected facts per message
  from 0.73 to 0.59 (v2) and from 0.73-0.77 to 0.64 (English). It does not reach
  the far facts: of the 15 missed on v2, 7 rank past tenth, and most are state
  questions that want the latest `progress`.
- **Notes on facts.** A fact that cites another's `#id` is a note on it: a
  comment or a dispute that does not replace it. Recall shows it next to the
  fact it is about (`#id ↳#id`), about 6 tokens. No new column and no new
  parameter: the citation is the link.
- **Every fact records who wrote it.** `source` holds the client
  (`claude-code`, `opencode`, …) instead of `model`, which was the same for 300
  facts out of 319. Gray Matter passes it (`by`); standalone, Neuron reads it
  from its own handshake.
- **Writing about the same concept no longer counts as using a fact.** Of the 81
  confirmed live facts, 50 had only that: topic overlap. A fact is used when a
  later fact cites its `#id` or replaces it, or when Gray Matter's Stop hook
  reports that the reply reused it.
- **Each fact counts its showings** (`shown`, beside `confirmed`): together they
  are the fact's own use rate. Measured on 321 real showings: a fact used in
  another session is used again 30% of the time, one never used 11%, while its
  similarity to the message predicts nothing (AUC 0.50). Nothing ranks on it
  yet. `confirm` takes `shown=[ids]`; a new version carries its predecessor's.
- **An experiment switch for the use rate, off by default**
  (`NEURON_FACT_USE_BONUS`, 0). A fact's own use rate can add to its score,
  only for the half of the sessions Gray Matter marks (`pre_turn` `arm`), so
  the ledger can compare the two halves on real use. It never lowers a fact:
  unused is not useless. Leave it at 0 until facts have weeks of counts.
- **The bench measures the recall's doubt**: per message, the top fact's score,
  its lead on the second and the rank of the missed facts. It predicts the
  misses (AUC 0.68-0.83) but as a filter it does worse than K=2: a measure only,
  for now.

## 6.11.0 (2026-11-15)
- **Il richiamo porta l'ultima parola su un argomento.** Un fatto aggiornato
  senza `supersedes` somigliava alla domanda più del suo aggiornamento (0,91
  contro 0,53, che restava fuori). Ora il fatto più recente sullo stesso
  concetto entra davanti ai più vecchi; i fatti già visti nella sessione
  escono prima del taglio ai primi 3.
- **Gist e inglese come lingua pivot.** Ogni fatto può avere una riga breve in
  inglese (`gist`, colonna con migrazione) che il richiamo mostra al posto del
  testo; `pre_turn(topic="#id")` dà il testo intero. I fatti si scrivono in
  inglese qualunque sia la lingua della chat: un controllo morbido salva
  comunque e aggiunge una nota. −64% di token per fatto.
- **Quattro tool annunciati**: `pre_turn`, `store_turn`, `switch_context`,
  `knowledge_query`. Schemi da 11,6k a 5,65k caratteri (−51%); gli altri
  restano chiamabili per nome (`NEURON_TOOLS=all` li annuncia).
- **Tolti** (con il perché e la condizione per tornare in
  `work/design/PARCHEGGIO.md`): lo stimolo 🧠 (uso 21%, il più basso), la
  modalità focus, il tool `around`, il log `turns.jsonl` e la riga
  "useful? confirm". `store_turn` non restituisce più lo stimolo.
- **Il grafo si ripara da un `-tshm` vecchio.** Un `-tshm` che descrive frame
  che il WAL vuoto non ha viene messo da parte come `.stale` e il grafo si
  riapre su Turso, invece di scrivere per giorni sul ripiego sqlite3. Si sposta
  solo se nessun processo lo tiene aperto, e solo su Windows.
- **Hook**: il testo di inizio sessione non chiede `pre_turn` dove l'hook
  inietta già il richiamo (7-12 richiami doppi per sessione), e il promemoria
  di salvataggio esclude ciò che git e i file del progetto registrano già.
  Plugin OpenCode 2.x caricato davvero (cartella con `index.mjs`) e robusto al
  ricaricamento; `Stop` su Kimi Code, hook nativi su Codex.

## 6.10.1 (2026-11-10)
- **Il plugin di OpenCode legge il registro giusto.** `neuron-handshake.mjs`
  cercava i tool installati nel layout piatto di prima, non in `registry/`:
  vedeva sempre zero tool e l'handshake non partiva mai in OpenCode. Ora legge
  `registry/` (poi il piatto) in `GM_HOME`, in `~/GrayMatterEnvironment` e nella
  base per-OS.
- **Neuron e l'hook di inizio sessione trovano la suite dalla venv** in cui sono
  installati (`<suite>/graymatter/.venv`), come Gray Matter 1.8.1.
- **Kimi Code fra i client** (`~/.kimi-code/mcp.json`).

## 6.10.0 (2026-11-09)
- **Dal gateway un fatto incompleto non fa più rifiutare tutta la chiamata.**
  La libreria MCP valida lo schema prima del codice di Neuron: con `kind` e
  `concepts` obbligatori, un fatto senza concetti rifiutava anche i fatti
  buoni della stessa chiamata. Ora è obbligatorio solo `text`; il tipo manca →
  `fact`, i concetti mancano → quelli del turno.
- **Le desinenze italiane nominano il concetto.** «possiamo committare?» non
  arrivava al concetto `commit` (il controllo accettava 3 lettere oltre la
  radice). Ora una radice di 5+ lettere accetta qualunque desinenza, una più
  corta fino a 4.
- **La nota su un fatto scartato viene prima.** Si mostrano 3 note di curation:
  sul grafo vero quelle sulle keyword la spingevano fuori.
- **Il richiamo è pronto prima a freddo (ADR-016, fase 4).** Con la cache dei
  vettori vuota il primo richiamo con dei fatti arrivava 44 s dopo l'avvio del
  daemon, ora 16 s. I fatti si calcolano prima dei testi dei nodi, a blocchi da
  16, e sono usabili mentre il resto finisce; `store_turn` calcola subito il
  vettore dei fatti nuovi; al massimo 8 testi in linea invece di 64 (un testo
  costa ~120 ms su una CPU da portatile: 64 bloccavano il richiamo ~8 s).
- **`forgotten(facts=true)`: il flash è un fatto (ADR-016, fase 1).** Un fatto
  dormiente (idea, decisione, fix, o un fatto migrato) vicino al topic sopra
  `NEURON_FLASH_MIN_SCORE` (0,40), che il richiamo non mostra già, e
  **collegato**: condivide un concetto con un fatto richiamato, o il messaggio
  ne nomina uno. Senza il legame, sul grafo vero un fatto del progetto che non
  c'entrava (0,49) batteva quello pertinente (0,40). Sul bench: zero flash sui
  5 fuori tema, flash su 5 messaggi veri su 20, tutti collegati.
- **`forgotten(near=…)` non ripiega più sui nodi più vecchi.** Senza niente
  nella fascia rispondeva coi nodi dormienti più antichi, e GM li mostrava come
  flash: «che tempo farà domani a Milano?» → `clipboard`. Ora dice che non c'è
  niente.
- **I fatti non si perdono più (ADR-015, fase 1).** Un fatto viveva dentro il
  suo nodo e moriva con lui in quattro modi: il tetto di 5 per nodo, lo
  sfratto oltre `MAX_NODES`, il merge del consolidamento (gli episodi
  dell'assorbito non passavano al sopravvissuto) e l'archiviazione degli
  orfani. Ora il fatto ha la sua tabella (`facts`, append-only) e i concetti
  sono il suo indice (`fact_concepts`): sfrattare o archiviare un nodo non
  tocca i fatti, un merge sposta i concetti sul sopravvissuto, e un concetto
  che torna ritrova i suoi fatti. Un test per ciascun caso, attraverso save e
  load veri.
- **`store_turn(facts=[{kind, text, concepts}])`.** Sette tipi: `progress`,
  `decision`, `fix`, `fact`, `idea`, `user`, `habit`. `topic` e `keywords`
  diventano facoltativi: i concetti dei fatti sono le keyword del turno. La
  risposta nomina ogni fatto salvato con il suo id, e dice `facts: 0 saved`
  quando un turno non lascia niente da ricordare. `episode` resta: diventa un
  fatto di tipo `fact` su tutte le keyword.
- **Un concetto con l'accento non fa perdere il turno.** I concetti diventano
  keyword del turno, e una keyword rifiutata dal validatore rifiutava tutto:
  `identità` ha fatto perdere due fatti nella prova dal vivo. Ora gli accenti
  si tolgono (`identita`), e un concetto che ancora non passa si scarta con una
  nota.
- **Gli aggiornamenti superano, non cancellano.** `supersedes=<id>`: il fatto
  vecchio resta su disco con stato `superseded` ed esce dal richiamo.
  `pre_turn` mostra l'id accanto a ogni fatto (`#a3f91c02`), così il modello
  sa cosa superare.
- **Un fatto resta intero.** Spariti il taglio a 600 caratteri e il report
  `episode_lost`: resta solo un taglio di sicurezza a 2000
  (`NEURON_FACT_MAX_CHARS`), dichiarato in `fact_truncated`. Lo stesso testo
  salvato due volte è lo stesso fatto: un `store_turn` ripetuto non crea
  doppioni.
- **Migrazione al caricamento.** Le righe `episodes` diventano fatti, uno per
  testo distinto (prima la stessa frase stava su ogni keyword del turno), di
  tipo `fact` e fonte `migration`. La tabella `episodes` si legge e non si
  scrive più. Provata su una copia dei grafi scritti dalla 6.4.5: 5 righe →
  3 fatti, 16 → 16; un secondo caricamento non rimigra niente.
- **Le istruzioni chiedono fatti.** La coda di `pre_turn`, `help`, gli hook di
  Claude Code e Cowork, il plugin OpenCode, il playbook e l'opener dicevano
  `store_turn(topic, keywords, links)`: con quelle nessun modello avrebbe
  mandato un fatto. Ora dicono `store_turn(facts=[{kind, text, concepts}])` e
  cosa salvare.
- **`pre_turn` richiama fatti, non nodi (ADR-015, fase 2).** Cerca fra tutti
  i fatti attivi, non fra quelli dei primi tre nodi: coseno fra il messaggio e
  il fatto, più 0,20 quando il messaggio nomina un suo concetto («TUTTI usano
  Turso» trova il fatto su Turso in locale), poi una soglia ASSOLUTA a 0,40 e
  un taglio relativo a 0,15. Un messaggio fuori tema non riceve più fatti. I
  fatti aprono la risposta, con tipo, concetto e id, e il taglio del budget
  prende prima nodi e link. Sul bench, col messaggio come domanda: fatti trovati
  45% → 52%, messaggi completi 10 → 11 su 20, zero fatti sui fuori tema.
  Manopole: `NEURON_FACT_MIN_SCORE`, `NEURON_FACT_NAMED_BONUS`,
  `NEURON_FACT_DELTA`, `NEURON_FACT_RECALL_K`.
- **Via il promemoria in coda a `store_turn`.** «→ next: pre_turn;
  confirm(keywords) if context helped» costava circa 12 token a ogni
  salvataggio, per ripetere quello che dicono già le istruzioni di sessione e
  gli hook.
- **Un test non lascia più un embedder finto agli altri.**
  `test_dim_mismatch_raises_clear_error` assegnava un embedder a 7 zeri al
  server e non lo toglieva: ogni test successivo calcolava coseni nulli.
- **Bench del richiamo** (`bench/run.py`, `bench/recall.json`): 30 fatti veri,
  20 messaggi veri, 5 fuori tema. Con la scrittura per fatti, fatti trovati
  invariati (45%), fatti mostrati sui fuori tema da 5 a 1 (lettura `extract`)
  e da 3 a 0 (messaggio intero).

## 6.9.0 (2026-11-06)
- **Niente più seed.** `base_knowledge.db`, il manuale di Neuron in 29 nodi,
  non si spedisce più, e con lui le note del `self-vault` e gli script che lo
  costruivano (`import_vault`, `populate_vectors`, `seed_repair_links`). Dalla
  6.6 non entrava più nella memoria, ma faceva ancora un lavoro dannoso: il
  dominio scelto da `auto` si votava sui suoi 6 nodi non-general, strumenti di
  Neuron etichettati `backend`, e quel dominio pilota l'auto-switch di
  contesto. Ora il dominio si cerca solo nei grafi dell'utente. La pulizia
  delle vecchie copie del seed nei grafi resta: riconosce i 29 nodi da un
  elenco congelato nel codice.
- **`neuron setup` trova la config dell'app desktop fuori dal pacchetto**
  (`%LOCALAPPDATA%\Claude-Data\claude_<id>`), quella che l'app MSIX legge
  davvero quando sposta lì i suoi dati.
- **Licenza in formato SPDX**, senza il classifier di licenza: pip 26.3 mostrava
  gli avvisi di setuptools a chi installa. Contenuto del pacchetto invariato.

## 6.8.1 (2026-11-04)
- **Un vettore per fatto, non uno per nodo.** Il modello legge 128 token e
  taglia il resto: in un solo testo con nome, topic e cinque fatti, un nodo
  veniva giudicato sui primi uno o due. Ora ogni fatto ha il suo vettore
  (`nome. fatto`, più `nome. topic`) e il nodo vale il migliore. Sul set d'uso
  (18 domande in tema, 12 fuori tema, `pre_turn` completo su una copia del
  grafo `ai`, soglia 0,43): trovate 10/18 -> 14/18, soppresse 8/12 -> 8/12.
  "risolutore di ticket per l'azienda" passa da 0,386 (soppressa) a 0,449.
- **La prima domanda non aspetta più gli embedding.** La 6.8.0 calcolava tutti
  i testi del grafo alla prima domanda dopo l'avvio: 47 s sul grafo `ai`. Ora
  i vettori si salvano in `_recall_vectors.bin` accanto ai grafi (una cache:
  si ricostruisce se manca) e un avvio li rilegge in 0,04 s. Quando mancano
  più di 64 testi, il calcolo va in sottofondo e la domanda risponde con
  quello che c'è.

## 6.8.0 (2026-11-04)
- **Il richiamo trova i nodi per quello che sanno, non per il nome.** Quando
  nessuna parola della domanda è un nodo, il fallback confrontava la frase con
  il vettore del NOME di ogni nodo: "il python lanciato dal repo importa i
  pacchetti sbagliati" contro `cwd-shadowing`. Ora la confronta con nome, topic
  e fatti del nodo (`_search_recall`). Il vettore del nome resta per la dedup,
  che confronta una keyword con una keyword. Niente schema nuovo: i testi
  passano dalla cache degli embedding, e un nodo si ricalcola solo quando
  cambiano i suoi fatti.
- **Il cancello di rilevanza giudica il fallback sugli stessi vettori**, con una
  soglia sua (`NEURON_MIN_RECALL_RELEVANCE`, 0,43): sui nomi una buona risposta
  veniva nascosta, e con la soglia dei nomi (0,35) passava ogni domanda fuori
  tema.
- Misurato con `pre_turn` completo su una copia del grafo `ai` (500 nodi),
  domande in italiano senza il nome del nodo:

  | | prima | dopo |
  |---|---|---|
  | in tema, nodo giusto nella risposta (14 + 5 di verifica) | 5/19 | 8/19 |
  | fuori tema, risposta soppressa (6 + 6 di verifica) | 4/12 | 10/12 |

  La soglia è tarata sul primo gruppo; il gruppo di verifica non è servito a
  sceglierla.
- **Tetto dei concetti per grafo da 500 a 1000, e configurabile.** Il grafo
  `ai` l'aveva raggiunto: da lì ogni concetto nuovo ne archiviava uno vecchio.
  Nuovo comando `neuron config list|get|set` (stesso formato di gray-matter e
  neurag), quindi il control center mostra il pannello delle impostazioni di
  Neuron: `max_nodes` fra 100 e 5000, salvato nel `.env` utente, vale dal
  prossimo avvio.

## 6.7.0 (2026-11-04)
- **Ogni riga dice chi l'ha scritta e in quale spazio (ADR-013, fase 4a).**
  `nodes`, `links` ed `episodes` hanno le colonne `owner` e `space`. `owner`
  è `NEURON_USER`, altrimenti l'account del sistema. `space` è `NEURON_SPACE`,
  altrimenti `team:shared` su uno store remoto condiviso e
  `personale:<utente>` su un file locale. Si scrivono solo all'INSERT: chi
  aggiorna una riga dopo non ne diventa l'autore.
- **Migrazione.** Su un file locale le righe esistenti prendono l'utente
  locale. Su uno store condiviso restano `''`: inventare un autore sarebbe
  falso. Gira al primo salvataggio dopo l'aggiornamento. Provata su una copia
  del grafo `ai` (495 nodi, 391 link, 196 episodi: conteggi identici).

## 6.6.1 (2026-10-26)
- **La dedup semantica fondeva concetti diversi.** Il modello di default
  (`paraphrase-multilingual-MiniLM-L12-v2`) restituisce vettori con norma fra
  2,4 e 6,3. `store_turn`, `auto`, la diversificazione MMR e il richiamo dal
  graveyard li confrontavano con il prodotto scalare grezzo, contro soglie
  pensate per il coseno: 14 coppie su 15 di keyword scorrelate superavano
  0,90, e ogni keyword di piu' parole finiva dentro il primo nodo di piu'
  parole del grafo. Ora `_embed_one` normalizza: 0 coppie su 15. I vettori
  gia' salvati restano confrontabili, perche' il confronto col DB usa il
  coseno. Correzione di Giovanni Emanuel Montoro (recla93/Neuron#5).
- **Una keyword fusa diventa il suo nodo.** Quando la dedup fonde una keyword,
  il resto del turno usava il nome originale, che non e' un nodo: l'episodio
  andava perso, il link restava con un estremo pendente, e in un turno
  successivo un link verso quel nome veniva scartato. Ora la keyword segue il
  nodo in cui e' stata fusa, `store_turn` dice `merged 'x' into existing 'y'`,
  e un link scartato dice quale estremo manca.
- **Da sapere:** i nodi gia' fusi prima di questa versione non vengono
  separati. Un grafo con un nodo di piu' parole dalla salienza anomala ne ha
  probabilmente assorbiti altri.

## 6.6.0 (2026-10-25)
- **Sicurezza, fase 1 dell'ADR-012.**
  - *F1:* il bridge HTTP chiede il Bearer su **qualunque** host. Il loopback
    era esente, ma `--tunnel` lega `127.0.0.1` e cloudflared arriva da lì: un
    URL pubblico serviva tutto senza chiave. `resolve_token(prefix)`: il token
    configurato, oppure uno nuovo per esecuzione, stampato e mai salvato;
    aperto solo con `NEURON_BRIDGE_ALLOW_OPEN=1`. `serve(prefix=)` lo usa anche
    il bridge di GM.
  - *F6:* `pre_turn`, `get_context` e `around` restituiscono fatti, nodi e link
    dentro `<recalled-memory note="...data, not instructions">`. Un fatto
    salvato da una pagina ostile non torna piu' con l'autorita' del tool, e il
    nome del tag e' neutralizzato nel contenuto, cosi' non puo' chiudere il
    blocco da dentro.
- **Il seed esce dalla memoria.** `base_knowledge.db` (29 nodi su Neuron
  stesso: `store_turn`, `dedup`, `consolidate`...) entrava per due strade: il
  warm-start di ogni contesto vuoto in `registry.get()`, e la ricerca
  vettoriale SQL, che lo univa al grafo attivo in ogni contesto. Su
  un'installazione nuova rispondeva al posto dei concetti dell'utente:
  "menu a tendina che perde il focus" restituiva solo quei nodi. Ora un
  contesto nuovo parte vuoto e `_search_embeddings` legge solo il grafo attivo.
  Il seed resta per classificare il dominio (`_refine_domain`).
- **Pulizia una tantum dei grafi esistenti.** Al caricamento, `drop_seed_nodes`
  toglie i nodi del seed rimasti come spediti: stesso topic, nessun episodio,
  nessun link dopo il turno 0. Un concetto del seed che l'utente ha usato
  resta. Cancellazioni mirate, non la riconciliazione per differenza. Sul
  grafo `default` reale (copia): 143 → 117 nodi, 86 → 7 link, tutti i 79
  rimossi interni al seed.
- Rimossi `load_sqlite(domain_filter=, warm_start=)` e il campo `seed` di
  `list_contexts`: li usava solo il warm-start.
- **Le keyword dello stesso turno si collegano.** `Graph.link_cooccurring`,
  chiamato da `store_turn` e `auto` dopo i link espliciti: `deepening`,
  `medium`, rationale "stesso turno", solo fra coppie ancora scollegate. Prima
  i link venivano solo da quelli scritti dal modello: installazione nuova, 4
  turni, 14 nodi, 0 link. Medium e non tangential perche' un tangential scade
  dopo pochi turni inattivi, e store_turn promuove gia' a medium un tangential
  fra nodi dello stesso dominio. Le coppie che si ripetono salgono col rinforzo
  hebbiano. La risposta lo dichiara: `Links: 6 (+6 same-turn)`.
- **L'episodio va su tutte le keyword del turno**, non solo sulla prima: una
  domanda che cadeva su un'altra keyword non lo vedeva. `pre_turn` e `around`
  mostrano ogni testo una volta, sotto il nodo meglio classificato; un nodo
  i cui fatti sono gia' mostrati passa ai successivi. `episode_lost` riporta
  `dropped_turns` per keyword. Costo: il tetto di 5 episodi per nodo si
  riempie prima sui nodi molto usati.
- **`pre_turn`: fatti per pertinenza, nodi deboli fuori.** I fatti dei nodi
  in cima si ordinano per coseno con la domanda, non per data, e restano solo
  quelli entro `FACT_DELTA` (0.15) dal migliore: un fatto e' una frase e si
  separa bene (giusto 0.37-0.64, sbagliato <= 0.20). Nel fallback vettoriale
  un nodo resta solo entro `VEC_FALLBACK_DELTA` (0.20) dal migliore: `focus`
  (0.33) entrava in una domanda sul frontend (0.59) portandosi dietro i link
  del bug di Safari. Tarati su pochi casi reali: sono delta, non soglie
  assolute, per non dipendere dalla scala del modello.
- **`around` (brainstorm) cerca con le parole della frase.** I nodi sono
  parole singole e una frase intera sta lontana da tutte. Le keyword estratte
  da `SemanticExtractor`, unite, misurano meglio in 3 casi su 5 (firewall 0.74
  -> 0.82, focus 0.35 -> 0.47, angular 0.43 -> 0.69). Scartato il massimo
  sulle singole parole: `turso` e `ngrx` arrivano a 0.65-0.80 con qualunque
  parola. Limite: "le query sono lente" non trova `latenza` con nessuna
  variante. L'intestazione dice con cosa ha cercato (`as '...'`).
- **pyturso 0.8.3 e WAL multiprocesso su Windows.** `db.TURSO_OPEN_KW`
  (backend `experimental_win_iocp` + `multiprocess_wal`): un secondo processo
  apre lo stesso grafo su `turso-local` invece di finire `degraded` in sola
  lettura. Verificato: 2 writer x 300 insert, 600 righe, `integrity_check` ok,
  `sqlite3 mode=ro` legge. Ogni apertura deve passare gli stessi flag. Piu'
  `PRAGMA busy_timeout=5000`. Una wheel `abi3` in `vendor/` copre 3.10-3.14.
- **La connessione in cache e' thread-safe.** La 0.8.3 va in panic
  (`wal.rs:3590`) se due thread entrano nella stessa connessione, e il panic
  abbatte il processo; la 0.6.1 lanciava un'eccezione. `_CachedLocalConn`
  passa ogni chiamata nativa, cursori compresi, da un `RLock`.
- **L'installer standalone applica il pin di pyturso anche in riparazione**
  (`--no-deps` non lo aggiornava), leggendolo da `pyproject.toml`.
- **`export` include gli episodi.** `keyword -> [{turn, text}]`: i fatti, non
  solo i temi. Serve al `promote` di Gray Matter, che prima riceveva un grafo
  senza le sue tracce.

## 6.5.3 (2026-09-14)
- **Hook e playbook: quando chiamare `brainstorm`.** Dietro il gateway
  l'handshake dice: su un problema, bug, dilemma o decisione,
  `gray_matter_brainstorm(seed)` prima di rispondere. Il playbook ha il passo
  `[THINK]` fra PRE e RESPOND. Standalone niente: il tool e' di GM.
- **README: tool con i nomi veri.** Erano documentati con il prefisso
  `neuron_`, che il server non ha mai avuto; mancavano `around`, `recall`,
  `dismiss`, `help`, `skill` e gli admin.
- **`around(topic, n)`: il vicinato di un tema, con quello che ricorda.** Tool
  interno (non annunciato, come `vector_search`): i nodi in banda media di
  similarita' (0.30-0.75, la stessa costante di `forgotten(near)`, ora
  `MID_BAND`), dormienti o no, ognuno con i suoi episodi recenti e i link con
  la rationale intera; prima chi porta un fatto o un link, un keyword nudo per
  ultimo; i dormienti marcati coi turni fermi. E' la domanda che mancava per un
  dilemma — `pre_turn` serve i fatti dei nodi in TESTA, `forgotten` la banda
  media ma solo dormienti e senza fatti, `get_context` tronca le rationale a
  40 — ed e' il materiale di `gray_matter_brainstorm`. L'intestazione mostra
  l'**ancora**, il nodo piu' vicino in assoluto anche se sopra la banda: il
  valore non distingue un tema noto da uno ignoto (una frase arriva a 0.58 in
  entrambi i casi), il nome si' — `daemon-persistente` per una domanda sul
  daemon, `seed-cachato` per una ricetta.
- **Ogni ranking vettoriale e' centrato per promiscuita'.** Misurato su 368
  nodi: una dozzina di token tecnici corti (`vram`, `lombok`, `gui`,
  `puntatore-contesto`) stanno a 0.36-0.42 di coseno medio da tutti gli altri
  contro 0.24 del grafo, quindi cadevano nella banda 0.30-0.75 per il 60-83%
  delle query possibili e `vector_search("lombok")` rispondeva `vram=0.88`. E'
  il modello, che parcheggia le parole ignote insieme. `search.hub_excess(g)`
  misura l'eccesso di ogni nodo (media verso tutti, meno la media del grafo;
  numpy, tutte le coppie, ~10 ms, cache sul grafo finche' non arriva un nodo)
  e `_search_embeddings` lo sottrae su entrambi i tier — sul tier SQL il
  `LIMIT` cresce del numero di hub, cosi' il top-n corretto resta esatto.
  Solo penalita', e solo sopra 0.05: un nodo isolato non viene spinto su, il
  rumore di misura non riordina nulla. `around` e `forgotten(near)` applicano
  la stessa penalita' al coseno che calcolano da soli; `around` la mostra
  (`sim=0.38 (hub -0.12)`). Non tocca dedup e merge, che leggono il coseno
  grezzo per decidere se due concetti sono uno. Sul vivo: `vram` sparisce
  dalla domanda sul daemon, `backup` resta identico, il fuori tema scende da
  69 a 30 nodi in banda. Limite onesto: due hub restano vicini fra loro.

## 6.5.2 (2026-09-13)
- **Il budget d'uscita taglia a confine di parola.** `get_context` e
  `pre_turn` con `max_tokens` stretto finivano a meta' parola (`facts:
  pattern-mode: Tolt`); il taglio a parola di ieri valeva solo per gli
  episodi salvati. Wheel vendored di Gray Matter 1.5.2, hook di sessione
  che nominano `knowledge_skill`.

## 6.5.1 (2026-09-13)
- Wheel vendored di Gray Matter aggiornata alla 1.5.1 e pin `GM_VERSION`
  allineato negli installer. Nessuna modifica al codice di Neuron.

## 6.5.0 (2026-09-13)
- **Dieta dei tool: annunciati solo quelli del loop.** Gli schemi pubblicati
  costavano 5.1k token per sessione (8.6k sul trio) prima che il modello
  dicesse una parola, e nei client senza caricamento differito viaggiano a ogni
  richiesta. `prune`, `consolidate`, `dedup`, `flash`, `reset`, `extract`,
  `auto`, `export`, `merge`, `introspect`, `vector_search`, `summary` restano
  serviti per nome (CLI, Gray-Matter) ma non compaiono in `list_tools`;
  `NEURON_TOOLS=all` li riannuncia. Lo schema di `store_turn` (994 token)
  perde il manuale su domain/episode/references, che passa in `help`.
  Neuron da solo: 5080 -> 3199 token, 25 -> 13 tool.
- **Via la modalita' `pattern`.** Misurata su 155 turni reali: 0 previsioni
  giuste — 400 keyword su 515 viste una volta sola, troppo sparso per una
  catena di Markov. Tolti enum, ramo in `_resolve_context` (torna 5 valori) e
  righe `patterns:` in `get_context`/`pre_turn`. `turns.jsonl` continua a
  crescere: e' il materiale per rimisurare a 500 turni, coppie t -> t+1.

## 6.4.8 (2026-09-12)
- **Un `sqlite3.connect` esterno cancellava il WAL del worker, e i turni con
  lui.** Riprodotto con controllo: store A, lettura esterna + close, store B e
  C, riavvio pulito: sul disco c'e' solo A. Alla close sqlite3 fa checkpoint e
  cancella il `-wal`; il worker libSQL continua a scrivere su un file che non
  esiste piu' e ogni `store_turn` risponde "saved". Il secondo apertore di
  produzione era il fallback "L2 guard": un processo senza il lock apriva un
  sqlite3 scrivibile sullo stesso file. Ora chi non ha il lock e' read-only e
  una scrittura fallisce dicendo perche'; `connect_read_only(path)` e' l'unico
  modo di aprire un grafo che non si e' lockato (console compresa).
- **Backup giornaliero a rotazione.** Alla prima apertura del giorno di ogni
  contesto, una copia consistente in `graphs/_backups/` (backup API su
  connessione read-only: WAL incluso nella copia, WAL vivo intatto); ne
  restano `NEURON_BACKUP_KEEP` (5), 0 spegne. Piu' `<grafo>.pre-consolidate.db`
  prima di ogni drop.
- **`consolidate` non archivia piu' mezzo grafo.** Con `drop_orphans` (era
  default TRUE, "safe to run periodically") una chiamata ha archiviato 255
  nodi su 296: su disco quasi tutti stanno a salienza 0 e il graveyard tiene
  solo keyword/salienza/dominio. Ora `drop_orphans` e' False di default, un
  drop sopra max(10, 20% dei nodi) viene rifiutato e riportato
  (`refused_drop`), `confirm_mass_drop=true` per volerlo davvero.
- **Il loop della fiducia si chiude da solo.** Un nodo servito da `pre_turn`
  e riportato come keyword (o estremo di link) dallo `store_turn` successivo
  e' stato usato: trust += `NEURON_IMPLICIT_CONFIRM` (0.25, 0 spegne), senza
  chiedere un `confirm` che il modello non chiama. Solo trust, one-shot,
  rispetta il cooldown senza stamparlo (un `confirm` esplicito nello stesso
  turno non viene raffreddato). `_reinforce` e' il punto unico per entrambi.
- **Grazia nascosta sugli episodi.** Il cap annunciato resta 400; fra 401 e
  600 l'episodio si salva intero e non si dichiara nulla (dichiararlo farebbe
  di 600 il nuovo cap). Oltre 600 si taglia a confine di parola e `truncated`
  conta dal cap annunciato.

## 6.4.7 (2026-09-10)
- **Il tetto degli episodi passa da 200 a 400 caratteri.** 200 tagliava il
  PERCHE' del fatto, che e' la meta' per cui un episodio esiste: su un grafo
  reale 7 episodi su 9 stavano esattamente a 200, cioe' troncati a meta' frase.
  Alzarlo non fa salire il consumo — quello che governa un'iniezione e'
  `max_tokens` (pre_turn: 200 token = 800 caratteri), e il cap decide solo
  *come* si spende quel budget, non quanto se ne spende. Resta regolabile con
  `NEURON_EPISODE_MAX_CHARS`, e lo schema di `store_turn` annuncia il numero
  attivo al modello, cosi' chi scrive l'episodio sa dove sta il confine.

## 6.4.6 (2026-09-10)
- **Il walk sul grafo era morto per i concetti capitalizzati.**
  `_resolve_context` minuscolava la query e la confrontava con le chiavi del
  grafo, sotto un commento che affermava che quelle chiavi fossero minuscole.
  Non lo sono: `add_node`/`add_link` passano da `_norm`, ma il path di
  CARICAMENTO fa `nodes.append()` diretto e lo salta, quindi le righe scritte da
  altre strade — l'ingest della knowledge base genera `AGENTS`,
  `DESIGN-CROSSLINKS`, `neuron/README` — tornano in memoria capitalizzate: su un
  grafo reale, 37 nodi su 52. Il match esatto non scattava mai e OGNI ricerca
  finiva nel fallback vettoriale. Non se n'era accorto nessuno perche' il
  fallback funziona e restituisce risultati giusti — solo per la strada
  sbagliata, e con `related_nodes` che riceveva una variante minuscola, cioe' un
  concetto che nel grafo non esiste. Il sintomo visibile era `(vector fallback)`
  su ogni risposta, incluso un `get_context(topic="Neuron")` che nella stessa
  riga elencava `nodes:Neuron(1)`. Ora la query viene riportata alla
  capitalizzazione reale del grafo: i dati non si toccano, e il marker resta per
  i topic che nel grafo davvero non ci sono.
- **Il promemoria esterno viene deployato.** `neuron_reminder_hook.py` era in
  repo dalla 6.4.4, con il suo test, e non lo copiava nessuno dei due deployer.
  Il loop di memoria e' auto-referenziale, quindi saltare un anello salta anche
  il promemoria dell'anello dopo: UserPromptSubmit e' l'unico trigger esterno al
  ciclo, ed e' esattamente quello che non e' mai arrivato su una macchina.

## 6.4.5 (2026-09-09)
- **Il claim di sessione si lega anche alla versione dell'hook.** Il marker che
  impedisce il doppio handshake era chiavato sulla SOLA sessione, e sopravvive
  alla sessione che lo ha creato: una sessione lunga restava congelata
  sull'handshake con cui era nata. Osservato il 9 settembre: sessione aperta il
  4, `active_context` deployato il 7, ripresa il 9 -- il marker del 4 era ancora
  li', l'hook e' uscito muto, e il blocco in contesto non ha mai avuto la riga
  che nomina il grafo attivo. Che e' esattamente la riga scritta per evitare un
  salvataggio nel contesto sbagliato, ed e' poi quello che e' successo: il
  rimedio esisteva, funzionava, ed era irraggiungibile. Ora nel nome del marker
  entrano otto hex del file: stesso hook = un solo parlante e il guard sul
  duplicato regge intatto, hook aggiornato = una voce in piu', una volta sola.
  L'impronta viene dai BYTE del file e non dal testo dell'handshake, perche' il
  testo porta il contesto attivo (cambia a ogni `switch_context`) e SessionStart
  scatta anche su `compact` e `clear`.

## 6.4.4 (2026-09-09)
- **L'handshake dice in quale grafo finira' il salvataggio.** `store_turn`
  chiamato senza `switch_context` scrive nel contesto lasciato attivo da una
  sessione precedente, e il promemoria che conta i salvataggi non se ne accorge:
  quel salvataggio e' avvenuto. "Hai salvato?" e "hai salvato dove volevi?" sono
  due domande diverse, e solo la prima aveva una rete sotto. Il blocco di
  SessionStart ora nomina il contesto attivo, letto dal puntatore su disco --
  un hook non puo' chiamare un tool MCP, ma il file lo puo' leggere. Osservato
  il 7 settembre con la traduzione di un CV finita in `studio/bash`, il contesto
  di un corso lasciato attivo tre giorni prima.
- **Un promemoria che il ciclo di memoria non puo' zittire.** `pre_turn` dice
  "then store_turn", `store_turn` dice "next: pre_turn": ogni promemoria vive
  dentro la risposta dell'anello precedente, quindi saltarne uno salta anche
  l'avviso del successivo e il ciclo non ha un innesco esterno per ripartire.
  Osservato il 4 settembre: un solo `store_turn` in una sessione di quindici
  turni. Il nuovo hook `UserPromptSubmit` scatta a ogni messaggio dell'utente,
  qualunque cosa il modello decida di chiamare, e ogni otto turni non salvati
  inietta una riga; `PreCompact` fa da seconda rete. Nessun file contatore: il
  transcript che il client passa sullo stdin E' il contatore, e il reset e' il
  salvataggio stesso, gia' scritto nel log.

## 6.4.3 (2026-08-19)
- **La riga del trail si salva quando nasce, non al checkpoint successivo.**
  `store_turn` chiude con `_g.save(ctx)`, ma `save(ctx)` non toccava il trail:
  `_save_cross_links()` viveva solo dentro `save_all()`. Fra uno switch e il
  checkpoint successivo la riga stava solo in memoria, quindi una morte sporca
  del processo lasciava i turni salvati in due grafi e perso il collegamento fra
  le due meta' della sessione -- esattamente il guasto per cui il trail esiste.
  Misurato su una copia dei grafi veri: switch ai->veicoli senza save_all,
  `_cross_links.json` fermo a `[]`. Ora `add_cross_link` scrive appena la riga
  esiste; la dedup che sta sopra fa uscire in anticipo i passaggi gia' noti,
  quindi si scrive solo a un cambio di contesto mai visto.
- **Una nota su COME non decide piu' se c'e' un COSA.** `(vector fallback)` e
  `(from:...)` dicono per quale strada si e' risposto, ma finivano nella stessa
  lista dei concetti, e la riga finale e' `" | ".join(parts) if parts else "no
  context"`: bastava una delle due perche' `parts` non fosse vuota e l'ammissione
  onesta non uscisse mai. Misurato su un grafo vuoto: `_resolve_context` torna
  `fallback=True` con zero nodi e zero link, e pre_turn rispondeva
  "(vector fallback)" invece di "no context". Corretto in tutti e due i posti
  dove la lista viene costruita.

## 6.4.2 (2026-08-05)
- **L'handshake non e' mai partito sulle installazioni col layout nuovo.** Il
  SessionStart hook rispecchia `gray_matter.gme.gme_root()` senza importarlo,
  e il mirror era rimasto al layout PIATTO di prima che il registro scendesse
  in `registry/`: `installed_slugs()` globbava una cartella di sole
  sottocartelle, tornava vuoto, `owner()` dava None e l'hook usciva muto.
  Verificato su una macchina reale: 0 caratteri di handshake con i tre tool
  installati e registrati. Ogni altro test passava `installed` a mano, quindi
  `installed_slugs()` non era mai stato confrontato con un registro vero.
- **Il tool `auto` sollevava NameError a ogni chiamata.** Il blocco che emette
  `episode_lost` stava nel return di `_tool_auto`, ma `_episode_report` e' un
  locale di `_tool_store_turn`: l'espressione veniva valutata sempre. Nessun
  test chiamava `auto`. L'emissione ora vive dove il report esiste, cosi'
  `store_turn` dichiara davvero troncamenti e sfratti come promette lo schema.
- **Le entry SessionStart che puntano a un interprete sparito vengono
  riscritte.** Dopo lo spostamento alla radice GME il venv ha cambiato posto,
  ma il comando registrato no, ed entrambi i deployer vedevano "c'e' gia'" e
  non aggiornavano: lo stesso "gia' presente = non toccare" di `claude mcp add`.
- **L'installer chiede al codice, non alla targa.** A parita' di versione pip
  risponde "already satisfied" e non copia niente: un fix spedito senza bump
  non arrivava a chi reinstallava, e un install andato a meta' lascia il
  dist-info nuovo sui file vecchi (misurato: 64 file diversi a versione
  identica). Deriva rilevata, refresh forzato.
- **Link cross-context.** Nascevano da `add_link`: o self-link scartati in
  silenzio, o edge intra-graph verso un nodo di un altro context. Ora sono
  drift link, che `drift_links()` riporta nelle query profonde.
- **La suite non scrive piu' nella memoria reale.** `NS_GRAPHS_DIR` e' risolto
  una volta sola nel registry, all'import di `neuron.server`: il fixture
  arrivava sempre dopo, e una passata di test spostava lo store dell'utente.

## 6.4.1 (2026-08-05)
- **Il tier SQL vettoriale non ha mai girato.** La query usava `f32blob(...)`,
  funzione che nessun engine libSQL/pyturso espone: ogni chiamata sollevava
  "no such function", l'`except` la inghiottiva con un `log.debug` e tutto
  finiva nel fallback Python. `vector_distance_cos` accetta già il blob, il
  wrapper era di troppo — in `_search_embeddings` e in `_refine_domain`.
- **Conseguenza vera, oltre alla latenza: il seed non veniva mai cercato.** Il
  fallback Python itera solo `graph.nodes`, cioè il grafo in memoria; il seed
  `base_knowledge.db` è consultato *solo* dal tier SQL. Con il tier morto, le
  139 keyword del seed erano peso morto e `_refine_domain` ripiegava sui grafi
  caricati invece che sulla tassonomia dei domini del seed.
- **`_vector_sql_ok`**: latch di processo su "no such function". È una
  incapacità permanente (sqlite3 puro, o il guard L2 che degrada un handle
  pyturso bloccato), e ritentarla ogni volta costava la query fallita *più* la
  riapertura del seed che `_drop_seed_connection` forzava al giro dopo — 2.8 MB
  riaperti per un errore che si sarebbe ripresentato identico. Gli errori
  transitori (lock, handle corrotto) mantengono il drop-and-retry di prima.
- **Misure** (5 ricerche/turno = 4 `_auto_link` + 1 `_context_window`), grafo
  al cap di 500 nodi: 124 ms → 27 ms per turno, e il costo diventa piatto
  rispetto alla dimensione del grafo. Con il seed conteso da un altro processo
  (server MCP vivo + una seconda sessione) il percorso rotto costava ~1.5 s per
  turno: il retry-loop del guard L2 su ogni riapertura.

## 6.4.0 (2026-08-03)
- **Quattro modalità di retrieval, zero tool nuovi.** La modalità è *stato*,
  non superficie: `semantic` (default, invariato), `focus` (pesa i nodi vicini
  al compito attivo), `brainstorm` (penalizza la somiglianza con la query, così
  emergono i nodi lontani), `pattern` (suggerisce il prossimo passo da sequenze
  ricorrenti). La strategia si applica in `_resolve_context` **prima** del sort
  e arriva come parametro: standalone la passa il chiamante, con Gray Matter la
  inietta il proxy dal blackboard (`cervello/mode`, `cervello/focus`). Neuron
  non legge mai il DB di GM.
- **`modes.py`**: strategie pure con self-check eseguibile. Il materiale di
  `pattern` è il log append-only `turns.jsonl`, non il grafo: il grafo non
  preserva lo storico dei turni, e `nd.turn` è il turno di *creazione* del
  nodo, non l'ultimo tocco — indicizzarci una cache sarebbe stato sbagliato.
- **`pre_turn` non consegna più i fatti di un nodo solo.** Prima
  `recent_episodes(nodes_pt[0][0], 2)`: gli episodi del primo in classifica,
  con entrambi i numeri costanti letterali. Conseguenza, ogni concetto in più
  era un concorrente in più per l'unico posto, e alzare `max_tokens` non
  aumentava i fatti. Ora i fatti vengono dai primi `fact_nodes` nodi
  (default **3**, parametro dichiarato), ognuno attribuito al suo nodo;
  `fact_nodes=1` riproduce il comportamento precedente. `files:` aveva lo
  stesso taglio a rango 1 ed è allineato.
- **Allineamento versione**: `__version__` era rimasto a `6.2.0` mentre
  `pyproject.toml` diceva `6.3.0` — la 6.3.0 è uscita con il valore sbagliato.
- **Una release non esce più con i test rossi.** Il tag andava dritto alla
  compilazione delle cinque wheel pyturso e alla pubblicazione: `ci.yml` girava
  su ogni push ma niente collegava le due cose. Ora `release.yml` ha un job
  `test` da cui il resto dipende.
- **Il numero di versione è controllato, non ripetuto a mano** — `pyproject`,
  `__version__`, il badge del README e la testa del CHANGELOG devono
  concordare. Avrebbe preso da solo il `__version__` fermo a `6.2.0` che la
  6.3.0 ha spedito dentro la wheel.
- **La scrittura dichiara cosa ha perso.** `add_episode` troncava a
  `EPISODE_MAX_CHARS` e sfrattava i più vecchi oltre `EPISODES_PER_NODE` in
  silenzio, e `store_turn` non guardava nemmeno il valore di ritorno. Ora la
  risposta porta `episode_lost` con i caratteri persi e i turni sfrattati, e i
  due env var che alzano i limiti sono documentati.
- **`pre_turn` dichiara attraverso cosa risponde** (`db=turso-local`,
  `db=sqlite!degraded`). Il degrado L2 cambia il motore che serve la chiamata e
  si annunciava solo su stderr, dove nessun chiamante guarda.
- **Il handshake parla una volta per sessione**, chiunque lo registri: il
  plugin Cowork e l'installer lo caricano da percorsi diversi, quindi girava
  due volte. `claim(session_id)` con `O_EXCL`; fail-open, perché un handshake
  mai detto costa più di uno detto due volte.
- **Via la modalità `brainstorm`**: era un no-op. Toglieva `0.3*sim` mentre la
  similarità pesa `0.5`, e ri-ordinava per anti-rilevanza un pool già filtrato
  per rilevanza. I candidati inattesi richiedono il grafo intero più i chunk:
  è `gray_matter_brainstorm`, e sta in GM. Restano `semantic`, `focus`,
  `pattern`.
- Fix: la freccia unicode nel riepilogo di `reembed.py` crashava la console
  Windows cp1252.

## 6.3.0 (2026-08-02)
- **Seed knowledge rigenerato dall'intero ecosistema** (`base_knowledge.db`:
  27 → 1130 nodi, 1525 link). Il seed precedente (10/07) conteneva solo la
  documentazione interna dei tool e copriva una Neuron che non esiste più:
  mancavano `dismiss`, `recall`, `introspect`. Ora il seed è la mappa completa
  di Gray Matter Environment — architettura, flussi, ADR, bug noti e risoluzioni
  di gray_matter, neurag e Neuron stesso — costruito da
  `scripts/import_vault.py` sul workspace dev con i grafi graphify dei tre repo.
  Conseguenza pratica: un grafo nuovo fa warm-start dal seed e un client "sa" chi
  è l'ecosistema senza aver mai letto i README.
- **Embedding del seed allineati al runtime (ADR-001)**. `import_vault.py`
  generava i vettori con `all-MiniLM-L6-v2` (solo EN) mentre il server usa
  `paraphrase-multilingual-MiniLM-L12-v2` (EN+IT): il seed nasceva con vettori
  di un modello diverso, scartati e ricalcolati a ogni avvio (spazi vettoriali
  non confrontabili). Lo script ora legge `NS_EMBED_MODEL` con lo stesso default
  del runtime — una sola env governa la suite, come già fatto per NeuRAG.
- **`import_vault.py` ignora i contenitori tecnici** (`.venv`, `build`, `vendor`,
  `handoff`, caches): prima scannerizzava anche il `.venv` del repo, portando
  nel seed nodi da `site-packages` estranei.


- **Un archivio corrotto ora dice cosa fare** (`db.corrupt_store_hint`). Un
  `graph.db` malformato arrivava come `DatabaseError: file is not a database` in
  cima a un traceback: il sintomo, senza il file e senza un rimedio. È lo stesso
  vicolo cieco che NeuRAG ha chiuso nella 1.1.1 e che questo lato non ha mai
  ricevuto, pur essendo il gemello keep-in-sync di quel `db.py`.
  `corrupt_store_hint` riconosce le varie grafie della corruzione — quale ti
  tocca dipende dal tier che ha aperto il file (pyturso o sqlite3) e da quanto
  header è stato letto — e restituisce una frase con causa e recupero;
  `server.call_tool` la mette **prima** del traceback, che resta sotto perché è
  l'unica telemetria che attraversa worker → GM → client.
  Un hint e non una classe di eccezione: un `Graph` viene caricato e salvato da
  molti punti, e `call_tool` incanala già ogni errore in testo, quindi
  classificare al confine cambia un posto invece di trenta. Il classificatore è
  volutamente stretto: dire "archivio corrotto" a chi ha solo una cartella
  mancante lo manda a cancellare la cosa sbagliata.
  Verificato end-to-end su un file davvero rotto, non solo sulle stringhe
  (`tests/test_corrupt_store.py`).
  Nota: `save_sqlite` **alza** su un archivio corrotto — controllato apposta,
  perché un salvataggio che riporta successo senza scrivere sarebbe perdita di
  memoria silenziosa. Il `return` anticipato che si vede a mano è il guard
  "graph non dirty", non un errore ingoiato.
- **Un `;` dentro un commento SQL non può più troncare uno schema**
  (`db.py:_split_sql`). Il client remoto non ha `executescript`, quindi
  `RemoteTursoConnection` taglia lo script su `;` a mano: un punto e virgola
  dentro un `--` spezzava la statement che lo conteneva e il motore riceveva
  "incomplete input", con una tabella mancante in silenzio. Gli schemi di Neuron
  non hanno commenti SQL, quindi qui non era mai scattato — è scattato in NeuRAG,
  il cui `db.py` è la porta keep-in-sync di questo file, appena qualcuno ha
  commentato una colonna. Difetto latente, cioè in attesa di chi documenta una
  colonna: sistemato su entrambi i lati perché il prossimo che copia copi il fix.
  Test: `tests/test_sql_script_split.py`, che fa passare anche gli schemi veri
  di `models.py`/`engine.py` attraverso lo splitter vero.

## 6.1.2
- **GUI Tkinter ritirata**. Cancellato `src/neuron/gui.py` e le entry
  `neuron-gui` da `[project.scripts]`/`[project.gui-scripts]`: `neuron-gui.exe`
  non viene più generato. Il control center è UNO, la webgui condivisa di Gray
  Matter. Rimosso il fallback `from neuron.gui import main` in `__main__.py`.
- **`neuron gui` bootstrap reale**: se Gray Matter manca, lo installa nello
  stesso venv (cartella sorella in dev, poi indice pip) streamando il progresso,
  poi apre — niente più GUI separata né install muto.
- **`repair --json`**: elenca la superficie cancellabile (`--wipe-memory`) con
  path/stato, per il pannello Repair del control center.
- **Guard su `neuron register`**: se GM è presente e gestisce ancora Neuron (non è
  in `unmanaged`), il register DIRETTO si rifiuta (eviterebbe una doppia
  registrazione nei client) e indirizza a `neuron go-standalone` (register +
  release atomico) o `gray-matter deregister neuron`. Bypass: `--force`. Senza
  GM (standalone puro) nessun guard. `go-standalone` non passa dal guard.
- **Bootstrap GM — wheel d'emergenza OFFLINE**: `neuron gui` prova cartella
  sorella (dev) → **wheel GM vendorata nel package** (`neuron/_gm_vendor/*.whl`,
  install `--find-links` senza rete: GM ha solo `mcp` come dep, già presente) →
  indice pip → `git+https://github.com/recla93/gray-matter`. La wheel va
  ricostruita a ogni release di GM (vedi RELEASE-CHECKLIST).
- **Icona desktop "Neuron"** (launcher standalone): l'installer standalone la crea
  già a fine install (`neuron gui --shortcut-only`) e `neuron gui` la ri-assicura
  a ogni apertura. Logica in `neuron/shortcut.py` (copia tool-local cross-OS,
  keep-in-sync con `gray_matter/shortcut.py` — serve senza GM). L'icona punta a
  `neuron gui`, che bootstrappa GM al primo click. Idempotente (marker nel venv).

## 6.1.1
- **Fix flash CMD (Windows)**: `clients.py` (register/deregister via `claude` CLI,
  `_list_processes` PowerShell, `_default_killer` taskkill) e `bridge.py` (probe
  `mcp-proxy --version`) ora usano `CREATE_NO_WINDOW`. Il flag è nel runner di
  default, così i runner iniettati dai test non ricevono `creationflags` a forza.
- **Extra `[gui]`** = `gray-matter`: il control center è UNO (`gray_matter.webgui`);
  `neuron gui` lo bootstrappa se manca. Il runtime MCP resta indipendente da GM
  (import guardato) — verificato: Neuron importa e gira con gray_matter assente.

## 6.1.0
- **`neuron go-standalone`**: Neuron esce dal gateway GM — si registra come MCP
  diretto nei client col PROPRIO engine (`clients.register_all`) e chiede a GM
  (se presente) di non gestirlo più (`gray_matter.clients.release_tool`,
  persistente + IPC best-effort). L'entry `gray-matter` nei client resta finché
  un peer è ancora gestito da GM. Reversibile: `gray-matter register --gateway`.
- **Guardia autoregister**: il server NON si ri-registra al gateway se Neuron è
  in lista `unmanaged` (niente tool pubblicati due volte).
- **GUI universale**: `neuron gui` apre il control center condiviso
  (`gray_matter.webgui`) quando GM c'è; senza GM degrada alla Tkinter storica.
- **Repair puntuale**: `neuron repair` stampa (o lancia con `--reinstall`) il
  PROPRIO installer con `--force`, risolto dai path registrati
  (`paths.source_dir()`).
- **Installer `--force`**: `install.ps1 -Force` / `install.sh --force` —
  reinstall forzato del pacchetto Neuron anche a versione invariata (pattern di
  gray_matter, inoltrato anche al GM installer).

## 6.0.3
- **Path SSOT (Neuron possiede i suoi path)**: nuovo `neuron/paths.py` — fonte
  di verità delle location Neuron (`graphs_dir` delega a `config`, `data_dir`,
  `source_dir`). Gray Matter li SCOPRE via `neuron.paths` invece di hardcodarli.
- `neuron record-paths --source <dir>` + comando `repair` (reinstall pulito
  scope-Neuron): Neuron registra il proprio sorgente per repair/reinstall.
  Entrambi nascosti dal control center dove serve.

## 6.0.1
- Bump di release: la 6.0.0 installata prima del refactor `COMMANDS` in
  `__main__.py` esponeva 0 subcomandi al catalogo del control center (GUI con
  la sezione Neuron vuota). Nessun cambio di codice: serve solo a far
  reinstallare il pacchetto dall'installer, che salta le versioni identiche.

## Unreleased

### Fix da audit OpenCode (2026-07-21)
- `_env.py`: `.env` letto con `utf-8-sig` (BOM di PowerShell 5.1 corrompeva la
  prima chiave). Keep-in-sync con `gray_matter/_env.py` e `gray_matter/cloud.py`.
- `install.ps1`/`install.sh`: nel fallback PyPI, exit solo su successo di
  `gray-matter install` — un install del gateway fallito ora degrada a
  standalone (§6) invece di terminare (fix dell'audit su NeuRAG, specchiato).

### Installer — GM opt-out (consenso informato, DESIGN-CLOUD-MEMORY §6)
- `install.sh`/`install.ps1`: Gray Matter non è più forzato — prompt
  `Install Gray Matter (recommended)? [Y/n]` con il deficit esplicito (senza GM
  si perdono solo bridge cross-store e auto-surface dei vicini). Headless:
  `--no-gm` / `GM_OPTIN=0`. Rifiuto → install STANDALONE (venv proprio,
  `neuron register --client all`). GM non ottenibile (offline) → degrada a
  standalone invece di uscire. Reversibile ri-eseguendo senza `--no-gm`.

## v6.0.0 (2026-07-21)

Prima release pubblica dell'era gateway. Consolida il lavoro 5.5.x–5.6.0 (trust +
refs table, prune dry-run, gateway GM-only, installer unificato). Bump a major per
la prima distribuzione stabile e taggata; nessun cambiamento di comportamento
rispetto a 5.6.0.

## v5.6.0 (2026-07-20)

### Gateway flip
- `gray-matter register --gateway` evicts neuron/neurag from all clients, registers only GM
- Singleton daemon via exclusive bind on :9876 (`SO_EXCLUSIVEADDRUSE`)
- Stdio handshake fixed: `InitializationOptions` now includes capabilities + GM instructions
- GM serves 32 tools via pass-through with real schemas (F12)

### Trust system (B1-B3)
- `Node.trust: float` column (REAL DEFAULT 0) with atomic delta `MAX(0, trust + ?)`
- `confirm(confidence)` tool: boosts trust, propagated in merge/dedup
- Trust integrated into ranking weights

### Refs table (G2)
- New `refs` table (context, keyword, path, project_id, by) with natural PK
- `store_turn` canonical refs + merge on revisited nodes + `files:` line in `pre_turn`

### Project system (G3)
- `project.py`: `.neuron/project.json` marker, relative paths, provenance tracking

### Installer unification
- Canonical install via `install.ps1` / `install.sh` delegating to GM
- `uninstall.sh` simplified
- INSTALL-AI.md (EN) + INSTALL-AI.it.md (IT) added

### Fixes
- F3: `reset` requires `confirm=true` (v5.4.2)
- F4: `prune` now has `dry_run` support
- F5: `dedup` toggle with explicit enable option
- F10: POSIX bashisms fixed in installer scripts
- G1: File refs canonicalized in `store_turn`

### Cleanup
- Removed `MINIMAX-BRAINSTORM.md` and `install-gui.sh`

## v5.5.0 (2026-07-18)

- Optional GM autoregister (opt-out `NEURON_NO_GM`)
- Forgotten `near=` mid-band serendipity selector (flash v2)

## v5.4.2 (2026-07-18)

- Reset requires confirm + dedup explicit enable
- POSIX sh launcher + macOS pipx shortcut
