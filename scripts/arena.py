#!/usr/bin/env python3
"""Sealed, Agent-Native Paper Idea Arena runner.

Replaces multi-step Coordinator handoffs with a single physically sealed command:
  python3 arena.py run spec.json -o <out_dir> [--resume] [--verify-refs]

Uses locally installed Agent CLIs (`claude`, `codex`, `gemini`, `agy`) or custom
command hooks (`cmd@<family>/<model>:<command>`), with auto-detection (`detect`),
strict isolation and stream auditing where supported, and checkpointed `--resume`.
Pure Python 3.8+ stdlib only.
"""
from __future__ import annotations

import argparse
from collections import Counter
import concurrent.futures
import hashlib
import json
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import jury  # noqa: E402
import verify_refs  # noqa: E402

_SUBMIT_LOCK = threading.Lock()

BUILTIN_FAMILIES = {'claude': 'anthropic', 'codex': 'openai', 'gemini': 'google', 'agy': 'unknown'}
ADAPTER_ISOLATION = {
    'claude': 'tool_disabled',
    'codex': 'sandbox_and_stream_audit',
    'gemini': 'prompt_and_workdir',
    'agy': 'sandbox_and_stream_audit',
    'cmd': 'custom_trusted_boundary',
}
CODEX_SAFE_ITEMS = {'agent_message', 'reasoning', 'error'}
CODEX_EVENTS = {
    'thread.started', 'turn.started', 'turn.completed', 'turn.failed',
    'item.started', 'item.updated', 'item.completed', 'error',
}
AGY_SAFE_STEPS = {'user_input', 'agent_response', 'thought', 'thinking', 'reasoning', 'error_message'}

IDEA_CUTOFF_RE = re.compile(
    r'^(?:#{1,3}\s*)?(?:\d+(?:\.\d+)?\.?\s+)?'
    r'(?:experiments?\b.*|experimental\b.*|evaluation\b.*|empirical\b.*|'
    r'results?\b.*|references\b.*|acknowledg(?:e)?ments?\b.*)$',
    re.I,
)
URL_ARXIV_RE = re.compile(
    r'https?://\S+|arXiv:\d{4}\.\d{4,5}(?:v\d+)?(?:\s*\[[^\]]+\])?|doi\s*:\s*10\.\S+',
    re.I,
)
NUM_TOKEN_RE = re.compile(r'[+-]?\d+(?:\.\d+)?%?')


def _extract_num_tokens(text: str) -> list[str]:
    normed = text.replace('\u2212', '-').replace('\u2013', '-').replace('\uff05', '%')
    return sorted(NUM_TOKEN_RE.findall(normed))


def _is_relative_to(path: Path, root: Path) -> bool:
    """Python 3.8+ compatible replacement for Path.is_relative_to()."""
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


class ToolViolationError(RuntimeError):
    """Raised when an isolated Agent invokes a disallowed tool or escapes its sandbox."""


def infer_family(backend: str, model: str | None = None) -> str:
    if model:
        low = model.lower()
        if any(k in low for k in ('claude', 'opus', 'sonnet', 'haiku')):
            return 'anthropic'
        if any(k in low for k in ('gpt', 'o1', 'o3', 'o4', 'codex')):
            return 'openai'
        if any(k in low for k in ('gemini', 'gemma')):
            return 'google'
        if 'grok' in low:
            return 'xai'
        if 'deepseek' in low:
            return 'deepseek'
        if any(k in low for k in ('llama', 'qwen', 'mistral')):
            return 'open-weights'
    return BUILTIN_FAMILIES.get(backend, 'unknown')


def parse_spec(spec: str) -> dict:
    raw = spec.strip()
    if not raw:
        raise ValueError('empty agent spec')
    if raw.startswith('cmd:') or raw.startswith('cmd@'):
        head, sep, cmd_str = raw.partition(':')
        if not sep or not cmd_str.strip():
            raise ValueError('invalid custom command spec')
        family, model = 'unknown', 'unknown'
        if head.startswith('cmd@'):
            meta = head[4:].strip()
            if '/' in meta:
                family, model = (x.strip() for x in meta.split('/', 1))
            elif meta:
                family = meta
        argv = shlex.split(cmd_str)
        if not argv:
            raise ValueError('empty custom command')
        nf = (family or 'unknown').lower()
        return {
            'backend': 'cmd', 'argv': argv, 'model': model or 'unknown', 'explicit_model': None,
            'family': 'unknown' if nf in jury.NON_FAMILIES else nf,
            'via': 'custom-cmd', 'isolation': ADAPTER_ISOLATION['cmd'],
        }
    backend, sep, model = raw.partition(':')
    backend = backend.strip().lower()
    model = model.strip() if sep else None
    if backend not in BUILTIN_FAMILIES:
        raise ValueError(f'unknown backend "{backend}"; use claude, codex, gemini, agy, or cmd:...')
    return {
        'backend': backend, 'argv': None, 'model': model or f'{backend}-default',
        'explicit_model': model or None, 'family': infer_family(backend, model),
        'via': f'{backend}-cli', 'isolation': ADAPTER_ISOLATION[backend],
    }


def detect_clis(which=shutil.which) -> dict:
    """Detect installed built-in CLIs on PATH without invoking them."""
    found = {}
    for name in ('claude', 'codex', 'gemini', 'agy'):
        path = which(name)
        if path:
            found[name] = {
                'path': path,
                'family': BUILTIN_FAMILIES[name],
                'isolation': ADAPTER_ISOLATION[name],
            }

    by_family = {}
    for name in ('codex', 'claude', 'gemini'):
        if name in found and BUILTIN_FAMILIES[name] not in by_family:
            by_family[BUILTIN_FAMILIES[name]] = name

    distinct_clis = list(by_family.values())
    recommended_judges = []
    if distinct_clis:
        for i in range(3):
            recommended_judges.append(distinct_clis[i % len(distinct_clis)])
    elif 'agy' in found:
        recommended_judges = ['agy', 'agy', 'agy']

    fam_count = len(by_family)
    if fam_count >= 3:
        diversity = 'full-cross-model'
    elif fam_count == 2:
        diversity = 'partial-cross-model'
    elif fam_count == 1:
        diversity = 'single-model'
    elif 'agy' in found:
        diversity = 'undisclosed'
    else:
        diversity = 'none'

    ordered_all = [n for n in ('codex', 'claude', 'gemini', 'agy') if n in found]
    recommended_reader = 'agy' if 'agy' in found else (ordered_all[0] if ordered_all else None)
    recommended_equalizer = ordered_all[0] if ordered_all else None
    return {
        'found': found,
        'distinct_families': fam_count,
        'families': list(by_family),
        'diversity': diversity,
        'recommended_reader': recommended_reader,
        'recommended_equalizer': recommended_equalizer,
        'recommended_judges': recommended_judges,
    }


