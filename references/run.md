# Data Contract & CLI Commands

Requires **Python 3.8+ (standard library only, zero external packages)**. Run commands inside your project working directory; set `S` to this skill's `scripts/` directory. Keep `deck.json`, `private.json`, source mappings, and raw ballots strictly coordinator-only, and add `work/paper-idea-arena/` to your project `.gitignore`.

## `deck.json` Schema (UTF-8)

- Top-level keys:
  - `mode`: `"idea"` or `"results"`
  - `venue_type`: `"conference"` (default, main track) or `"journal"` (peer-reviewed article)
  - `venues`: non-empty list of in-scope venue names (dynamically banned from card text)
  - `workflow_tier` *(optional)*: `"strict"` (default, 1+11) or `"light"` (1+5)
  - `extra_banned` *(optional)*: additional sensitive terms (e.g., author surnames, proprietary dataset codes) to ban from cards
  - `cards`: array of exactly **1 `candidate`** + **4 `reference`** objects (any order)
- Required fields on every card:
  - `role`: `"candidate"` or `"reference"`
  - `title`: unique internal title (dynamically banned from card text)
  - `aliases`: array of identity strings to ban (method brands, codenames; may be `[]`, omit generic technical terms)
  - `source`: private source path/citation and field-by-field locators
  - `text`: object with 5 single-line strings (`problem`, `gap`, `insight`, `mechanism`, `why`); in `results` mode, add 3 single-line strings (`setup`, `results`, `limits`)
- Additional required fields on every `reference` card:
  - `venue` (must appear in top-level `venues`), `year` (int), `proof` (unique paper-specific official publication/decision URL), `match` (comparability rationale & key differences), optional `doi`
  - Exactly one verification flag matching `venue_type`: `"verified_main": true` for conferences, or `"verified_published": true` for journals (mutually exclusive).

Example reference card (placeholder URL for schema illustration only):

```json
{
  "role": "reference",
  "title": "Example Internal Title",
  "aliases": ["ExampleMethod"],
  "venue": "ExampleVenue",
  "year": 2025,
  "verified_main": true,
  "proof": "https://example.org/papers/1",
  "source": "Section 1 motivation; Section 3 Eq. 2",
  "match": "Same irregular-sampling forecasting bottleneck under different sensing rates",
  "text": {
    "problem": "Cross-site forecasting relies on irregularly sampled sensor streams.",
    "gap": "Fixed polling schedules confound site identity with arrival intensity.",
    "insight": "Separate periodic polling rhythms from event-triggered observations.",
    "mechanism": "Estimate per-channel periodic intensity and update state from residual arrivals.",
    "why": "When polling regularity is estimable, residual timing isolates genuine burst events."
  }
}
```

## 1. Optional Reference Verification (`$S/verify_refs.py`)

Separately checks URL reachability, positive bibliographic metadata/type, claimed venue and year consistency, and retraction status across OpenReview, Crossref (`updated-by`, `update-to`, `relation`), OpenAlex (`is_retracted`), and Highwire HTML meta tags. Rejects 404s, preprint servers, datasets, workshops/non-main or rejected/withdrawn/bare OpenReview submissions, retracted papers, and major year mismatches. Anti-bot / HTTP 403 pages or metadata-free 200 pages are marked `MANUAL_CHECK` (never bypassed or falsely passed).

```bash
# Verify all references in deck.json (or a non-empty JSON list of reference objects)
python3 "$S/verify_refs.py" deck.json

# Verify a single official proof URL
python3 "$S/verify_refs.py" --url "https://doi.org/10.xxxx/yyyy" --title "Paper Title" --venue "Nature Human Behaviour" --year 2025 --venue-type journal
```

Exit codes: `0` all PASS, `1` one or more `MANUAL_CHECK` (pass `--allow-manual` after manual verification), `2` one or more hard `FAIL` or invalid/empty input.

## 2. Offline Jury Lifecycle (`$S/jury.py`)

Purely offline (zero network, zero model calls). `run/` must be a new directory (created `0o700`). In `results` mode, all three Phase-1 (`idea`) ballots must be locked before Phase-2 (`results`) packets unlock.

