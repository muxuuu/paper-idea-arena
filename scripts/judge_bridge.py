"""Optional zero-dependency multi-CLI judge bridge for Paper Idea Arena.

Dispatches isolated single-turn blind judging across local AI CLIs (claude,
codex, gemini, agy) or custom command hooks (`cmd@<family>/<model>:<command>`).
Each adapter declares its real isolation boundary honestly instead of claiming
uniform hard sandboxing across all CLIs. Uses Python 3.8+ stdlib only.
"""
import argparse
import concurrent.futures
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

_SUBMIT_LOCK = threading.Lock()

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import jury  # noqa: E402

BUILTIN_FAMILIES = {
    'claude': 'anthropic',
    'codex': 'openai',
    'gemini': 'google',
    # agy supports multiple model families; do not assume a family without explicit --model.
    'agy': 'unknown',
}
ADAPTER_ISOLATION = {
    'claude': 'tool_disabled',
    'codex': 'sandbox_workdir',
    'gemini': 'prompt_and_workdir',
    'agy': 'prompt_and_workdir',
    'cmd': 'custom_trusted_boundary',
}


def infer_family(backend, model=None):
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


def parse_spec(spec):
    """Parse judge spec string into normalized adapter config.

    Formats:
      claude | claude:<model>
      codex  | codex:<model>
      gemini | gemini:<model>
      agy    | agy:<model>
      cmd:<command> | cmd@<family>:<command> | cmd@<family>/<model>:<command>
    """
    raw = spec.strip()
    if not raw:
        raise ValueError('empty judge spec')
    if raw.startswith('cmd:') or raw.startswith('cmd@'):
        head, sep, cmd_str = raw.partition(':')
        if not sep or not cmd_str.strip():
            raise ValueError('invalid custom command spec (expected cmd[@family[/model]]:<command>)')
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
        norm_family = (family or 'unknown').lower()
        if norm_family in jury.NON_FAMILIES:
            norm_family = 'unknown'
        return dict(
            backend='cmd',
            argv=argv,
            model=model or 'unknown',
            explicit_model=None,
            family=norm_family,
            via='custom-cmd',
            isolation=ADAPTER_ISOLATION['cmd'],
        )

    backend, sep, model = raw.partition(':')
    backend = backend.strip().lower()
    model = model.strip() if sep else None
    if backend not in BUILTIN_FAMILIES:
        raise ValueError(
            f'unknown judge backend "{backend}"; use claude, codex, gemini, agy, or cmd:...'
        )
    return dict(
        backend=backend,
        argv=None,
        model=model or f'{backend}-default',
        explicit_model=model or None,
        family=infer_family(backend, model),
        via=f'{backend}-cli',
        isolation=ADAPTER_ISOLATION[backend],
    )


def detect_clis(which=shutil.which):
    """Detect installed built-in CLIs on PATH without invoking them."""
    found = {}
    for name in ('claude', 'codex', 'gemini', 'agy'):
        path = which(name)
        if path:
            found[name] = dict(
                path=path,
                family=BUILTIN_FAMILIES[name],
                isolation=ADAPTER_ISOLATION[name],
            )

    # Maximize known distinct model families; do not fabricate a family for unknown-default CLIs.
    by_family = {}
    for name in ('codex', 'claude', 'gemini'):
        if name in found and BUILTIN_FAMILIES[name] not in by_family:
            by_family[BUILTIN_FAMILIES[name]] = name

    distinct_clis = list(by_family.values())
    recommended = []
    if distinct_clis:
        for i in range(3):
            recommended.append(distinct_clis[i % len(distinct_clis)])
    elif 'agy' in found:
        recommended = ['agy', 'agy', 'agy']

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

    return dict(
        found=found,
        distinct_families=sorted(by_family.keys()),
        recommended_judges=recommended,
        expected_diversity=diversity,
    )