def resolve_agents(
    spec: dict | None = None,
    *,
    reader: str | None = None,
    equalizer: str | None = None,
    judges: list[str] | tuple[str, ...] | None = None,
    which=shutil.which,
) -> tuple[str, str, tuple[str, str, str]]:
    """Resolve reader, equalizer, and 3 judges: CLI flags > spec['agents'] > PATH auto-detect."""
    cfg = (spec.get('agents') or {}) if isinstance(spec, dict) else {}
    if cfg and not isinstance(cfg, dict):
        raise ValueError('spec.agents must be an object')
    raw_reader = reader if reader is not None else cfg.get('reader')
    raw_eq = equalizer if equalizer is not None else cfg.get('equalizer')
    raw_judges = judges if judges is not None else cfg.get('judges')

    det = None
    if not raw_reader or not raw_eq or not raw_judges:
        det = detect_clis(which=which)
        if not det['found']:
            raise ValueError(
                'no local agent CLI (claude, codex, gemini, agy) found on PATH; '
                'pass --reader/--equalizer/--judges (including cmd@family/model:...) '
                'or use scripts/jury.py for manual fallback'
            )

    r_spec = str(raw_reader or det['recommended_reader']).strip()
    e_spec = str(raw_eq or det['recommended_equalizer']).strip()
    if raw_judges is None:
        j_list = list(det['recommended_judges'])
    elif isinstance(raw_judges, str):
        j_list = [x.strip() for x in raw_judges.split(',') if x.strip()]
    else:
        j_list = [str(x).strip() for x in raw_judges if str(x).strip()]
    if len(j_list) != 3:
        raise ValueError('need exactly 3 judge specs (comma-separated via --judges or list in spec.agents.judges)')
    # Validate syntax eagerly before spending any Agent calls.
    parse_spec(r_spec)
    parse_spec(e_spec)
    for js in j_list:
        parse_spec(js)
    return r_spec, e_spec, (j_list[0], j_list[1], j_list[2])


def _judge_meta(parsed: dict) -> dict:
    return {k: parsed[k] for k in ('model', 'family', 'via', 'isolation')}


def _agy_settings(allowed_read_dir: Path | None = None) -> str:
    allow = [f'read_file({allowed_read_dir.resolve()}/*)'] if allowed_read_dir else []
    deny = ['command(*)', 'write_file(*)', 'read_url(*)', 'execute_url(*)', 'download_url(*)', 'search_web(*)', 'mcp(*)']
    if not allowed_read_dir:
        deny.append('read_file(*)')
    return json.dumps(
        {'allowNonWorkspaceAccess': False, 'toolPermission': 'request-review', 'permissions': {'allow': allow, 'ask': [], 'deny': deny}},
        separators=(',', ':'),
    )


def build_command(
    parsed: dict, workdir: Path, out_file: Path, prompt: str | None = None, *, allow_read_in_workdir: bool = False
) -> tuple[list[str], bool]:
    backend, model = parsed['backend'], parsed.get('explicit_model')
    if backend == 'claude':
        cmd = ['claude', '-p', '--tools', '', '--strict-mcp-config', '--disable-slash-commands', '--no-session-persistence', '--output-format', 'text']
        if model:
            cmd.extend(['--model', model])
        return cmd, False
    if backend == 'codex':
        jury.require(not allow_read_in_workdir, 'codex adapter is strictly zero-tool')
        cmd = [
            'codex', 'exec',
            '--sandbox', 'read-only', '--ephemeral', '--skip-git-repo-check', '--ignore-rules', '--no-subagents',
            '--disable', 'shell_tool', '--disable', 'unified_exec', '--disable', 'plugins', '--disable', 'hooks',
            '-c', 'web_search="disabled"', '-c', 'mcp_servers={}', '--json',
            '-C', str(workdir), '-o', str(out_file),
        ]
        if model:
            cmd.extend(['-m', model])
        cmd.append('-')
        return cmd, True
    if backend == 'gemini':
        cmd = ['gemini', '-p', '', '--approval-mode', 'plan', '--output-format', 'text']
        if model:
            cmd.extend(['-m', model])
        return cmd, False
    if backend == 'agy':
        settings = _agy_settings(workdir if allow_read_in_workdir else None)
        cmd = ['agy', '--disable-slash-commands', '--sandbox', '--settings', settings, '--output-format', 'stream-json']
        if model:
            cmd.extend(['--model', model])
        cmd.append(f'--print={prompt if prompt is not None else "<prompt>"}')
        return cmd, False
    if backend == 'cmd':
        return list(parsed['argv']), False
    raise ValueError(f'unsupported backend: {backend}')


def _clean_env(workdir: Path) -> dict:
    env = dict(os.environ)
    env['PWD'] = str(workdir)
    env.pop('OLDPWD', None)
    return env


def _default_runner(cmd: list[str], prompt: str, cwd: Path, timeout: int) -> tuple[int, str, str]:
    uses_argv_prompt = any(a.startswith('--print=') for a in cmd)
    kwargs = {
        'text': True, 'encoding': 'utf-8', 'errors': 'replace', 'capture_output': True,
        'cwd': str(cwd), 'env': _clean_env(cwd), 'timeout': timeout, 'check': False,
    }
    kwargs['stdin' if uses_argv_prompt else 'input'] = subprocess.DEVNULL if uses_argv_prompt else prompt
    try:
        proc = subprocess.run(cmd, **kwargs)
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode('utf-8', errors='replace') if isinstance(exc.stdout, bytes) else (exc.stdout or '')
        return 124, out, f'timed out after {timeout}s'
    except OSError as exc:
        return 127, '', f'launch error: {exc.__class__.__name__}'


_REAL_DEFAULT_RUNNER = _default_runner


def _audit_codex_stream(raw_text: str, event_stream: str | None = None, *, strict_stream: bool = False) -> str:
    stream = event_stream if event_stream is not None else raw_text
    lines = [ln.strip() for ln in (stream or '').splitlines() if ln.strip()]
    events, non_event_lines = [], 0
    for ln in lines:
        if not ln.startswith('{'):
            non_event_lines += 1
            continue
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError:
            non_event_lines += 1
            continue
        if isinstance(obj, dict) and obj.get('type') in CODEX_EVENTS:
            events.append(obj)
        else:
            non_event_lines += 1

    # Always audit EVERY parsed Codex event line even if stray non-JSON lines appeared.
    tool_calls, final_answer, last_msg = [], None, None
    for ev in events:
        etype = ev.get('type')
        if etype in ('item.started', 'item.updated', 'item.completed'):
            item = ev.get('item')
            if not isinstance(item, dict):
                continue
            itype = item.get('type')
            if itype not in CODEX_SAFE_ITEMS:
                tool_calls.append(str(item.get('tool') or itype or 'unknown_tool'))
            elif etype == 'item.completed' and itype == 'agent_message' and isinstance(item.get('text'), str):
                last_msg = item['text']
                if item.get('phase') == 'final_answer':
                    final_answer = item['text']
    if tool_calls:
        raise ToolViolationError(f'tool-free isolation violated: invoked {", ".join(sorted(set(tool_calls)))}')
    if strict_stream and (not events or non_event_lines > 0):
        raise ToolViolationError('un-auditable codex event stream (expected pure --json JSONL events)')
    if not events:
        return raw_text
    if not (raw_text or '').strip() or raw_text == stream:
        return final_answer if final_answer is not None else (last_msg if last_msg is not None else raw_text)
    return raw_text


