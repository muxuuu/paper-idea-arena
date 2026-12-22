---
name: paper-idea-arena
description: Blind-rank a research idea against four verified peer-reviewed conference or journal papers using isolated, cross-model judges. Use when evaluating whether an idea is strong or worth pursuing, comparing two or more candidate directions, or testing whether empirical/analytical evidence strengthens a framing ("evaluate this idea", "is this worth doing", "which idea is stronger", "blind rank", "帮我评价这个 Idea", "值得立项吗", "五卡盲评"). Not for prior-art scoop checks, idea generation, or full-paper peer review.
---

# Paper Idea Arena · Sealed Agent-Native 5-Card Blind Ranking

Answer one question honestly: **among four comparable peer-reviewed papers, where does this idea rank, why does it win or lose, and what cheapest test could falsify it?** Supports research investment decisions; never sets an acceptance threshold or estimates acceptance odds. Always output cards and the final report in the **user's language**.

## Architecture: Physical Isolation via One Sealed Command

Never let the Coordinator (who developed the candidate) summarize the 4 peer papers, edit intermediate cards, invent custom rubrics, or hand-carry ballots across CLI steps. Hand **one minimal `spec.json`** directly to [arena.py](scripts/arena.py), which auto-detects locally installed Agent CLIs (`codex`, `claude`, `gemini`, `agy`) — or accepts your own `--reader`, `--equalizer`, `--judges` (including `cmd@<family>/<model>:<command>`) — and executes all 3 stages inside isolated sandboxes:

```bash
S=<path-to-this-skill>/scripts
python3 "$S/arena.py" detect
python3 "$S/arena.py" run spec.json -o work/paper-idea-arena/<run-name> [--reader SPEC] [--equalizer SPEC] [--judges S1,S2,S3] [--verify-refs] [--resume]
```

| Stage | Default Resolution | Sandbox Boundary | Responsibility |
|---|---|---|---|
| **1. Raw-Paper Readers** | 5× auto-detected CLI or `--reader` *(max 3 concurrent)* | `agy`: 1 locked room per source (`read_file(<room>/*)` only + `stream-json` audit); other CLIs: stripped source inlined in zero-tool prompt | Read each raw paper (`.md`/`.txt`, or `.pdf` with `agy`) directly after mechanical header/URL/venue/outcome stripping — zero Coordinator peer rewriting |
| **2. Equalizer & Comparability Gate** | 1× auto-detected CLI or `--equalizer` | Empty room, zero tools (adapter-specific flags + stream audit for `codex`/`agy`) | Receives internal random `C1..C5`; **halts at 0 judge calls** if any card violates shared core constraints (strawman peer), hedges (`TBD`/`either X or Y`), or foils/subsumes peers; otherwise balances length `<= 1.15x` and de-identifies |
| **3. 3 Blind Judges** | 3 distinct detected families or `--judges` *(e.g. `codex,claude,gemini` or `cmd@fam/mod:...`)* | Empty room, zero tools (`claude --tools ""`, `codex` flags + JSONL audit, `agy` deny-all + `stream-json` audit, `gemini --approval-mode plan`, `cmd` custom boundary) | 3-round derangement shuffle (`A..E`), exact [fields.md](references/fields.md) 4-choice rubric; in `results` mode locks all 3 Phase-1 (`idea`) votes before unlocking stateless Phase-2 (`results`) packets |

**Hard rules:** Never run Readers, Equalizer, or Judges on a shared message board / group chat or inside a project directory. Never pass `--ignore-comparability` for formal ranking. Keep `work/paper-idea-arena/` in `.gitignore`.

## Coordinator Workflow (Only 3 Steps)

1. **Commit the candidate & pick 4 verified comparable peers.**
   - Resolve undecided hedging (`TBD`, `use either X or Y`) into one concrete mechanism first.
   - Dispatch one read-only Scout with **public problem + hard constraints only** (never leak unpublished methods). Strongly prefer **current-year newly accepted main-track papers** in the same modality and problem constraints (empirically drives recognition from 3/3 on older classics down to 0/3).
   - Reject preprints, workshops/non-main tracks, retracted articles, and constraint-disqualified peers (e.g., source-replay papers inside a source-free set). Run `python3 "$S/verify_refs.py"` (or pass `--verify-refs` to `arena.py`) and manually confirm any `MANUAL_CHECK` URLs.
   - For `results` mode, have an **independent read-only verifier** (never the dev Coordinator) write the candidate source from raw logs/tables and pass a `VERDICT: PASS` audit log in `candidate_audit`. Mark re-runs against previously seen peers as `"evaluation_role": "dev_retest"`; use unseen recent peers for `"fresh_confirm"`.
