<div align="center">

<img src="assets/logo.svg" alt="Paper Idea Arena — 5-Card Blind Ranking for Research Ideas" width="800">

<br>

[![Quick Start](https://img.shields.io/badge/Quick_Start-2_Steps-3D5A80?style=flat-square)](#install--use)
[![Cross-Model Jury](https://img.shields.io/badge/Blind_Jury-Cross--Model_3_Families-2A9D8F?style=flat-square)](#cross-model-judging--workflow)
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
- **Anti-leakage, source parity & anti-bias**: equalizes all 5 raw inputs (recovering peer PDF figures/appendices so dropped charts never become false "unreported" penalties, removing candidate halo labels, and putting sharpest baseline losses/ties first in `limits`), strips titles/brands/venues/hedging, checks symmetry via an isolated Blind Red-Team Gate, and enforces tight length balance (`max <= 1.15x min`) in an anti-misread card budget (~280–350 Chinese chars / ~180–230 English words for idea; ~500–620 Chinese chars / ~300–380 English words for evidence).

## When to use it

<p align="center">
  <img src="assets/two-stages.svg" alt="Two Stages: Before Experiments & After Results, plus Multi-Idea Comparison" width="920">
</p>

- **Before experiments (`idea` mode)**: rank the core framing alone to decide whether an idea is worth months of work.
- **After results (`results` mode)**: all 3 judges lock their idea-only ranks before Phase-2 evidence cards unlock (supporting both stateful sessions and stateless cross-model handoff with Phase-1 identity notes stripped) — cleanly separating idea strength from empirical or analytical gaps.
- **Comparing 2+ own ideas**: test competing routes against the exact same 4 verified peers and matched conditions (`jury.py shared-check`), or run independent arenas across different subfields with explicit non-comparability notes.

## Cross-model judging & workflow

A run splits work by isolation and cost, defaulting to **Strict (`1+10`)** with an optional **Light (`1+5`)** tier when host concurrency is limited or screening 3+ ideas:

| Role | Strict / Light | Suggested Tier | Responsibility & Isolation |
|---|---:|---|---|
| **Coordinator** | 1 / 1 | Frontier | Commits undecided candidate framing, verifies 4 official publication URLs, holds `private.json`, writes final report |
| **Scout** | 1 / 1 | Lightweight | Searches comparable peers using public problem descriptors only; never evaluates winners |
| **Card Makers** | 5 / 0 | Lightweight (parallel) | Reads 1 stripped source each; zero tools, zero history, never on a shared board (Coordinator drafts in Light tier) |
| **Blind Editor** | 1 / 1 | Frontier (**mandatory**) | Receives shuffled drafts without sources; unifies tone, mechanism abstraction, 7-slot evidence layout, and length (`<= 1.15x`); never ranks |
| **Blind Red-Team Gate** | 1 / 0 | Frontier (Strict tier) | Audits edited `D1..D5` for symmetric weakness exposure, zero halo bias, and figure-vs-unreported fairness; never ranks |
| **Blind Judges** | 3 / 3 | **3 distinct model families** (preferred) | Fresh isolated context per round, never on a shared board; ranks shuffled `A–E` packets and declares real isolation level |

### How cross-model blind judging works (zero config required)

1. **Built-in Multi-CLI Bridge (`scripts/judge_bridge.py`)**: detects locally installed CLIs (`codex`, `claude`, `gemini`, `agy`) and dispatches 3 distinct model families in parallel inside fresh empty temporary directories with sanitized `PWD` and adapter-specific restrictions (`claude --tools ""` tool-disabled, `codex --sandbox read-only` sandboxed, `gemini --approval-mode plan` / `agy --sandbox` prompt+workdir isolated). Also accepts custom command hooks (`cmd@<family>/<model>:<command>`) for Ollama, OpenRouter wrappers, or personal remote runners, declaring each judge's true `isolation` boundary in the tally.
2. **Graceful fallback & honest disclosure**: if your machine only has one Agent host, it runs 3 isolated shuffled rounds on the active model — or exports ready-to-paste prompts via `jury.py prompt` (and manual shuffled drafts for the Blind Editor if your host lacks subagents). Every report headline explicitly states `Full cross-model` vs `Partial cross-model` vs `Single-model × 3`, actual isolation levels, Kendall's W agreement, and per-round / cross-round recognition-risk alerts.

## What you get

Each report puts relative rank, panel diversity, head-to-head record, evidence shift, and next verification step in one place (computed directly from the 6 simulated ballots in the diagram above):

```text
Overall (+Evidence): #2 / 5 · Rounds [3, 2, 2] · Mean 2.33 · Panel: Cross-Model (OpenAI / Anthropic / Google) · Strict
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

- **Pure Python 3.8+ stdlib**: `scripts/jury.py` is 100% offline (shuffling, leak/hedge validation, prompt rendering, ticket locking, tallying, Kendall's W, multi-deck shared-reference checks). Optional helpers `scripts/judge_bridge.py` (multi-CLI & custom command bridge) and `scripts/verify_refs.py` (OpenReview / Crossref / OpenAlex / HTML citation verification) also use zero external packages.
- **Privacy & boundaries**: literature search uses public topic keywords only; judges receive de-identified single-round packets in empty temp folders. Add `work/paper-idea-arena/` to your project `.gitignore` and never commit run directories, `private.json`, raw drafts, or unpublished data. Rankings are relative to the 4 chosen peers and never substitute for prior-art checks, experimental replication, or peer review.
- **Docs & offline tests**: see [SKILL.md](SKILL.md), [dispatch.md](references/dispatch.md), [fields.md](references/fields.md), and [run.md](references/run.md). Run the full offline test suite (no network or model API calls):

```bash
python3 -B -m unittest discover -s scripts
```

## License

MIT