def unwrap_output(
    parsed: dict,
    raw_text: str,
    event_stream: str | None = None,
    *,
    allowed_read_dir: Path | None = None,
    tool_log: list | None = None,
    strict_stream: bool = False,
) -> str:
    """Unwrap structured Agent CLI output and enforce strict tool/sandbox boundaries."""
    backend = parsed.get('backend')
    if backend == 'codex':
        return _audit_codex_stream(raw_text, event_stream=event_stream, strict_stream=strict_stream)
    if backend != 'agy':
        return raw_text
    lines = [ln.strip() for ln in (raw_text or '').splitlines() if ln.strip()]
    events, non_event_lines = [], 0
    for ln in lines:
        if not ln.startswith('{'):
            non_event_lines += 1
            continue
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError:
            non_event_lines += 1
            continue
        if isinstance(obj, dict) and 'event' in obj:
            events.append(obj)
        else:
            non_event_lines += 1

    allowed_root = allowed_read_dir.resolve() if allowed_read_dir else None
    tool_calls, deltas, final_resp, failed_status = [], [], None, None
    for ev in events:
        etype = ev.get('event')
        if etype == 'step_update':
            su = ev.get('step_update')
            if not isinstance(su, dict):
                continue
            st = su.get('step_type')
            tname = su.get('tool_name')
            is_tool = bool(tname) or bool(su.get('tool_info')) or (st is not None and st not in AGY_SAFE_STEPS)
            if is_tool:
                params = (su.get('tool_info') or {}).get('parameters') or {}
                path_arg = params.get('Path') or params.get('path') or ''
                if allowed_root and tname == 'read_file' and path_arg:
                    resolved = Path(path_arg).resolve()
                    if not _is_relative_to(resolved, allowed_root):
                        tool_calls.append(f'read_file_escape({path_arg})')
                    elif tool_log is not None and su.get('state') == 'DONE':
                        tool_log.append({'tool': 'read_file', 'file': resolved.name})
                else:
                    tool_calls.append(str(tname or st or 'unknown_tool'))
            elif st == 'agent_response' and isinstance(su.get('text_delta'), str):
                deltas.append(su['text_delta'])
        elif etype == 'result':
            res = ev.get('result')
            if isinstance(res, dict):
                if res.get('status') and res.get('status') != 'SUCCESS':
                    failed_status = res.get('status')
                if isinstance(res.get('response'), str):
                    final_resp = res['response']
    # Always report tool violations BEFORE non-SUCCESS result errors so violations are never masked.
    if tool_calls:
        raise ToolViolationError(f'tool-free isolation violated: invoked {", ".join(sorted(set(tool_calls)))}')
    if strict_stream and (not events or non_event_lines > 0):
        raise ToolViolationError('un-auditable agy event stream (expected pure stream-json events)')
    if failed_status:
        raise RuntimeError(f'agy result status={failed_status}')
    if not events:
        return raw_text
    return final_resp if final_resp is not None else (''.join(deltas) if deltas else raw_text)


def extract_json(text: str, required_keys: set[str] | None = None, *, ticket: str | None = None, phase: str | None = None) -> dict:
    decoder = json.JSONDecoder()
    objs, seen = [], set()
    for idx, ch in enumerate(text):
        if ch == '{':
            try:
                obj, _ = decoder.raw_decode(text, idx)
                if isinstance(obj, dict):
                    key = json.dumps(obj, sort_keys=True, ensure_ascii=False)
                    if key not in seen:
                        seen.add(key)
                        objs.append(obj)
            except json.JSONDecodeError:
                continue
    if not objs:
        raise ValueError('no valid JSON object found in output')
    if ticket is not None or phase is not None:
        matched = [
            o for o in objs
            if (ticket is None or o.get('ticket') == ticket) and (phase is None or o.get('phase') == phase)
        ]
        if not matched:
            raise ValueError('no JSON ballot matching current ticket and phase')
        if len(matched) > 1:
            raise ValueError('ambiguous output: multiple distinct ballots matched current ticket/phase')
        return matched[0]
    if required_keys:
        matched = [o for o in objs if required_keys.issubset(o)]
        if not matched:
            raise ValueError(f'no JSON object containing {sorted(required_keys)} found')
        return matched[-1]
    return objs[-1]


def _invoke_agent(
    parsed: dict, prompt: str, workdir: Path, timeout: int, runner, *, allow_read_in_workdir: bool = False, tool_log: list | None = None, transient_retries: int = 1
) -> str:
    out_file = workdir / '.agent_last.txt'
    cmd, uses_out = build_command(parsed, workdir, out_file, prompt=prompt, allow_read_in_workdir=allow_read_in_workdir)
    last_err = ''
    strict = getattr(runner, '_strict_stream', runner is _REAL_DEFAULT_RUNNER)
    for attempt in range(transient_retries + 1):
        rc, stdout, _ = runner(cmd, prompt, workdir, timeout)
        if rc == 0:
            raw_text = out_file.read_text(encoding='utf-8', errors='replace') if uses_out and out_file.exists() else ''
            if not raw_text.strip():
                raw_text = stdout
            return unwrap_output(
                parsed, raw_text, event_stream=stdout,
                allowed_read_dir=(workdir if allow_read_in_workdir else None),
                tool_log=tool_log, strict_stream=strict,
            )
        # Even on non-zero exit, audit stdout first so tool violations are never masked or retried!
        if stdout and stdout.strip():
            unwrap_output(
                parsed, stdout, event_stream=stdout,
                allowed_read_dir=(workdir if allow_read_in_workdir else None),
                tool_log=tool_log, strict_stream=False,
            )
        reason = 'timeout' if rc == 124 else f'non-zero exit code {rc}'
        last_err = f'execution error ({reason})'
        if attempt < transient_retries and rc != 124:
            time.sleep(2)
        else:
            break
    raise RuntimeError(last_err)