2. **Write `spec.json` and invoke `arena.py run`.**
   - Pass the 4 **raw peer paper paths** (e.g., extracted `paper.md`, `pdftotext` `.txt`, or `.pdf` in `results` mode) — never hand-written peer summaries.
   - Choose `design` strictly from the 4 rows in [fields.md](references/fields.md) (`Computational & Engineering Experiments` | `Quantitative Empirical` | `Qualitative & Interpretive` | `Theoretical & Formal`). Custom suffixes are rejected in code.
   - If Stage 2 returns `BLOCKED_INCOMPATIBLE`, replace the flagged peer and re-run. If a judge times out, re-run with `--resume` (skips completed stages and locked ballots).
   - When upgrading an earlier `idea` run to `results`, pass `--locked-story <prior_run/private.json>` so Phase-1 stories stay frozen verbatim.
3. **Unblind & deliver in Rank-First Report Format.**
   - **Headline:** Rank (`place/5`), round ranks, mean, panel diversity & isolation (e.g. `full-cross-model` / `partial-cross-model` / `single-model` / `undisclosed` + actual per-CLI isolation level), Kendall's W, and recognition warning banner if `elimination_risk` is true (`>=3` cards in one round or `>=2` rounds flagged). In `results` mode, lead with `+Evidence`, then `Idea-only`. Keep contaminated ballots intact.
   - **Decisive Margins & Evidence Shift:** Cite anonymized card points and original ballots; separate idea merit, evidence maturity, and mechanism support; list flipped head-to-head pairs.
   - **Strongest Objection & Cheapest Falsification Test:** Classify disagreements (fact vs assumption vs preference) and prescribe one cheapest experiment whose result would change the investment decision.
   - **Verified Peers & Limitations:** List all 4 peers with official proof URLs, years, comparability notes, and honest limits (`idea` mode favors unimplemented pitches; 4 peers are a selective anchor).

## `spec.json` Contract & Offline Utilities

```json
{
  "mode": "idea",
  "design": "Computational & Engineering Experiments",
  "language": "Chinese",
  "venue_type": "conference",
  "evaluation_role": "fresh_confirm",
  "venues": ["ICML", "NeurIPS", "KDD", "CVPR"],
  "extra_banned": ["OptionalModelOrDatasetCodes"],
  "agents": {
    "reader": "claude",
    "equalizer": "codex",
    "judges": ["codex", "claude", "gemini"]
  },
  "candidate": {
    "title": "Candidate Internal Title",
    "aliases": ["CandName"],
    "source": "/abs/path/to/candidate_source.md"
  },
  "peers": [
    {
      "title": "Exact Published Paper Title",
      "aliases": ["MethodAcronym"],
      "venue": "ICML",
      "year": 2026,
      "proof": "https://official.proceedings.url/...",
      "match": "Same modality & constraint rationale",
      "source": "/abs/path/to/raw_paper.md"
    }
  ]
}
```

- `"agents"` is optional (precedence: CLI flags `--reader`/`--equalizer`/`--judges` > `spec.agents` > `PATH` auto-detect). Each spec accepts `claude[:<model>]`, `codex[:<model>]`, `gemini[:<model>]`, `agy[:<model>]`, or `cmd[@<family>[/<model>]]:<command>`.
- Direct `.pdf` reading requires an `agy` reader; with other CLIs, pass `.md`/`.txt` (e.g., via `pdftotext`).
- In `results` + `fresh_confirm`, include `"candidate_audit": {"verdict": "PASS", "source_author": "independent-verifier", "audit_logs": ["outputs/AUDIT.log"]}` (every log must end in standalone `VERDICT: PASS`; `FAIL` blocks entry).
- **Offline jury utilities (`$S/jury.py`)**: `report <run>` (unblind & replay `tally.json`), `shared-check <deckA> <deckB>` (verify shared-reference multi-candidate decks), and `prepare`/`prompt`/`vote` for manual fallback when local Agent CLIs are unavailable.
- **Standalone ref verifier (`$S/verify_refs.py`)**: `python3 "$S/verify_refs.py" --url <URL> --title <T> --venue <V> --year <Y>` (exit `0` PASS, `1` `MANUAL_CHECK`, `2` hard FAIL).
