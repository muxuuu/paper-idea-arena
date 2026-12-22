<div align="center">

<img src="assets/logo.svg" alt="Paper Idea Arena — 5-Card Blind Ranking for Research Ideas" width="800">

<br>

[![Quick Start](https://img.shields.io/badge/Quick_Start-2_Steps-3D5A80?style=flat-square)](#install--use)
[![Cross-Model Jury](https://img.shields.io/badge/Blind_Jury-Cross--Model_3_Families-2A9D8F?style=flat-square)](#sealed-agent-native-architecture)
[![Any Agent](https://img.shields.io/badge/Agents-Codex_%7C_Claude_Code_%7C_Antigravity_%7C_Cursor-6D597A?style=flat-square)](#install--use)
[![Python Stdlib](https://img.shields.io/badge/Python-3.8%2B_%C2%B7_Stdlib_Only-2F7D57?style=flat-square&logo=python&logoColor=white)](#notes--self-check)
[![Cross-Disciplinary](https://img.shields.io/badge/Fields-CS_%7C_BioMed_%7C_Social_%7C_Theory-E07A5F?style=flat-square)](#why-blind-ranking)

<p>
  <strong>English</strong> · <a href="README_ZH.md">简体中文</a>
</p>

</div>

Ask a single AI whether your research idea is good, and it will either flatter you or get over-defensive and nitpick edge cases. **Paper Idea Arena** mixes your idea with **4 verified published peer papers** into 5 equalized anonymous cards, then hands them in shuffled orders to **3 isolated blind judges — preferring 3 distinct model families (e.g., GPT, Claude, Gemini)** — so you see where it lands, why it wins or loses, and what cheapest test could falsify it.

<p align="center">
  <img src="assets/hero-pipeline.svg" alt="Paper Idea Arena Multi-Agent Pipeline" width="920">
</p>

## Why blind ranking

<p align="center">
  <img src="assets/why-arena.svg" alt="Single-AI Scoring vs Paper Idea Arena" width="920">
</p>

- **Verified peers across any discipline**: works for conferences and journals across CS/engineering, quantitative empirical studies, qualitative research, and theory. An optional stdlib verifier (`scripts/verify_refs.py`) checks URL reachability, bibliographic type, venue/year consistency, and retraction flags across OpenReview, Crossref, OpenAlex, and publisher meta tags — blocking 404s, preprints, datasets, workshops, and retracted articles, and flagging anti-bot pages for manual review.
- **Anti-leakage, raw-paper parity & comparability gate**: Stage-1 Reader Agents read raw peer papers directly inside locked single-file rooms after mechanical header/URL/venue/outcome stripping (preventing Coordinator summary bias). Stage 2 runs an isolated Equalizer & Comparability Circuit Breaker that halts at 0 judge calls on constraint mismatch (strawman peers), undecided hedging (`TBD` / `either X or Y`), or foil phrasing, enforces `max <= 1.15x min` length balance, preserves numeric literals verbatim in evidence fields, and de-identifies retry errors.

## When to use it

<p align="center">
  <img src="assets/two-stages.svg" alt="Two Stages: Before Experiments & After Results, plus Multi-Idea Comparison" width="920">
</p>

- **Before experiments (`idea` mode)**: rank the core framing alone to decide whether an idea is worth months of work.
- **After results (`results` mode)**: all 3 judges lock their idea-only ranks before Phase-2 evidence cards unlock (supporting both stateful sessions and stateless cross-model handoff with Phase-1 identity notes stripped) — cleanly separating idea strength from empirical or analytical gaps.
- **Comparing 2+ own ideas**: test competing routes against the exact same 4 verified peers and matched conditions (`jury.py shared-check`), or run independent arenas across different subfields with explicit non-comparability notes.

## Sealed Agent-Native Architecture

Instead of handing intermediate drafts back and forth through the Coordinator, you pass one minimal `spec.json` directly to **`scripts/arena.py run`**, which auto-detects locally installed Agent CLIs (`claude`, `codex`, `gemini`, `agy`) — or lets you bring your own models via CLI flags or custom command hooks — and runs all 3 stages with checkpointed `--resume`:

| Stage | How Agents Are Selected | Sandbox Boundary | Responsibility |
|---|---|---|---|
| **1. Raw-Paper Readers** | 5× auto-detected CLI or `--reader` *(max 3 concurrent)* | `agy`: 1 locked room per source (`read_file(<room>/*)` only + `stream-json` audit); other CLIs: stripped text inlined in zero-tool prompt | Read each raw paper (`.md`/`.txt`, or `.pdf` with `agy`) directly after mechanical header/URL/venue/outcome stripping — zero Coordinator peer rewriting |
| **2. Equalizer & Comparability Gate** | 1× auto-detected CLI or `--equalizer` | Empty room, zero tools (`codex`/`agy` stream audit, `claude --tools ""`, `gemini` plan mode, `cmd` custom boundary) | Receives shuffled `C1..C5`; halts at 0 judge calls on strawman/hedging/foil mismatch, otherwise balances length (`<= 1.15x`), preserves evidence numbers, and de-identifies |
| **3. 3 Blind Judges** | 3 distinct detected families or `--judges` *(e.g. `codex,claude,gemini` or `cmd@fam/mod:...`)* | Empty room, zero tools (honest per-CLI isolation declared in tally) | 3-round derangement shuffle (`A–E`) with exact [fields.md](references/fields.md) 4-choice rubric; locks all 3 Phase-1 (`idea`) votes before unlocking stateless Phase-2 (`results`) packets |

### Zero hardcoded models — bring your own CLIs

1. **Auto-detect & custom overrides (`scripts/arena.py`)**: no model IDs are hardcoded. Run `python3 scripts/arena.py detect` to see installed CLIs (`claude`, `codex`, `gemini`, `agy`) and the recommended lineup, or override any role with `--reader`, `--equalizer`, `--judges` (or optional `"agents"` inside `spec.json`):
   ```bash
   python3 scripts/arena.py detect
   python3 scripts/arena.py run spec.json -o work/paper-idea-arena/demo \
     --reader claude --equalizer codex --judges "codex,claude,cmd@xai/grok:my-grok-wrapper"
   ```
   Direct `.pdf` reading uses `agy`'s locked single-file room; other CLIs read mechanically stripped `.md`/`.txt` inlined in a zero-tool prompt (use `pdftotext` when needed). All runs execute inside fresh empty temporary directories (sanitized `PWD`/`OLDPWD`), with `--verify-refs`, `--locked-story`, `--resume`, and early `candidate_audit` (`VERDICT: PASS`) checks in `results` mode.
2. **Offline / manual fallback (`scripts/jury.py`)**: if no supported Agent CLI is installed on your machine, `jury.py` provides 100% offline `prepare`, `prompt`, `vote`, `report`, and `shared-check` commands so you can export ready-to-paste blind packets and tally locked ballots manually. Every report headline discloses panel diversity (`full-cross-model` / `partial-cross-model` / `single-model` / `undisclosed`), actual per-CLI isolation levels, Kendall's W agreement, and recognition-risk alerts.

## What you get

Each report puts relative rank, panel diversity, head-to-head record, evidence shift, and next verification step in one place (computed directly from the 6 simulated ballots in the diagram above):

```text
Overall (+Evidence): #2 / 5 · Rounds [3, 2, 2] · Mean 2.33 · Panel: Cross-Model (OpenAI / Anthropic / Google) · Sealed
Idea Only          : Tied #2 / 5 · Rounds [1, 2, 4] · Mean 2.33 · Spread 3 -> 1 · Kendall's W: 0.644

Head-to-Head : vs Peer#5 (1W-2L) · vs Peer#1 (2W-1L) · vs Peer#4 (2W-1L) · vs Peer#2 (3W-0L)
Evidence Shift: Spread narrowed from 3 to 1; Judge 1 (OpenAI) dropped it to #3 over a missing ablation
Top Objection : Core assumption holds under low noise and may vanish under distribution shift
Cheapest Test : Run one minimal high-noise control; if gain < 1% over baseline, drop the hypothesis
```

## Install & use

This repository is a standard [Agent Skills](https://agentskills.io/specification) package compatible with **Codex, Claude Code, Antigravity, Cursor**, and any spec-compliant host.

**One-command install via [skills.sh](https://skills.sh/) (recommended):**

```bash
npx skills add muxuuu/paper-idea-arena
```

**Or clone manually into your host's skills directory:**

```bash
# Codex CLI (or project-local .agents/skills/)
git clone https://github.com/muxuuu/paper-idea-arena.git ~/.agents/skills/paper-idea-arena

# Claude Code (or project-local .claude/skills/)
git clone https://github.com/muxuuu/paper-idea-arena.git ~/.claude/skills/paper-idea-arena

# Antigravity (App & CLI; CLI also reads ~/.gemini/skills/)
git clone https://github.com/muxuuu/paper-idea-arena.git ~/.gemini/config/skills/paper-idea-arena
```

Open a new session and share your idea, target venue, and any existing evidence (in English, Chinese, or any language — cards and reports follow your language):

```text
Use paper-idea-arena to blind-rank my idea: dynamically allocating KV-cache budgets per attention head for long-context inference.
Target is ICLR and peer main conferences. No experiments yet — idea mode only. Use cross-model judges if available.
```

```text
Use paper-idea-arena to compare two candidate ideas (Idea A: ...; Idea B: ...) for Nature Human Behaviour / comparable empirical journals,
using the same 4 verified published papers. I attached pilot findings — run two-stage re-ranking.
```

## Notes & self-check

- **Pure Python 3.8+ stdlib**: `scripts/arena.py` runs the sealed 3-stage pipeline via local Agent CLIs with stream auditing and `--resume`; `scripts/jury.py` is 100% offline (atomic write-once JSON locking, shuffling, canonical `fields.md` rubric validation, leak/hedge/audit-log checks, prompt rendering, tallying, Kendall's W, multi-deck shared-reference checks); `scripts/verify_refs.py` verifies OpenReview / Crossref / OpenAlex / HTML citation metadata with zero external packages.
- **Privacy & boundaries**: literature search uses public topic keywords only; judges receive de-identified single-round packets in empty temp folders. Add `work/paper-idea-arena/` to your project `.gitignore` and never commit run directories, `private.json`, raw drafts, or unpublished data. Rankings are relative to the 4 chosen peers and never substitute for prior-art checks, experimental replication, or peer review.
- **Docs & offline tests**: see [SKILL.md](SKILL.md) (including the `spec.json` contract) and [fields.md](references/fields.md). Run the full offline test suite (no network or model API calls):

```bash
python3 -B -m unittest discover -s scripts
```

## License

MIT