```bash
# Validate deck, check leaks/hedging/length balance (max <= 1.15x min), and generate 3 derangement packets
python3 "$S/jury.py" prepare run deck.json

# Optional: verify N candidate decks share identical conditions and verbatim 4 reference cards
python3 "$S/jury.py" shared-check candA/deck.json candB/deck.json

# Render a leak-free prompt for Round n (1..3) — never touches private.json
python3 "$S/jury.py" prompt run 1 idea --profile "<one-line rubric from fields.md>"

# Validate & lock a ballot (write-once; pass judge metadata for cross-model & isolation reporting)
python3 "$S/jury.py" vote run 1 reply-1-idea.json \
  --model gpt-5.4 --family openai --via codex-cli --isolation sandbox_workdir

# After ALL 3 idea ballots lock in results mode, render stateless Phase-2 prompt (omits Phase-1 recognition)
python3 "$S/jury.py" prompt run 1 results --stateless --profile "<same rubric>"
python3 "$S/jury.py" vote run 1 reply-1-results.json \
  --model gpt-5.4 --family openai --via codex-cli --isolation sandbox_workdir

# Unblind and tally once all rounds are locked
python3 "$S/jury.py" report run > tally.json
```

## 3. Optional Cross-Model Multi-CLI Bridge (`$S/judge_bridge.py`)

Runs each round in a fresh empty temporary directory with `PWD`/`OLDPWD` sanitized and UTF-8 I/O, performs preflight checks on all 3 specs and Phase-2 judge consistency **before** invoking any model, refuses to lock on non-zero exit codes, and repairs malformed JSON by returning the judge's own previous reply with format-only fix instructions. Pass API credentials via controlled environment variables rather than inline `cmd:` arguments.

| Adapter | CLI Isolation Flags | Reported `isolation` Level |
|---|---|---|
| `claude` | `--tools "" --strict-mcp-config --disable-slash-commands --no-session-persistence` | `tool_disabled` |
| `codex` | `exec --sandbox read-only --ephemeral --skip-git-repo-check --ignore-rules -C <tmp>` | `sandbox_workdir` |
| `gemini` | `-p "" --approval-mode plan` in empty `<tmp>` | `prompt_and_workdir` |
| `agy` | `--print --disable-slash-commands --sandbox` in empty `<tmp>` (requires `:model` to infer family) | `prompt_and_workdir` |
| `cmd@...` | Runs `shlex.split` command in empty `<tmp>` (`shell=False`); user-trusted boundary | `custom_trusted_boundary` |

```bash
# Inspect locally installed CLIs, families, and isolation levels (offline, no execution)
python3 "$S/judge_bridge.py" detect

# Dry-run to inspect exact commands before executing (custom cmd args are redacted)
python3 "$S/judge_bridge.py" run run idea --auto --dry-run

# Run 3 judges in parallel and automatically validate + lock ballots
python3 "$S/judge_bridge.py" run run idea --judges codex,claude,gemini --profile "<rubric>"

# Resume only unfinished rounds if one judge timed out
python3 "$S/judge_bridge.py" run run idea --judges codex,claude,gemini --resume

# In results mode (after all 3 idea ballots lock), run Phase 2 with the exact same 3 judges
python3 "$S/judge_bridge.py" run run results --judges codex,claude,gemini --profile "<rubric>"

# Mix built-in CLIs with a custom wrapper (explicit family required to count toward diversity)
python3 "$S/judge_bridge.py" run run idea --judges "codex:gpt-5.4,claude:opus,cmd@xai/grok:my-grok-wrapper"
```

## Tally Output (`$S/jury.py report`)

Each phase (`results` then `idea` in `results` mode, or `idea` alone) includes:
- `ranking`: sorted by competition `place`, with `title`, `role`, `ranks`, `labels` (per-round A–E mapping), `mean`, `spread`, `candidate_wins` (for references), and `reasons`
- `panel`: per-round `{round, model, family, via, isolation}`, `distinct_families` (counting only verified non-`unknown`/`custom` families), `unknown_family_rounds`, `isolation_levels`, and `diversity` (`full-cross-model` | `partial-cross-model` | `single-model` | `partial-undisclosed` | `undisclosed`)
- `agreement`: `candidate_spread` and exact `kendall_w` (0.0–1.0)
- `recognition` and `recognition_summary` (`flagged_rounds`, `per_round_counts`, `max_cards_in_round`, `per_card_hits`, `elimination_risk`, `notes`)
- Top-level `workflow` (`mode`, `venue_type`, `workflow_tier`) and, in `results` mode, `mode_shift` (`cards` rank deltas and `flipped_pairs`).