def run_panel(
    run_dir: Path,
    phase: str,
    specs: list[str] | tuple[str, ...],
    field_profile: str = '',
    timeout: int = 420,
    retries: int = 1,
    submit: bool = True,
    resume: bool = False,
    allow_unknown: bool = False,
    runner=_default_runner,
) -> dict:
    """Dispatch 3 isolated blind judges in parallel."""
    run_dir = Path(run_dir)
    if len(specs) != 3:
        raise ValueError('need exactly 3 judge specs')
    canonical_profile = jury.resolve_profile(field_profile)
    parsed_list = [parse_spec(s) for s in specs]

    if phase == 'results':
        jury.ensure_phase2_packets(run_dir)
    # Preflight all 3 rounds BEFORE launching any worker thread.
    states = []
    for n, parsed in enumerate(parsed_list, 1):
        vf = run_dir / f'{n}-{phase}.vote.json'
        if vf.exists():
            if resume:
                jury.check_vote(run_dir, n, phase, jury.read(vf))
                states.append('skip')
                continue
            raise ValueError(f'round {n} ({phase}) is already locked; pass --resume to skip')
        if (run_dir / f'reply-{n}-{phase}.json').exists():
            raise ValueError(f'round {n} reply file already exists')
        if phase == 'results':
            jury.verify_phase2_judge(run_dir, n, _judge_meta(parsed))
        elif not (run_dir / f'{n}-idea.json').exists():
            raise FileNotFoundError(f'missing packet {n}-idea.json')
        states.append('run')

    def _one(n: int, parsed: dict) -> dict:
        meta = _judge_meta(parsed)
        pkt = jury.read(run_dir / f'{n}-{phase}.json')
        prompt = jury.build_judge_prompt(run_dir, n, phase, field_profile=canonical_profile, stateless=(phase == 'results'))
        active_prompt, last_err = prompt, None
        for attempt in range(retries + 1):
            with tempfile.TemporaryDirectory(prefix=f'arena-r{n}-') as td:
                try:
                    raw = _invoke_agent(parsed, active_prompt, Path(td), timeout, runner, transient_retries=0)
                except ToolViolationError as exc:
                    raise RuntimeError(f'round {n} ({parsed["via"]}, family={parsed["family"]}) failed: {exc}') from exc
                except RuntimeError as exc:
                    last_err = str(exc)
                    if 'timeout' in last_err:
                        break
                    continue
            try:
                ballot = extract_json(raw, ticket=pkt['ticket'], phase=phase)
                jury.check_vote(run_dir, n, phase, ballot)
            except (KeyError, TypeError, ValueError) as exc:
                last_err = f'format error ({exc})'
                active_prompt = (
                    f'{prompt}\n\nFORMAT REPAIR ONLY (attempt {attempt + 2}): Previous reply failed '
                    f'schema validation ({exc}). Preserve your ranking/reasons and fix ONLY the JSON.\n'
                    f'Previous reply:\n{raw.strip()[:4000]}\n'
                )
                continue
            reply_path = run_dir / f'reply-{n}-{phase}.json'
            with _SUBMIT_LOCK:
                if submit:
                    # Commit ballot atomically FIRST so an interruption never leaves an orphan reply blocking --resume.
                    jury.submit(run_dir, n, ballot, judge=meta, allow_unknown=allow_unknown)
                reply_path.write_text(json.dumps(ballot, indent=2, ensure_ascii=False), encoding='utf-8')
            return {'round': n, 'phase': phase, 'status': 'ok', 'attempts': attempt + 1, 'judge': meta}
        raise RuntimeError(f'round {n} ({parsed["via"]}, family={parsed["family"]}) failed: {last_err}')

    results, errors = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futs = {}
        for n, (st, parsed) in enumerate(zip(states, parsed_list), 1):
            if st == 'skip':
                results.append({'round': n, 'phase': phase, 'status': 'skipped_already_locked', 'judge': _judge_meta(parsed)})
            else:
                futs[pool.submit(_one, n, parsed)] = n
        for fut in concurrent.futures.as_completed(futs):
            n = futs[fut]
            try:
                results.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                errors.append({'round': n, 'error': str(exc)})
    results.sort(key=lambda r: r['round'])
    errors.sort(key=lambda e: e['round'])
    return {
        'phase': phase, 'ok': len(errors) == 0, 'rounds': results, 'errors': errors,
        'distinct_families': sorted({r['judge']['family'] for r in results if r['judge']['family'] not in jury.NON_FAMILIES}),
    }


def stage_source_file(src_path: Path, room: Path, mode: str, banned_terms: list[str]) -> str:
    """Stage one raw source inside its locked room with mechanical de-identification."""
    src = Path(src_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f'missing source file: {src}')
    if src.suffix.lower() == '.pdf':
        jury.require(mode == 'results', 'PDF direct reading is for results mode; use stripped text/md in idea mode')
        dest = room / 'source.pdf'
        shutil.copy2(src, dest)
        return dest.name
    raw = src.read_text(encoding='utf-8', errors='replace')
    if raw.startswith('---'):
        parts = raw.split('---', 2)
        if len(parts) == 3:
            raw = parts[2]
    lines = raw.splitlines()
    start_idx = None
    # In idea mode, prefer starting at Introduction/Problem Context to skip BOTH author header AND abstract outcomes.
    intro_re = re.compile(r'^\s*(?:#{1,3}\s*)?(?:1\.?\s+introduction|introduction|##\s*problem\s+context)\b', re.I)
    abs_re = re.compile(r'^\s*(?:#{1,3}\s*)?abstract\b', re.I)
    if mode == 'idea':
        for i, ln in enumerate(lines[:220]):
            if intro_re.match(ln):
                start_idx = i
                break
    if start_idx is None:
        for i, ln in enumerate(lines[:140]):
            if abs_re.match(ln) or intro_re.match(ln):
                start_idx = i
                break
    in_abstract = start_idx is not None and bool(abs_re.match(lines[start_idx]))
    fallback_header = start_idx is None
    if fallback_header:
        start_idx = 0
    header_meta_re = re.compile(
        r'@|\b(?:university|institute|laboratory|department|school\s+of|college\s+of|correspondence|arxiv|orcid)\b|'
        r'^\s*(?:\*|†|‡)',
        re.I,
    )
    kept = []
    for rel_i, ln in enumerate(lines[start_idx:]):
        stripped = ln.strip()
        if mode == 'idea' and IDEA_CUTOFF_RE.match(stripped):
            break
        if fallback_header and rel_i < 40 and (not stripped or header_meta_re.search(stripped)):
            continue
        if in_abstract and intro_re.match(ln):
            in_abstract = False
        if re.search(r'(?:proceedings\s+of|published\s+as\s+a\s+conference|cvpr\s+paper|acm\s+reference|copyrights?\s+for)', stripped, re.I):
            continue
        cleaned = URL_ARXIV_RE.sub('[REDACTED_URL]', ln)
        if mode == 'idea' and in_abstract:
            # Drop outcome-bearing sentences from Abstract when falling back to Abstract without Introduction.
            parts = re.split(r'(?<=[.!?。！？])\s+', cleaned)
            cleaned = ' '.join(p for p in parts if not jury.OUTCOME.search(p))
            if not cleaned.strip():
                continue
        kept.append(cleaned)
    body = '\n'.join(kept).strip()
    for term in sorted({t.strip() for t in banned_terms if t and len(t.strip()) >= 3}, key=len, reverse=True):
        if re.search(r'[\u4e00-\u9fff]', term):
            body = body.replace(term, '[REDACTED]')
        else:
            body = re.sub(r'(?<![A-Za-z0-9])' + re.escape(term) + r'(?![A-Za-z0-9])', '[REDACTED]', body, flags=re.I)
    cap = 28000 if mode == 'idea' else 80000
    if len(body) > cap:
        body = body[:cap] + '\n\n[Truncated]\n'
    dest = room / 'source.md'
    dest.write_text('# De-identified Source\n\n' + body + '\n', encoding='utf-8')
    return dest.name


