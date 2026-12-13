<div align="center">

<img src="assets/logo.svg" alt="Paper Idea Arena — 5-Card Blind Ranking for Research Ideas" width="800">

<br>

[![Quick Start](https://img.shields.io/badge/Quick_Start-2_Steps-3D5A80?style=flat-square)](#install--use)
[![Multi-Agent](https://img.shields.io/badge/Multi--Agent-1%2B10_Workflow-2A9D8F?style=flat-square)](#multi-agent-workflow)
[![Any Agent](https://img.shields.io/badge/Agents-Codex_%7C_Claude_Code_%7C_Antigravity_%7C_Any-6D597A?style=flat-square)](#install--use)
[![Python Stdlib](https://img.shields.io/badge/Python-3.8%2B_%C2%B7_Stdlib_Only-2F7D57?style=flat-square&logo=python&logoColor=white)](#notes--self-check)
[![Experimental](https://img.shields.io/badge/Status-Experimental-E07A5F?style=flat-square)](#notes--self-check)

<p>
  <strong>English</strong> · <a href="README_ZH.md">简体中文</a>
</p>

</div>

Ask an AI directly whether your research idea is good, and it will either flatter you or get over-defensive and nitpick edge cases. **Paper Idea Arena** mixes your idea with **4 comparable published papers** into 5 anonymous cards, then hands them to **3 isolated judges** in shuffled orders so you see where it lands, why it wins or loses, and what to verify first.

<p align="center">
  <img src="assets/hero-pipeline.svg" alt="Paper Idea Arena Multi-Agent Pipeline" width="920">
</p>

## Why blind ranking

<p align="center">
  <img src="assets/why-arena.svg" alt="Single-AI Scoring vs Paper Idea Arena" width="920">
</p>

Every reference paper must be verified on an official conference or journal publication page (no preprints or rejects). All five cards share the same 5 fields with brands and venues stripped and length balanced within `<= 1.2x` to keep writing style from skewing the vote.

## When to use it

<p align="center">
  <img src="assets/two-stages.svg" alt="Two Stages: Before Experiments & After Results, plus Two-Idea Mode" width="920">
</p>

Before running experiments, rank the framing alone to decide whether the idea is worth months of effort. Once you have results or analysis data, each judge locks its idea-only rank first and then unlocks the evidence card to re-rank — cleanly separating idea strength from empirical gaps. You can also test two competing ideas against the exact same 4 peer papers.

## Multi-agent workflow

A single-idea run dispatches **10 isolated sub-tasks** beyond the coordinator, assigning lightweight models to retrieval/drafting and frontier models to anonymization and blind judging:

| Role | Count | Suggested Model Tier | Responsibility |
|---|---:|---|---|
| **Coordinator** | 1 | Frontier (e.g. `Astra` / `Opus` / `Neon`) | Verifies all 4 official publication URLs, holds source mappings, audits anonymization, writes the report |
| **Scout** | 1 | Lightweight (e.g. `Hydrogen` / `Sol` / `Sonnet`) | Searches comparable papers by problem and mechanism without judging winners |
| **Card Makers** | 5 | Lightweight parallel (e.g. `Hydrogen` / `Sol` / `Sonnet`) | Reads 1 de-identified source each; no history, no web or file tools |
| **Blind Editor** | 1 | Frontier (e.g. `Astra` / `Opus` / `Neon`) | Unifies tone and length across all five drafts, strips identity leaks, never ranks |
| **Blind Judges** | 3 | Frontier parallel (e.g. `Astra` / `Opus` / `Neon`) | Zero-context, tool-free, mutually isolated; ranks differently shuffled `A–E` cards per round |

Derangement shuffling, leak checks, ticket locking, and tallying run offline in a zero-dependency Python script. Comparing two own ideas reuses the exact same 4 reference papers across two 3-judge juries. If your host lacks model tiering, it uses the active model and discloses that; without isolated sub-sessions, it stops after exporting the 3 blind packets so you can run them in fresh chats manually.

## What you get

Each report puts the rank, head-to-head record, evidence shift, and next check in one place (format example from simulated ballots):

```text
Overall (+Evidence): #2 / 5 · Rounds [3, 2, 2] · Mean 2.33  (Idea Only: [1, 2, 4], Tied #2)

Head-to-Head : vs Paper#2 (0W-3L) · vs Paper#1 (2W-1L) · vs Paper#4 (3W-0L) · vs Paper#3 (3W-0L)
Evidence Shift: Spread narrowed from 3 to 1; Judge 1 dropped it to #3 over a missing ablation
Top Objection : Core assumption holds under low noise and may vanish under distribution shift
Cheapest Test : Run one minimal high-noise control; if gain < 1% over baseline, drop the hypothesis
```

## Install & use

This repo follows the [Agent Skills](https://agentskills.io/specification) spec and works in **Codex, Claude Code, Antigravity, Cursor**, and other compatible hosts. Name the folder containing `SKILL.md` as `paper-idea-arena` (strip branch suffixes from GitHub ZIPs) and copy it into your host's skills directory:

```bash
# Codex CLI (or project-local .agents/skills/)
git clone https://github.com/muxuuu/paper-idea-arena.git ~/.agents/skills/paper-idea-arena

# Claude Code (or project-local .claude/skills/)
git clone https://github.com/muxuuu/paper-idea-arena.git ~/.claude/skills/paper-idea-arena

# Antigravity
git clone https://github.com/muxuuu/paper-idea-arena.git ~/.gemini/skills/paper-idea-arena
```

Start a fresh session and share your idea, target venue, and any existing evidence:

```text
Use paper-idea-arena to blind-rank my idea: dynamically allocating KV-cache budgets per attention head for long-context inference.
Target is ICLR (peer top conferences are fine). No experiments yet — idea mode only.
```

```text
Use paper-idea-arena to compare two candidate ideas (Idea A: ...; Idea B: ...) for NeurIPS and peer main conferences,
using the same 4 comparable papers. If I attach pilot results, run two-stage re-ranking.
```

## Notes & self-check

- **Experimental & limits**: Shuffling, ticket locking, leak checks, and tallying are verified by offline tests, while real cross-disciplinary review validity is not yet systematically benchmarked. Rankings are relative to the 5-card set and do not estimate acceptance odds; three rounds on one model family can still share blind spots or recognize well-known papers (flagged in `recognition`).
- **Privacy**: Literature search uses public topic keywords only, and judges receive de-identified single-round packets. Never commit run directories, private drafts, raw interviews, or source mappings.
- **Docs & offline test**: See [SKILL.md](SKILL.md), [dispatch.md](references/dispatch.md), [fields.md](references/fields.md), and [run.md](references/run.md). Run the offline unit tests locally (no network or API keys):

```bash
python3 -B -m unittest discover -s scripts
```

## License

MIT