def build_command(parsed, workdir, out_file, prompt=None):
    """Construct an isolated subprocess argv for the given adapter."""
    backend = parsed['backend']
    model = parsed.get('explicit_model')
    if backend == 'claude':
        cmd = [
            'claude',
            '-p',
            '--tools',
            '',
            '--strict-mcp-config',
            '--disable-slash-commands',
            '--no-session-persistence',
            '--output-format',
            'text',
        ]
        if model:
            cmd.extend(['--model', model])
        return cmd, False
    if backend == 'codex':
        cmd = [
            'codex',
            'exec',
            '--sandbox',
            'read-only',
            '--ephemeral',
            '--skip-git-repo-check',
            '--ignore-rules',
            '-C',
            str(workdir),
            '-o',
            str(out_file),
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
        cmd = [
            'agy',
            '--disable-slash-commands',
            '--sandbox',
            '--output-format',
            'text',
        ]
        if model:
            cmd.extend(['--model', model])
        cmd.append(f'--print={prompt if prompt is not None else "<prompt>"}')
        return cmd, False
    if backend == 'cmd':
        return list(parsed['argv']), False
    raise ValueError(f'unsupported backend: {backend}')


def _clean_env(workdir):
    env = dict(os.environ)
    env['PWD'] = str(workdir)
    env.pop('OLDPWD', None)
    return env


def _collect_json_dicts(text):
    stripped = text.strip()
    if not stripped:
        return []
    found = []
    seen = set()

    def _add(obj):
        if isinstance(obj, dict):
            key = json.dumps(obj, sort_keys=True, ensure_ascii=False)
            if key not in seen:
                seen.add(key)
                found.append(obj)

    try:
        _add(json.loads(stripped))
    except json.JSONDecodeError:
        pass

    for m in re.finditer(r'```(?:json)?\s*(\{.*?\})\s*```', stripped, re.S | re.I):
        try:
            _add(json.loads(m.group(1)))
        except json.JSONDecodeError:
            continue

    decoder = json.JSONDecoder()
    for idx, ch in enumerate(stripped):
        if ch == '{':
            try:
                obj, _ = decoder.raw_decode(stripped, idx)
                _add(obj)
            except json.JSONDecodeError:
                continue
    return found


def extract_json(text, expected_ticket=None, expected_phase=None):
    """Extract a unique ballot JSON object matching ticket and phase when specified."""
    objs = _collect_json_dicts(text)
    if not objs:
        raise ValueError('no valid JSON object found in judge output')

    if expected_ticket is not None or expected_phase is not None:
        matched = [
            o
            for o in objs
            if (expected_ticket is None or o.get('ticket') == expected_ticket)
            and (expected_phase is None or o.get('phase') == expected_phase)
        ]
        if not matched:
            raise ValueError('no JSON ballot matching current ticket and phase')
        if len(matched) > 1:
            raise ValueError('ambiguous output: multiple distinct ballots matched current ticket/phase')
        return matched[0]

    ballot_like = [o for o in objs if {'ticket', 'phase', 'order'}.issubset(o)]
    if len(ballot_like) == 1:
        return ballot_like[0]
    if len(ballot_like) > 1:
        raise ValueError('ambiguous output: multiple distinct ballot JSON objects')
    return objs[-1]


def _default_runner(cmd, prompt, cwd, timeout):
    uses_argv_prompt = any(a.startswith('--print=') for a in cmd)
    kwargs = dict(
        text=True,
        encoding='utf-8',
        errors='replace',
        capture_output=True,
        cwd=str(cwd),
        env=_clean_env(cwd),
        timeout=timeout,
        check=False,
    )
    if uses_argv_prompt:
        kwargs['stdin'] = subprocess.DEVNULL
    else:
        kwargs['input'] = prompt
    try:
        proc = subprocess.run(cmd, **kwargs)
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        return 124, '', f'timed out after {timeout}s'
    except OSError as exc:
        return 127, '', f'executable launch error: {exc.__class__.__name__}'


def _judge_meta(parsed):
    return dict(
        model=parsed['model'],
        family=parsed['family'],
        via=parsed['via'],
        isolation=parsed['isolation'],
    )


def _preflight_round(run_dir, round_num, phase, parsed, submit=True, resume=False, dry_run=False):
    run_dir = Path(run_dir)
    vote_file = run_dir / f'{round_num}-{phase}.vote.json'
    reply_file = run_dir / f'reply-{round_num}-{phase}.json'
    if vote_file.exists():
        if resume:
            return 'skip'
        raise ValueError(f'round {round_num} ({phase}) is already locked; pass --resume to skip locked rounds')
    if not dry_run and reply_file.exists():
        raise ValueError(f'round {round_num} reply file already exists: {reply_file.name}')
    if phase == 'results':
        # Enforce all-3-locked + judge family/model consistency BEFORE sending Phase-2 evidence.
        jury.verify_phase2_judge(run_dir, round_num, _judge_meta(parsed))
    else:
        if not (run_dir / f'{round_num}-idea.json').exists():
            raise FileNotFoundError(f'missing packet {round_num}-idea.json')
    return 'run'


def _redact_command(parsed, cmd):
    if parsed['backend'] == 'cmd':
        return [cmd[0], '<redacted-args>'] if len(cmd) > 1 else cmd
    return cmd


def run_single_round(
    run_dir,
    round_num,
    phase,
    spec,
    field_profile='',
    timeout=300,
    retries=1,
    submit=True,
    resume=False,
    dry_run=False,
    runner=_default_runner,
):
    run_dir = Path(run_dir)
    parsed = parse_spec(spec)
    judge_meta = _judge_meta(parsed)

    state = _preflight_round(
        run_dir, round_num, phase, parsed, submit=submit, resume=resume, dry_run=dry_run
    )
    if state == 'skip':
        return dict(round=round_num, phase=phase, status='skipped_already_locked', judge=judge_meta)

    pkt = jury.read(run_dir / f'{round_num}-{phase}.json')
    expected_ticket = pkt['ticket']
    prompt = jury.build_judge_prompt(
        run_dir,
        round_num,
        phase,
        field_profile=field_profile,
        stateless=(phase == 'results'),
    )

    if dry_run:
        cmd, _ = build_command(parsed, Path('<empty-temp-dir>'), Path('<temp-out-file>'))
        return dict(
            round=round_num,
            phase=phase,
            dry_run=True,
            command=_redact_command(parsed, cmd),
            judge=judge_meta,
            prompt_chars=len(prompt),
        )

    last_err = None
    active_prompt = prompt
    for attempt in range(retries + 1):
        with tempfile.TemporaryDirectory(prefix=f'arena-r{round_num}-') as tmp:
            tmp_path = Path(tmp)
            out_file = tmp_path / 'last_message.txt'
            cmd, uses_out_file = build_command(parsed, tmp_path, out_file, prompt=active_prompt)
            rc, stdout, stderr = runner(cmd, active_prompt, tmp_path, timeout)
            if rc != 0:
                reason = 'timeout' if rc == 124 else f'non-zero exit code {rc}'
                last_err = f'execution error ({reason})'
                # Never retry blindly into a ballot on non-zero CLI crash unless attempts remain.
                continue

            raw_text = ''
            if uses_out_file and out_file.exists():
                raw_text = out_file.read_text(encoding='utf-8', errors='replace')
            if not raw_text.strip():
                raw_text = stdout

            try:
                ballot = extract_json(
                    raw_text, expected_ticket=expected_ticket, expected_phase=phase
                )
                jury.check_vote(run_dir, round_num, phase, ballot)
            except (KeyError, TypeError, ValueError) as exc:
                last_err = f'format error ({exc})'
                snippet = raw_text.strip()[:4000]
                active_prompt = (
                    f'{prompt}\n\n'
                    f'FORMAT REPAIR ONLY (attempt {attempt + 2}): Your previous reply failed JSON '
                    f'schema validation ({exc}). Do NOT re-evaluate or change your ranking or '
                    f'reasoning; preserve your previous decision and fix ONLY the JSON structure.\n'
                    f'Your previous malformed reply:\n{snippet}\n'
                )
                continue

            reply_path = run_dir / f'reply-{round_num}-{phase}.json'
            with _SUBMIT_LOCK:
                with reply_path.open('x', encoding='utf-8') as f:
                    f.write(json.dumps(ballot, indent=2, ensure_ascii=False))
                if submit:
                    jury.submit(run_dir, round_num, ballot, judge=judge_meta)
            return dict(
                round=round_num,
                phase=phase,
                status='ok',
                attempts=attempt + 1,
                judge=judge_meta,
                reply_file=str(reply_path),
                submitted=bool(submit),
            )

    raise RuntimeError(
        f'round {round_num} ({parsed["via"]}, family={parsed["family"]}) failed: {last_err}'
    )


def run_panel(
    run_dir,
    phase,
    specs,
    field_profile='',
    timeout=300,
    retries=1,
    submit=True,
    resume=False,
    dry_run=False,
    runner=_default_runner,
):
    if len(specs) != 3:
        raise ValueError('need exactly 3 judge specs for a full panel')
    # Preflight ALL three specs & round states BEFORE spawning any worker thread.
    parsed_list = [parse_spec(s) for s in specs]
    states = [
        _preflight_round(
            run_dir, n, phase, parsed, submit=submit, resume=resume, dry_run=dry_run
        )
        for n, parsed in enumerate(parsed_list, 1)
    ]

    results = []
    errors = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futs = {}
        for n, (spec, st, parsed) in enumerate(zip(specs, states, parsed_list), 1):
            if st == 'skip':
                results.append(
                    dict(round=n, phase=phase, status='skipped_already_locked', judge=_judge_meta(parsed))
                )
                continue
            futs[
                pool.submit(
                    run_single_round,
                    run_dir,
                    n,
                    phase,
                    spec,
                    field_profile=field_profile,
                    timeout=timeout,
                    retries=retries,
                    submit=submit,
                    resume=resume,
                    dry_run=dry_run,
                    runner=runner,
                )
            ] = n
        for fut in concurrent.futures.as_completed(futs):
            n = futs[fut]
            try:
                results.append(fut.result())
            except Exception as exc:  # noqa: BLE001
                errors.append(dict(round=n, error=str(exc)))
    results.sort(key=lambda r: r['round'])
    errors.sort(key=lambda e: e['round'])
    families = sorted(
        {r['judge']['family'] for r in results if r['judge']['family'] not in jury.NON_FAMILIES}
    )
    isolation_levels = sorted({r['judge']['isolation'] for r in results})
    return dict(
        phase=phase,
        ok=len(errors) == 0,
        rounds=results,
        errors=errors,
        distinct_families=families,
        isolation_levels=isolation_levels,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)

    sub.add_parser('detect', help='Inspect locally installed AI CLIs and recommend a panel')

    p_run = sub.add_parser('run', help='Dispatch blind judging rounds across local CLIs or custom commands')
    p_run.add_argument('run', type=Path, help='Arena run directory created by jury.py prepare')
    p_run.add_argument('phase', choices=('idea', 'results'))
    p_run.add_argument(
        '--judges',
        default='',
        help='Comma-separated 3 judge specs (e.g., codex,claude,gemini or cmd@xai/grok:my-cli)',
    )
    p_run.add_argument('--auto', action='store_true', help='Auto-select 3 judges from detected CLIs')
    p_run.add_argument('--round', type=int, choices=(1, 2, 3), default=None, help='Run a single round only')
    p_run.add_argument('--judge', default='', help='Judge spec for --round')
    p_run.add_argument('--profile', default='', help='Optional discipline rubric line')
    p_run.add_argument('--timeout', type=int, default=300, help='Per-judge timeout in seconds')
    p_run.add_argument('--retries', type=int, default=1, help='Format-repair retry count per judge')
    p_run.add_argument('--resume', action='store_true', help='Skip rounds already locked in this phase')
    p_run.add_argument('--no-submit', action='store_true', help='Save replies without locking via jury.py')
    p_run.add_argument('--dry-run', action='store_true', help='Show exact commands without executing')

    a = parser.parse_args()
    try:
        if a.action == 'detect':
            print(json.dumps(detect_clis(), ensure_ascii=False, indent=2))
            return

        if a.round is not None:
            if not a.judge:
                parser.error('--round requires --judge')
            res = run_single_round(
                a.run,
                a.round,
                a.phase,
                a.judge,
                field_profile=a.profile,
                timeout=a.timeout,
                retries=a.retries,
                submit=not a.no_submit,
                resume=a.resume,
                dry_run=a.dry_run,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return

        if a.auto:
            det = detect_clis()
            specs = det['recommended_judges']
            if len(specs) != 3:
                parser.error('no supported local CLIs detected; pass --judges or use host subagents/manual mode')
        elif a.judges:
            specs = [s.strip() for s in a.judges.split(',') if s.strip()]
        else:
            parser.error('specify --judges J1,J2,J3 or --auto (or --round N --judge J)')

        summary = run_panel(
            a.run,
            a.phase,
            specs,
            field_profile=a.profile,
            timeout=a.timeout,
            retries=a.retries,
            submit=not a.no_submit,
            resume=a.resume,
            dry_run=a.dry_run,
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if not summary['ok']:
            sys.exit(1)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