def _stage1_read_one(idx: int, item: dict, mode: str, language: str, rubric: str, banned: list[str], reader_parsed: dict, timeout: int, runner) -> dict:
    fields = list(jury.STORY) + (list(jury.DATA) if mode == 'results' else [])
    data_cap = 950 if language.lower().startswith(('zh', 'ch')) else 2400
    use_room_read = reader_parsed['backend'] == 'agy'
    if Path(item['source']).suffix.lower() == '.pdf' and not use_room_read:
        raise ValueError(
            'direct PDF reading requires an agy reader; convert the paper to .md/.txt '
            '(e.g. pdftotext) or pass --reader agy:<model>'
        )
    with tempfile.TemporaryDirectory(prefix=f'arena-read-{idx}-') as td:
        room = Path(td).resolve()
        fname = stage_source_file(Path(item['source']), room, mode, banned)
        extra = (
            f'\nAlso include 3 single-line evidence fields following {rubric} '
            '(HARD BUDGET: 550-800 Chinese chars or 300-400 English words combined across setup+results+limits): '
            '"setup" ([Scope & Split], [Baselines & Metrics]), "results" ([Primary Gain & Variance], [Core Ablation]), '
            '"limits" ([Sharpest Gap & Falsification], [Resource Cost], [Unreported vs Figure-Only]). '
            'Put worst full-table losses/ties against ANY strong/simplified baseline FIRST, preserve zero/negative-gain '
            'formal multi-seed ablations verbatim, note figure-only results honestly, and EXCLUDE PDF typesetting typos.'
            if mode == 'results' else ''
        )
        if use_room_read:
            lead = (
                f'You are an isolated paper reader in a locked sandbox containing ONLY "{fname}". '
                f'Read "{fname}" using read_file (do NOT access any other file, URL, command, or web search). '
            )
            source_block = ''
        else:
            staged_text = (room / fname).read_text(encoding='utf-8', errors='replace')
            lead = (
                'You are an isolated paper reader. Use ONLY the de-identified source text below '
                '— do NOT call any tools, read files, run commands, or search the web. '
            )
            source_block = f'\n\nSOURCE:\n{staged_text}\n'
        prompt = (
            f'{lead}'
            f'Distill it into a neutral pre-result card in {language} (~290-340 Chinese chars or ~180-230 English words '
            f'total across 5 single-line fields): "problem", "gap", "insight", "mechanism", "why".{extra}\n'
            'Omit paper/brand/author/venue names, URLs, "first/novel" hype, outcomes in idea mode, module counts, '
            'undecided placeholders ("either X or Y", "TBD"), and percentage symbols ("%","％") inside the 5 story '
            'fields (express proportions in plain words). Record exact data/deployment constraints faithfully.\n'
            f'Reply ONLY with JSON: {{"text": {{{", ".join(f"{k!r}: ..." for k in fields)}}}, "constraints": "<1-line assumption summary>"}}.'
            f'{source_block}'
        )
        tlog: list[dict] = []
        raw = _invoke_agent(reader_parsed, prompt, room, timeout, runner, allow_read_in_workdir=use_room_read, tool_log=tlog)
        obj = extract_json(raw, {'text'})
        text = {k: ' '.join(str(obj['text'][k]).split()) for k in fields}
        # One-shot self-compression when a results card bloats past budget so Stage 2 never has to pad short peers.
        if mode == 'results':
            data_len = sum(len(re.sub(r'\s', '', text[k])) for k in jury.DATA)
            if data_len > data_cap:
                compress_prompt = (
                    f'Your previous evidence fields (setup+results+limits) totaled {data_len} non-whitespace chars '
                    f'(budget <= {data_cap}). Compress ONLY setup/results/limits to ~650-820 Chinese chars '
                    '(or ~320-400 English words) without reading any new files or calling any tools. '
                    'Keep worst baseline losses/ties, primary gain/variance, zero/negative ablations, and resource cost; '
                    'trim secondary sub-table repetitions. Return ONLY the updated JSON object with keys "text" and "constraints".\n\n'
                    f'PREVIOUS JSON:\n{json.dumps({"text": text, "constraints": str(obj.get("constraints") or "")}, ensure_ascii=False, indent=2)}\n'
                )
                with tempfile.TemporaryDirectory(prefix=f'arena-cmp-{idx}-') as ctd:
                    raw2 = _invoke_agent(reader_parsed, compress_prompt, Path(ctd), timeout, runner, allow_read_in_workdir=False)
                obj2 = extract_json(raw2, {'text'})
                text = {k: ' '.join(str(obj2['text'][k]).split()) for k in fields}
                obj = obj2
        return {'idx': idx, 'text': text, 'constraints': str(obj.get('constraints') or '').strip(), 'tools_used': tlog}


def _stage2_equalize_and_gate(
    extracted: dict[int, dict], mode: str, language: str, banned: list[str], eq_parsed: dict,
    locked_story_by_idx: dict[int, dict] | None, timeout: int, runner, *, validate_on_incompatible: bool = False,
) -> dict:
    fields = list(jury.STORY) + (list(jury.DATA) if mode == 'results' else [])
    out_fields = list(jury.DATA) if (locked_story_by_idx is not None and mode == 'results') else fields
    order = list(extracted.keys())
    random.SystemRandom().shuffle(order)
    cid_to_idx = {f'C{i}': idx for i, idx in enumerate(order, 1)}
    anon = {}
    for cid, idx in cid_to_idx.items():
        card = dict(extracted[idx]['text'])
        if locked_story_by_idx is not None:
            card.update(locked_story_by_idx[idx])
        anon[cid] = card

    lock_note = (
        '\nSTORY LOCK: The 5 story fields are ALREADY FROZEN from Phase 1 and re-attached in code. '
        f'Return ONLY {json.dumps(out_fields)} per card in "cards".'
        if locked_story_by_idx is not None and mode == 'results' else ''
    )
    prompt = (
        'You are the isolated Blind Equalizer & Comparability Gate. Use ONLY the 5 anonymous cards below '
        '— do NOT call any tools, read files, or search the web. Do NOT rank scientific quality.\n\n'
        'Task 1 — Comparability & Symmetry Circuit Breaker:\n'
        'Return comparability="INCOMPATIBLE" if ANY card (a) violates a core problem constraint shared by '
        'the other 4 cards (e.g. requiring labeled source replay in an otherwise source-free set, or obvious '
        'era/modality mismatch making it a strawman filler), (b) contains undecided hedging ("either X or Y", "TBD"), '
        'or (c) uses cross-card foil phrasing or claims to subsume another card.\n\n'
        f'Task 2 — Symmetry Equalization (in {language}):\n'
        'Standardize tone, register, de-identification, and length across all 5 cards so longest <= 1.15x shortest '
        'by non-whitespace char count for story (and separately <= 1.15x for evidence in results mode; single line per field). '
        'Equalize toward concise median card density rather than padding short cards with verbose filler. '
        'Rewrite any percentage literal ("%","％", e.g. "100%") inside the 5 story fields into plain words to avoid '
        'outcome-percentage triggers; inside the 3 evidence fields, preserve ALL exact numeric literals, signs (+/-), '
        'percentages, worst baseline losses/ties, and zero/negative ablations verbatim.'
        f'{lock_note}\n\n'
        'Return ONLY one JSON object:\n'
        '- "comparability": "PASS" or "INCOMPATIBLE"\n'
        '- "incompatible_ids": array of offending card IDs ([] if PASS)\n'
        '- "comparability_reason": concise explanation\n'
        f'- "cards": object mapping {json.dumps(list(cid_to_idx))} to dicts with exact keys {json.dumps(out_fields)}\n\n'
        f'CARDS:\n{json.dumps(anon, ensure_ascii=False, indent=2)}\n'
    )
    idx_to_cid = {idx: cid for cid, idx in cid_to_idx.items()}
    active_prompt, last_err = prompt, None
    for attempt in range(4):
        with tempfile.TemporaryDirectory(prefix='arena-eq-') as td:
            raw = _invoke_agent(eq_parsed, active_prompt, Path(td), timeout, runner, allow_read_in_workdir=False)
        prev_obj = None
        try:
            obj = extract_json(raw, {'comparability', 'cards'})
            prev_obj = obj
            verdict = str(obj['comparability']).strip().upper()
            jury.require(verdict in ('PASS', 'INCOMPATIBLE'), 'invalid comparability verdict (must be PASS or INCOMPATIBLE)')
            incompat = [cid_to_idx[str(c)] for c in (obj.get('incompatible_ids') or []) if str(c) in cid_to_idx]
            cleaned = {}
            for cid, idx in cid_to_idx.items():
                jury.require(cid in obj['cards'], f'{cid} missing from cards object')
                ct = obj['cards'][cid]
                jury.require(isinstance(ct, dict), f'{cid} must be a dict')
                if locked_story_by_idx is not None and mode == 'results':
                    jury.require(set(ct) == set(jury.DATA), f'{cid} must return ONLY evidence fields {list(jury.DATA)} under STORY LOCK')
                    ct = {**locked_story_by_idx[idx], **ct}
                else:
                    jury.require(set(ct) == set(fields), f'{cid} keys must match {fields}')
                cleaned[idx] = {k: ' '.join(str(ct[k]).split()) for k in fields}
            errs = []
            if verdict == 'PASS' or validate_on_incompatible:
                groups = [('story', jury.STORY)] + ([('data', jury.DATA)] if mode == 'results' else [])
                for gname, grp in groups:
                    sizes = {idx_to_cid[i]: sum(len(re.sub(r'\s', '', cleaned[i][k])) for k in grp) for i in range(5)}
                    mx, mn = max(sizes.values()), min(sizes.values())
                    if mx > 1.15 * mn:
                        errs.append(f'{gname} length ratio {mx}/{mn}={mx/mn:.3f} > 1.15x (sizes={sizes})')
                for i in range(5):
                    cid = idx_to_cid[i]
                    story_body = ' '.join(cleaned[i][k] for k in jury.STORY)
                    body = ' '.join(cleaned[i].values())
                    for label, rx, target in (
                        ('LEAK', jury.LEAK, body),
                        ('PLAN', jury.PLAN, body),
                        ('HEDGE', jury.HEDGE, body),
                        ('CUE', jury.CUE, body),
                        ('OUTCOME_IN_STORY', jury.OUTCOME, story_body),
                    ):
                        if rx.search(target):
                            errs.append(f'{cid} hit {label}')
                    for term in banned:
                        if not term:
                            continue
                        hit = (term in body) if re.search(r'[\u4e00-\u9fff]', term) else bool(
                            re.search(r'(?<![a-z0-9])' + re.escape(term) + r'(?![a-z0-9])', body, re.I)
                        )
                        if hit:
                            # NEVER put raw banned titles/aliases into retry errors.
                            errs.append(f'{cid} contains a forbidden title, alias, or venue identifier')
                            break
                    check_fields = list(jury.DATA) if (locked_story_by_idx is not None and mode == 'results') else fields
                    for k in check_fields:
                        exp = _extract_num_tokens(anon[cid][k])
                        got = _extract_num_tokens(cleaned[i][k])
                        if k in jury.STORY:
                            # Exempt percentage literals blocked by jury.OUTCOME inside story fields only.
                            exp = [t for t in exp if not t.endswith('%')]
                            got = [t for t in got if not t.endswith('%')]
                        if exp != got:
                            ce, cg = Counter(exp), Counter(got)
                            errs.append(
                                f'{cid}.{k} numeric mismatch (missing={sorted((ce - cg).elements())}, extra={sorted((cg - ce).elements())})'
                            )
                if errs:
                    raise ValueError('; '.join(errs))
            return {
                'verdict': verdict, 'incompatible_indices': incompat,
                'reason': str(obj.get('comparability_reason') or '').strip(),
                'cards': cleaned, 'attempts': attempt + 1,
            }
        except (KeyError, TypeError, ValueError) as exc:
            last_err = str(exc) if isinstance(exc, ValueError) else f'schema error ({exc.__class__.__name__})'
            prev_snip = json.dumps(prev_obj, ensure_ascii=False)[:16000] if prev_obj is not None else ''
            for term in sorted({t.strip() for t in banned if t and len(t.strip()) >= 3}, key=len, reverse=True):
                if re.search(r'[\u4e00-\u9fff]', term):
                    prev_snip = prev_snip.replace(term, '[REDACTED_TERM]')
                else:
                    prev_snip = re.sub(r'(?<![A-Za-z0-9])' + re.escape(term) + r'(?![A-Za-z0-9])', '[REDACTED_TERM]', prev_snip, flags=re.I)
            active_prompt = (
                f'{prompt}\n\nREPAIR ONLY (attempt {attempt + 2}): Preserve all passing cards/fields and fix ONLY these errors:\n'
                f'ERRORS: {last_err}\n'
                + (f'YOUR PREVIOUS JSON DRAFT:\n{prev_snip}\n' if prev_snip else '')
            )
    raise RuntimeError(f'stage2 equalizer failed: {last_err}')


def _load_locked_story(locked_path: Path, items: list[dict]) -> dict[int, dict]:
    raw = jury.read(locked_path)
    cards = raw['deck']['cards'] if isinstance(raw, dict) and 'deck' in raw else raw['cards']
    by_title = {jury.norm(c['title']): {k: c['text'][k] for k in jury.STORY} for c in cards}
    out = {}
    for idx, it in enumerate(items):
        key = jury.norm(it['title'])
        jury.require(key in by_title, f'locked story missing title: {it["title"]}')
        out[idx] = by_title[key]
    return out


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).resolve().read_bytes()).hexdigest()


def _spec_fingerprint(spec: dict, items: list[dict], locked_story: dict | None) -> str:
    payload = {
        'mode': spec.get('mode', 'idea'),
        'design': spec['design'],
        'language': spec.get('language', 'Chinese'),
        'venue_type': spec.get('venue_type', 'conference'),
        'evaluation_role': spec.get('evaluation_role', 'fresh_confirm'),
        's0_topic_sha256': spec.get('s0_topic_sha256'),
        'venues': sorted(spec['venues']),
        'extra_banned': sorted(spec.get('extra_banned') or []),
        'candidate_audit': spec.get('candidate_audit'),
        'locked_story': locked_story,
        'items': [
            {
                'role': it['role'], 'title': it['title'], 'aliases': sorted(it.get('aliases') or []),
                'venue': it.get('venue', ''), 'year': it.get('year'), 'proof': it.get('proof', ''),
                'source_sha256': _file_sha256(Path(it['source'])),
            }
            for it in items
        ],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()


def run_sealed(
    spec_path: Path,
    out_dir: Path,
    *,
    resume: bool = False,
    check_refs: bool = False,
    allow_manual_refs: bool = False,
    ignore_comparability: bool = False,
    locked_story_path: Path | None = None,
    reader: str | None = None,
    equalizer: str | None = None,
    judges: list[str] | tuple[str, ...] | None = None,
    timeout: int = 600,
    runner=_default_runner,
    which=shutil.which,
) -> dict:
    """Execute the complete sealed Agent-native Arena pipeline from a single spec.json."""
    t0 = time.monotonic()
    spec = jury.read(spec_path)
    mode = spec.get('mode', 'idea')
    jury.require(mode in ('idea', 'results'), 'mode must be idea or results')
    language = spec.get('language', 'Chinese')
    rubric = jury.resolve_profile(spec['design'])
    venues = list(spec['venues'])
    jury.require(bool(venues), 'missing venues')
    cand = dict(spec['candidate'], role='candidate')
    peers = [dict(p, role='reference') for p in spec['peers']]
    jury.require(len(peers) == 4, 'need exactly 4 peers')
    items = [cand] + peers
    jury.require(len({jury.norm(x['title']) for x in items}) == 5, 'titles must be distinct')

    # Verify peer publication URLs (offline structural + optional online verify_refs).
    venue_type = spec.get('venue_type', 'conference')
    flag_key = 'verified_main' if venue_type == 'conference' else 'verified_published'
    urls = set()
    for p in peers:
        u = urlsplit(p['proof'])
        jury.require(u.scheme in ('http', 'https') and u.hostname, f'invalid proof URL: {p["proof"]}')
        jury.require(not verify_refs.is_preprint_url(p['proof']), f'preprint URL rejected: {p["proof"]}')
        urls.add((u.hostname.casefold(), u.path.rstrip('/'), u.query))
    jury.require(len(urls) == 4, 'need 4 distinct peer proof URLs')
    if check_refs:
        for p in peers:
            res = verify_refs.verify_reference(p, venue_type=venue_type)
            jury.require(res['status'] != 'FAIL', f'reference failed verify_refs ({p["title"]}): {res.get("reasons")}')
            if res['status'] == 'MANUAL_CHECK' and not allow_manual_refs:
                raise ValueError(
                    f'reference requires manual verification ({p["title"]}): {res.get("reasons")}; '
                    'confirm official publication page and re-run with --allow-manual-refs'
                )

    # Validate candidate_audit early in results mode before spending Agent calls.
    eval_role = spec.get('evaluation_role', 'fresh_confirm')
    audit = spec.get('candidate_audit')
    if mode == 'results' and eval_role == 'fresh_confirm':
        jury.require(isinstance(audit, dict) and str(audit.get('verdict') or '').upper() == 'PASS', 'fresh_confirm results run requires candidate_audit PASS')
        jury.require(bool(audit.get('audit_logs')), 'fresh_confirm results run requires candidate_audit.audit_logs')
        jury.verify_audit_logs(audit['audit_logs'])

    reader_spec, eq_spec, judge_specs = resolve_agents(spec, reader=reader, equalizer=equalizer, judges=judges, which=which)
    reader_parsed = parse_spec(reader_spec)
    eq_parsed = parse_spec(eq_spec)
    allow_unknown_judges = any(parse_spec(s)['family'] in jury.NON_FAMILIES for s in judge_specs)
    # Fail fast before spending Agent calls if a PDF is paired with a non-agy reader.
    if reader_parsed['backend'] != 'agy' and any(Path(it['source']).suffix.lower() == '.pdf' for it in items):
        raise ValueError(
            'direct PDF reading requires an agy reader; convert the paper to .md/.txt '
            '(e.g. pdftotext) or pass --reader agy:<model>'
        )
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    run_dir = out_dir / 'run'
    stage1_ckpt = out_dir / '.stage1.json'
    locked_story = _load_locked_story(locked_story_path, items) if locked_story_path else None
    spec_fp = _spec_fingerprint(spec, items, locked_story)

    banned = list(venues) + list(spec.get('extra_banned') or [])
    for it in items:
        banned.append(it['title'])
        banned.extend(it.get('aliases') or [])

    t_s1 = t_s2 = 0.0
    if resume and (run_dir / 'private.json').is_file():
        saved_fp = (jury.read(run_dir / 'private.json').get('verification') or {}).get('spec_fingerprint')
        jury.require(
            saved_fp == spec_fp,
            'spec.json, sources, audit logs, or --locked-story changed since run/ was sealed; start a fresh -o out_dir',
        )
    else:
        # Stage 1: 5 sandboxed Reader Agents (only reuse cached entries matching exact source SHA + mode + language).
        t1 = time.monotonic()
        cached_by_key = {}
        if resume and stage1_ckpt.is_file():
            raw_s1 = jury.read(stage1_ckpt)
            for v in (raw_s1.values() if isinstance(raw_s1, dict) else []):
                if isinstance(v, dict) and v.get('cache_key'):
                    cached_by_key[v['cache_key']] = v
        extracted = {}
        to_read = []
        rubric_sig = hashlib.sha256(rubric.encode('utf-8')).hexdigest()[:12]
        for idx, it in enumerate(items):
            with tempfile.TemporaryDirectory(prefix='arena-hash-') as htd:
                hname = stage_source_file(Path(it['source']), Path(htd), mode, banned)
                staged_sha = _file_sha256(Path(htd) / hname)
            ckey = f'{mode}:{language}:{rubric_sig}:{staged_sha}'
            if ckey in cached_by_key:
                entry = dict(cached_by_key[ckey], idx=idx)
                extracted[idx] = entry
            else:
                to_read.append((idx, it, ckey))
        if to_read:
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                futs = {}
                for pos, (idx, it, ckey) in enumerate(to_read):
                    if pos > 0 and runner is _default_runner:
                        time.sleep(0.5)
                    futs[pool.submit(_stage1_read_one, idx, it, mode, language, rubric, banned, reader_parsed, min(timeout, 300), runner)] = ckey
                for fut in concurrent.futures.as_completed(futs):
                    r = fut.result()
                    r['cache_key'] = futs[fut]
                    extracted[r['idx']] = r
            stage1_ckpt.write_text(json.dumps({str(k): v for k, v in extracted.items()}, indent=2, ensure_ascii=False), encoding='utf-8')
        t_s1 = round(time.monotonic() - t1, 1)

        # Stage 2: Sealed Equalizer + Comparability Gate Agent (full timeout, never clamped to 300s).
        t2 = time.monotonic()
        eq = _stage2_equalize_and_gate(
            extracted, mode, language, banned, eq_parsed, locked_story, timeout, runner,
            validate_on_incompatible=ignore_comparability,
        )
        t_s2 = round(time.monotonic() - t2, 1)
        if eq['verdict'] == 'INCOMPATIBLE' and not ignore_comparability:
            offenders = [{'role': items[i]['role'], 'title': items[i]['title'], 'constraints': extracted[i]['constraints']} for i in eq['incompatible_indices']]
            blocked = {
                'status': 'BLOCKED_INCOMPATIBLE', 'reason': eq['reason'], 'incompatible_items': offenders,
                'judge_calls_spent': 0, 'timings': {'stage1': t_s1, 'stage2': t_s2, 'total': round(time.monotonic() - t0, 1)},
            }
            (out_dir / 'blocked.json').write_text(json.dumps(blocked, indent=2, ensure_ascii=False), encoding='utf-8')
            return blocked

        # Assemble deck & seal run/ via jury.prepare.
        deck_cards = []
        for i, it in enumerate(items):
            c = {'role': it['role'], 'title': it['title'], 'aliases': list(it.get('aliases') or []), 'source': str(it['source']), 'text': eq['cards'][i]}
            if it['role'] == 'reference':
                c.update({'venue': it['venue'], 'year': int(it['year']), flag_key: True, 'proof': it['proof'], 'match': it.get('match', 'comparable peer')})
            deck_cards.append(c)
        deck = {
            'mode': mode, 'venue_type': venue_type, 'workflow_tier': 'strict', 'evaluation_role': eval_role,
            'research_design': spec['design'], 'venues': venues, 'extra_banned': list(spec.get('extra_banned') or []),
            'cards': deck_cards,
        }
        if spec.get('s0_topic_sha256'):
            deck['s0_topic_sha256'] = spec['s0_topic_sha256']
        if audit is not None:
            deck['candidate_audit'] = audit
        jury.prepare(
            deck, run_dir,
            verification_extra={
                'sealed_runner': True, 'edited_cards_locked': True, 'spec_fingerprint': spec_fp,
                'agents': {'reader': reader_spec, 'equalizer': eq_spec, 'judges': list(judge_specs)},
            },
        )

    # Stage 3: 3 Blind Judge Agents (Phase 1 idea, then Phase 2 results if mode == results).
    t3 = time.monotonic()
    p1 = run_panel(
        run_dir, 'idea', judge_specs, field_profile=rubric, timeout=timeout, retries=1,
        resume=resume, allow_unknown=allow_unknown_judges, runner=runner,
    )
    if not p1['ok']:
        raise RuntimeError(f'Phase-1 judging incomplete (re-run with --resume): {p1["errors"]}')
    if mode == 'results':
        p2 = run_panel(
            run_dir, 'results', judge_specs, field_profile=rubric, timeout=timeout, retries=1,
            resume=resume, allow_unknown=allow_unknown_judges, runner=runner,
        )
        if not p2['ok']:
            raise RuntimeError(f'Phase-2 judging incomplete (re-run with --resume): {p2["errors"]}')
    t_s3 = round(time.monotonic() - t3, 1)

    tally = jury.report(run_dir)
    (out_dir / 'tally.json').write_text(json.dumps(tally, indent=2, ensure_ascii=False), encoding='utf-8')
    lead = tally['results'] if mode == 'results' else tally['idea']
    cand_row = next(r for r in lead['ranking'] if r['role'] == 'candidate')
    return {
        'status': 'COMPLETED', 'mode': mode, 'out_dir': str(out_dir),
        'candidate_place': cand_row['place'], 'candidate_ranks': cand_row['ranks'], 'candidate_mean': cand_row['mean'],
        'kendall_w': lead['agreement']['kendall_w'], 'panel': lead['panel'],
        'recognition_summary': lead['recognition_summary'],
        'timings': {'stage1': t_s1, 'stage2': t_s2, 'stage3': t_s3, 'total': round(time.monotonic() - t0, 1)},
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)
    sub.add_parser('detect', help='Detect locally installed CLIs (claude, codex, gemini, agy) and recommended lineup')
    pr = sub.add_parser('run', help='Run sealed Agent-native Paper Idea Arena from spec.json')
    pr.add_argument('spec', type=Path, help='Minimal Arena spec.json (candidate + 4 raw peer sources)')
    pr.add_argument('-o', '--out', type=Path, required=True, help='Output directory (creates run/ and tally.json)')
    pr.add_argument('--reader', default=None, help='Reader spec (e.g. claude, codex:<m>, gemini:<m>, agy:<m>, cmd@fam/mod:...)')
    pr.add_argument('--equalizer', default=None, help='Equalizer & comparability gate spec (overrides auto-detect)')
    pr.add_argument('--judges', default=None, help='3 comma-separated judge specs (e.g. "codex,claude,gemini" or cmd@fam/mod:...)')
    pr.add_argument('--resume', action='store_true', help='Resume from existing stage1/run/vote checkpoints')
    pr.add_argument('--verify-refs', action='store_true', help='Run live verify_refs.py checks on all 4 peer URLs')
    pr.add_argument('--allow-manual-refs', action='store_true', help='Permit MANUAL_CHECK refs after manual verification')
    pr.add_argument('--locked-story', type=Path, default=None, help='Optional prior run/private.json to freeze Phase-1 stories')
    pr.add_argument('--ignore-comparability', action='store_true', help='Diagnostic only: continue past comparability block')
    pr.add_argument('--timeout', type=int, default=600, help='Per-agent timeout in seconds (default 600)')
    a = p.parse_args()
    try:
        if a.action == 'detect':
            print(json.dumps(detect_clis(), indent=2, ensure_ascii=False))
            return
        judge_list = [x.strip() for x in a.judges.split(',') if x.strip()] if a.judges is not None else None
        res = run_sealed(
            a.spec, a.out, resume=a.resume, check_refs=a.verify_refs, allow_manual_refs=a.allow_manual_refs,
            ignore_comparability=a.ignore_comparability, locked_story_path=a.locked_story,
            reader=a.reader, equalizer=a.equalizer, judges=judge_list, timeout=a.timeout,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        if res['status'] != 'COMPLETED':
            sys.exit(2)
    except (KeyError, TypeError, ValueError, OSError, RuntimeError) as exc:
        p.error(str(exc))


if __name__ == '__main__':
    main()
