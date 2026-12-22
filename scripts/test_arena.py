"""Offline unit tests for scripts/arena.py (zero external CLI invocations)."""
import json
import re
import tempfile
import unittest
from pathlib import Path

import arena
import jury
import test_jury


TEST_READER = 'agy:gemini-helium-medium'
TEST_EQUALIZER = 'agy:gemini-4-neon-high'
TEST_JUDGES = (
    'codex:gpt-6.3-astra',
    'agy:gemini-4-carbon-high',
    'agy:claude-opus-5-5-high',
)


def _make_raw_spec(root: Path, mode='idea', with_audit=False):
    sources = []
    for i in range(5):
        p = root / f'raw_{i}.md'
        if i == 0:
            p.write_text(f'# Candidate Spec\n## Problem Context\nCore problem {i} without venue.\n', encoding='utf-8')
        else:
            p.write_text(
                f'---\nsource_item_title: "Paper {i}"\n---\n# Paper {i}\nAuthors\n'
                f'## Abstract\nMethod {i} sees https://arxiv.org/abs/2501.0000{i} and Brand{i}.\n'
                f'## 1 Introduction\nCore intro {i}.\n## 4 Experiments\nAccuracy 99.9% on dataset.\n',
                encoding='utf-8',
            )
        sources.append(p)

    spec = {
        'mode': mode,
        'design': 'Computational & Engineering Experiments',
        'language': 'Chinese',
        'venues': ['ICML', 'CVPR'],
        'candidate': {'title': 'Candidate Alpha', 'aliases': ['CandAlpha'], 'source': str(sources[0])},
        'peers': [
            {
                'title': f'Peer Title {i}', 'aliases': [f'Brand{i}'], 'venue': 'ICML', 'year': 2026,
                'proof': f'https://proceedings.mlr.press/v299/peer{i}.html', 'source': str(sources[i]),
            }
            for i in range(1, 5)
        ],
    }
    if with_audit:
        log = root / 'AUDIT.log'
        log.write_text('All metrics verified against raw JSON.\nVERDICT: PASS\n', encoding='utf-8')
        spec['candidate_audit'] = {'verdict': 'PASS', 'source_author': 'independent-verifier', 'audit_logs': [str(log)]}
    spec_path = root / 'spec.json'
    spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding='utf-8')
    return spec_path


class ArenaTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)

    def test_build_command_and_stream_isolation_for_agy_and_codex(self):
        codex_p = arena.parse_spec('codex:gpt-6.3-astra')
        cmd, uses_out = arena.build_command(codex_p, Path('/tmp/x'), Path('/tmp/o'))
        self.assertTrue(uses_out)
        for flag in ('--no-subagents', 'shell_tool', 'unified_exec', 'plugins', 'hooks', 'web_search="disabled"', 'mcp_servers={}', '--json'):
            self.assertIn(flag, cmd)

        # Codex tool invocation mixed with a stray non-JSON line MUST still abort!
        tool_jsonl = '\n'.join([
            'warning: stray non-json line',
            json.dumps({'type': 'thread.started', 'thread_id': 't1'}),
            json.dumps({'type': 'item.started', 'item': {'id': 'i1', 'type': 'tool_call', 'tool': 'exec'}}),
            json.dumps({'type': 'item.completed', 'item': {'id': 'i2', 'type': 'agent_message', 'text': '{"ok": true}'}}),
        ])
        with self.assertRaisesRegex(arena.ToolViolationError, 'exec'):
            arena.unwrap_output(codex_p, '{"ok": true}', event_stream=tool_jsonl)
        # Strict stream rejects empty/plain stdout (real CLI runs cannot bypass auditing).
        with self.assertRaisesRegex(arena.ToolViolationError, 'un-auditable'):
            arena.unwrap_output(codex_p, '{"ok": true}', event_stream='', strict_stream=True)

        # AGY zero-tool mode rejects read_file & search_web, denies search_web(*), and never masks tool calls behind ERROR status.
        agy_p = arena.parse_spec('agy:gemini-4-carbon-high')
        agy_cmd, _ = arena.build_command(agy_p, self.root, Path('/tmp/o'), prompt='hi', allow_read_in_workdir=False)
        settings = json.loads(agy_cmd[agy_cmd.index('--settings') + 1])
        self.assertIn('read_file(*)', settings['permissions']['deny'])
        self.assertIn('search_web(*)', settings['permissions']['deny'])
        self.assertEqual(settings['permissions']['allow'], [])

        tool_then_err = '\n'.join([
            json.dumps({'event': 'step_update', 'step_update': {'step_type': 'tool', 'tool_name': 'search_web'}}),
            json.dumps({'event': 'result', 'result': {'status': 'ERROR', 'response': ''}}),
        ])
        with self.assertRaisesRegex(arena.ToolViolationError, 'search_web'):
            arena.unwrap_output(agy_p, tool_then_err)
        with self.assertRaisesRegex(arena.ToolViolationError, 'un-auditable'):
            arena.unwrap_output(agy_p, '{"ok": true}', strict_stream=True)

        # Non-zero exit AFTER a tool call must still raise ToolViolationError (never masked/retried)!
        with self.assertRaisesRegex(arena.ToolViolationError, 'search_web'):
            arena._invoke_agent(
                agy_p, 'hi', self.root, 60,
                lambda *_a: (1, tool_then_err, 'failed'),
                transient_retries=2,
            )

        err_msg_stream = '\n'.join([
            json.dumps({'event': 'step_update', 'step_update': {'step_type': 'error_message'}}),
            json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': '{"ok": true}'}}),
        ])
        self.assertEqual(arena.unwrap_output(agy_p, err_msg_stream), '{"ok": true}')

        # Scoped Reader room allows read_file INSIDE room, rejects outside escape & search_web.
        room = (self.root / 'room').resolve()
        room.mkdir()
        (room / 'source.md').write_text('# De-identified Source\nhello\n', encoding='utf-8')
        rcmd, _ = arena.build_command(agy_p, room, Path('/tmp/o'), prompt='read', allow_read_in_workdir=True)
        rset = json.loads(rcmd[rcmd.index('--settings') + 1])
        self.assertEqual(rset['permissions']['allow'], [f'read_file({room}/*)'])
        self.assertNotIn('read_file(*)', rset['permissions']['deny'])

        ok_read_stream = '\n'.join([
            json.dumps({'event': 'step_update', 'step_update': {
                'step_type': 'tool', 'state': 'DONE', 'tool_name': 'read_file',
                'tool_info': {'parameters': {'Path': str(room / 'source.md')}},
            }}),
            json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': '{"ok": true}'}}),
        ])
        tlog = []
        self.assertEqual(arena.unwrap_output(agy_p, ok_read_stream, allowed_read_dir=room, tool_log=tlog), '{"ok": true}')
        self.assertEqual(tlog, [{'tool': 'read_file', 'file': 'source.md'}])

        escape_stream = '\n'.join([
            json.dumps({'event': 'step_update', 'step_update': {
                'step_type': 'tool', 'state': 'DONE', 'tool_name': 'read_file',
                'tool_info': {'parameters': {'Path': '/etc/hostname'}},
            }}),
            json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': '{"ok": true}'}}),
        ])
        with self.assertRaisesRegex(arena.ToolViolationError, 'read_file_escape'):
            arena.unwrap_output(agy_p, escape_stream, allowed_read_dir=room)

    def test_stage_source_strips_frontmatter_abstract_outcomes_urls_brands_and_experiments(self):
        p = self.root / 'paper_raw.md'
        p.write_text(
            '---\nsource_item_title: "Paper 1"\n---\n# Paper 1\nAlice, Univ X\n'
            '## Abstract\nMethod Brand1 achieves 94.2% accuracy on BenchmarkZ. See https://arxiv.org/abs/2501.00001.\n'
            '## 1 Introduction\nCore intro 1 explains Brand1 without outcomes.\n'
            '## 4 Experiments and Results\nAccuracy 99.9% on dataset.\n',
            encoding='utf-8',
        )
        room = self.root / 'staged'
        room.mkdir()
        fname = arena.stage_source_file(p, room, 'idea', ['Brand1', 'ICML'])
        text = (room / fname).read_text(encoding='utf-8')
        self.assertTrue(text.startswith('# De-identified Source'))
        self.assertNotIn('source_item_title', text)
        self.assertNotIn('94.2%', text)
        self.assertNotIn('arxiv.org', text)
        self.assertNotIn('Brand1', text)
        self.assertNotIn('Accuracy 99.9%', text)
        self.assertIn('Core intro 1', text)

        # Fallback path without Abstract/Introduction MUST still cut off at "4 Results" and strip emails!
        p2 = self.root / 'no_intro.md'
        p2.write_text('# Method note\nalice@univ.edu\nThe method uses two inputs.\n4 Results\nAccuracy 98.1%.\n', encoding='utf-8')
        f2 = arena.stage_source_file(p2, room, 'idea', [])
        t2 = (room / f2).read_text(encoding='utf-8')
        self.assertNotIn('alice@univ.edu', t2)
        self.assertNotIn('98.1%', t2)
        self.assertIn('two inputs', t2)

    def test_sealed_pipeline_comparability_block_and_zero_judge_calls(self):
        spec_path = _make_raw_spec(self.root, mode='idea')
        calls = []

        def fake_runner(cmd, prompt, cwd, _timeout):
            calls.append(cmd[0])
            if 'isolated paper reader' in prompt:
                m = re.search(r'Core (?:problem|intro) (\d)', (Path(cwd) / 'source.md').read_text(encoding='utf-8'))
                idx = m.group(1) if m else '0'
                payload = json.dumps({'text': {k: f'{k} neutral line {idx}' for k in jury.STORY}, 'constraints': f'c{idx}'})
                return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': payload}}), ''
            if 'Comparability Gate' in prompt:
                cards = json.loads(prompt.split('CARDS:\n')[1])
                first_id = next(iter(cards))
                payload = json.dumps({
                    'comparability': 'INCOMPATIBLE', 'incompatible_ids': [first_id],
                    'comparability_reason': 'One card requires labeled source replay unlike the other four.',
                    'cards': cards,
                })
                return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': payload}}), ''
            raise AssertionError('Judges must NOT be called after comparability block!')

        out = self.root / 'out_blocked'
        res = arena.run_sealed(
            spec_path, out, reader=TEST_READER, equalizer=TEST_EQUALIZER, judges=TEST_JUDGES, runner=fake_runner,
        )
        self.assertEqual(res['status'], 'BLOCKED_INCOMPATIBLE')
        self.assertEqual(res['judge_calls_spent'], 0)
        self.assertEqual(len(calls), 6)  # 5 readers + 1 equalizer, 0 judges!
        self.assertTrue((out / 'blocked.json').is_file())

    def test_sealed_results_two_phase_full_run_and_resume(self):
        spec_path = _make_raw_spec(self.root, mode='results', with_audit=True)
        fail_once = {'done': False}
        seen_models = []

        def fake_runner(cmd, prompt, cwd, _timeout):
            model = cmd[cmd.index('-m' if cmd[0] == 'codex' else '--model') + 1]
            seen_models.append(model)
            if 'isolated paper reader' in prompt:
                src = (Path(cwd) / 'source.md').read_text(encoding='utf-8')
                m = re.search(r'Core (?:problem|intro) (\d)', src)
                idx = m.group(1) if m else '0'
                txt = {k: f'{k} content item {idx}' for k in jury.STORY}
                txt.update({k: f'{k} metric 8{idx}.5' for k in jury.DATA})
                payload = json.dumps({'text': txt, 'constraints': 'source-free'})
                return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': payload}}), ''
            if 'Comparability Gate' in prompt:
                cards = json.loads(prompt.split('CARDS:\n')[1])
                payload = json.dumps({'comparability': 'PASS', 'incompatible_ids': [], 'comparability_reason': 'ok', 'cards': cards})
                return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': payload}}), ''
            # Judge turn: simulate Round-2 timeout once during Phase 1 to test --resume!
            tickets = re.findall(r'"ticket":\s*"([0-9a-f]+)"', prompt)
            phases = re.findall(r'"phase":\s*"(idea|results)"', prompt)
            ticket, phase = tickets[-1], phases[-1]
            if model == 'gemini-4-carbon-high' and phase == 'idea' and not fail_once['done']:
                fail_once['done'] = True
                return 124, '', 'timed out'
            reply = {
                'ticket': ticket, 'phase': phase,
                'order': ['A', 'B', 'C', 'D', 'E'] if phase == 'idea' else ['E', 'D', 'C', 'B', 'A'],
                'reasons': {k: f'reason {k}' for k in 'ABCDE'},
                'recognized_cards': [], 'recognition': 'None',
            }
            payload = json.dumps(reply)
            if cmd[0] == 'codex':
                out_idx = cmd.index('-o') + 1
                Path(cmd[out_idx]).write_text(payload, encoding='utf-8')
                return 0, json.dumps({'type': 'turn.completed'}), ''
            return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': payload}}), ''

        out = self.root / 'out_results'
        with self.assertRaisesRegex(RuntimeError, 're-run with --resume'):
            arena.run_sealed(
                spec_path, out, reader=TEST_READER, equalizer=TEST_EQUALIZER, judges=TEST_JUDGES, runner=fake_runner,
            )
        # Stage 1 checkpoint + sealed private.json + Rounds 1 & 3 are preserved!
        self.assertTrue((out / 'run/1-idea.vote.json').is_file())
        self.assertFalse((out / 'run/2-idea.vote.json').is_file())
        self.assertTrue((out / 'run/3-idea.vote.json').is_file())
        calls_before_resume = len(seen_models)

        res = arena.run_sealed(
            spec_path, out, resume=True, reader=TEST_READER, equalizer=TEST_EQUALIZER, judges=TEST_JUDGES, runner=fake_runner,
        )
        self.assertEqual(res['status'], 'COMPLETED')
        self.assertEqual(res['panel']['diversity'], 'full-cross-model')
        # Resume ran ONLY missing Phase-1 Round 2 (1 call) + Phase-2 3 rounds (3 calls) = 4 calls!
        self.assertEqual(len(seen_models) - calls_before_resume, 4)
        # Replay matches tally.json identically!
        self.assertEqual(jury.report(out / 'run'), jury.read(out / 'tally.json'))
        self.assertTrue(jury.read(out / 'tally.json')['workflow']['sealed_runner'])

    def test_preprint_peer_and_custom_design_rejected_before_any_agent_call(self):
        spec_path = _make_raw_spec(self.root, mode='idea')
        spec = jury.read(spec_path)
        spec['peers'][0]['proof'] = 'https://arxiv.org/abs/2501.00001'
        spec_path.write_text(json.dumps(spec), encoding='utf-8')
        never = lambda *_a: (_ for _ in ()).throw(AssertionError('must fail before invoking agents'))
        with self.assertRaisesRegex(ValueError, 'preprint'):
            arena.run_sealed(spec_path, self.root / 'o1', runner=never)

        spec['peers'][0]['proof'] = 'https://proceedings.mlr.press/v299/peer1.html'
        spec['design'] = 'Computational & Engineering Experiments + streaming bonus'
        spec_path.write_text(json.dumps(spec), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'fields.md'):
            arena.run_sealed(spec_path, self.root / 'o2', runner=never)

    def test_equalizer_anonymizes_repair_blocks_numeric_drift_and_enforces_locked_story(self):
        extracted = {
            i: {
                'idx': i,
                'text': {
                    **{k: f'{k} content item {i}' for k in jury.STORY},
                    **{k: f'{k} delta -9.2% on 10 tasks' for k in jury.DATA},
                },
                'constraints': 'source-free',
            }
            for i in range(5)
        }
        locked = {i: {k: extracted[i]['text'][k] for k in jury.STORY} for i in range(5)}
        eq_parsed = arena.parse_spec(TEST_EQUALIZER)
        seen_prompts = []

        # 1. Banned title leak triggers repair WITHOUT leaking the real title/alias into the retry prompt!
        def leak_then_fix(_cmd, prompt, _cwd, _timeout):
            seen_prompts.append(prompt)
            cards, _ = json.JSONDecoder().raw_decode(prompt.split('CARDS:\n')[1])
            out_cards = {cid: {k: v[k] for k in jury.DATA} for cid, v in cards.items()}
            first = next(iter(out_cards))
            if len(seen_prompts) == 1:
                out_cards[first]['results'] = 'CandAlpha delta -9.2% on 10 tasks'
            return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': json.dumps({
                'comparability': 'PASS', 'incompatible_ids': [], 'comparability_reason': 'ok', 'cards': out_cards,
            })}}), ''

        res = arena._stage2_equalize_and_gate(extracted, 'results', 'Chinese', ['CandAlpha'], eq_parsed, locked, 60, leak_then_fix)
        self.assertEqual(res['attempts'], 2)
        self.assertNotIn('CandAlpha', seen_prompts[1])

        # 2. Returning 8 fields under STORY LOCK or flipping sign (-9.2% -> +9.2%) MUST fail!
        def overwrite_story(_cmd, prompt, _cwd, _timeout):
            cards, _ = json.JSONDecoder().raw_decode(prompt.split('CARDS:\n')[1])
            return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': json.dumps({
                'comparability': 'PASS', 'incompatible_ids': [], 'comparability_reason': 'ok', 'cards': cards,
            })}}), ''

        with self.assertRaisesRegex(RuntimeError, 'ONLY evidence fields'):
            arena._stage2_equalize_and_gate(extracted, 'results', 'Chinese', [], eq_parsed, locked, 60, overwrite_story)

        def flip_sign(_cmd, prompt, _cwd, _timeout):
            cards, _ = json.JSONDecoder().raw_decode(prompt.split('CARDS:\n')[1])
            out_cards = {cid: {k: v[k] for k in jury.DATA} for cid, v in cards.items()}
            first = next(iter(out_cards))
            out_cards[first]['results'] = out_cards[first]['results'].replace('-9.2%', '\u22129.2\uff05').replace('\u22129.2\uff05', '9.2')
            return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': json.dumps({
                'comparability': 'PASS', 'incompatible_ids': [], 'comparability_reason': 'ok', 'cards': out_cards,
            })}}), ''

        with self.assertRaisesRegex(RuntimeError, 'numeric'):
            arena._stage2_equalize_and_gate(extracted, 'results', 'Chinese', [], eq_parsed, locked, 60, flip_sign)

        # Swapping numbers between results and limits must also fail per-field numeric check!
        extracted_swap = {
            i: {
                'idx': i,
                'text': {
                    **{k: f'{k} content item {i}' for k in jury.STORY},
                    'setup': 'setup 5 seeds', 'results': 'results +4.1%', 'limits': 'limits \u22128.2\uff05',
                },
                'constraints': 'source-free',
            }
            for i in range(5)
        }

        def swap_fields(_cmd, prompt, _cwd, _timeout):
            cards, _ = json.JSONDecoder().raw_decode(prompt.split('CARDS:\n')[1])
            out_cards = {cid: {k: v[k] for k in jury.DATA} for cid, v in cards.items()}
            first = next(iter(out_cards))
            out_cards[first]['results'], out_cards[first]['limits'] = 'results \u22128.2\uff05', 'limits +4.1%'
            return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': json.dumps({
                'comparability': 'PASS', 'incompatible_ids': [], 'comparability_reason': 'ok', 'cards': out_cards,
            })}}), ''

        with self.assertRaisesRegex(RuntimeError, 'numeric'):
            arena._stage2_equalize_and_gate(extracted_swap, 'results', 'Chinese', [], eq_parsed, locked, 60, swap_fields)

    def test_story_percent_deadlock_resolved_stage1_compresses_bloat_and_stage2_timeout_not_clamped(self):
        # 1. Story containing "100%" resolves cleanly when rewritten to words, while non-percent numbers still lock.
        extracted = {
            i: {
                'idx': i,
                'text': {
                    **{k: f'{k} content item {i}' for k in jury.STORY},
                    'mechanism': f'reset up to 100% of {i + 2} layers',
                },
                'constraints': 'source-free',
            }
            for i in range(5)
        }
        eq_parsed = arena.parse_spec(TEST_EQUALIZER)
        prompts = []

        def fix_pct_on_retry(_cmd, prompt, _cwd, _timeout):
            prompts.append(prompt)
            cards, _ = json.JSONDecoder().raw_decode(prompt.split('CARDS:\n')[1])
            if len(prompts) >= 2:
                for c in cards.values():
                    c['mechanism'] = c['mechanism'].replace('100%', 'all')
            return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': json.dumps({
                'comparability': 'PASS', 'incompatible_ids': [], 'comparability_reason': 'ok', 'cards': cards,
            })}}), ''

        res = arena._stage2_equalize_and_gate(extracted, 'idea', 'Chinese', [], eq_parsed, None, 600, fix_pct_on_retry)
        self.assertEqual(res['attempts'], 2)
        self.assertIn('YOUR PREVIOUS JSON DRAFT:', prompts[1])
        self.assertIn('OUTCOME_IN_STORY', prompts[1])

        # 2. Stage 1 bloated Chinese results card (>950 chars) triggers one-shot self-compression!
        src = self.root / 'bloated.md'
        src.write_text('## 1 Introduction\nCore method.\n', encoding='utf-8')
        s1_calls = []

        def bloat_then_compress(_cmd, prompt, _cwd, _timeout):
            s1_calls.append(prompt)
            if len(s1_calls) == 1:
                txt = {k: f'{k} ok' for k in jury.STORY}
                txt.update({k: '实测指标数据' * 70 for k in jury.DATA})  # 420*3 = 1260 > 950
            else:
                self.assertIn('Compress ONLY setup/results/limits', prompt)
                txt = {k: f'{k} ok' for k in jury.STORY}
                txt.update({k: '精简实测指标' * 35 for k in jury.DATA})  # 210*3 = 630 <= 950
            payload = json.dumps({'text': txt, 'constraints': 'source-free'})
            return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': payload}}), ''

        out_s1 = arena._stage1_read_one(
            0, {'source': str(src)}, 'results', 'Chinese', jury.resolve_profile('Computational & Engineering Experiments'),
            [], arena.parse_spec(TEST_READER), 300, bloat_then_compress,
        )
        self.assertEqual(len(s1_calls), 2)
        self.assertLessEqual(sum(len(out_s1['text'][k]) for k in jury.DATA), 950)

        # 3. Stage 2 receives full timeout=660 (never clamped to 300s).
        spec_path = _make_raw_spec(self.root, mode='idea')
        seen_timeouts = {}

        def timeout_probe(cmd, prompt, cwd, timeout):
            if 'isolated paper reader' in prompt:
                seen_timeouts['stage1'] = timeout
                m = re.search(r'Core (?:problem|intro) (\d)', (Path(cwd) / 'source.md').read_text(encoding='utf-8'))
                idx = m.group(1) if m else '0'
                return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': json.dumps({
                    'text': {k: f'{k} neutral {idx}' for k in jury.STORY}, 'constraints': 'ok',
                })}}), ''
            if 'Comparability Gate' in prompt:
                seen_timeouts['stage2'] = timeout
                cards = json.loads(prompt.split('CARDS:\n')[1])
                return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': json.dumps({
                    'comparability': 'INCOMPATIBLE', 'incompatible_ids': [next(iter(cards))],
                    'comparability_reason': 'stop early', 'cards': cards,
                })}}), ''
            raise AssertionError('unexpected judge call')

        arena.run_sealed(
            spec_path, self.root / 'out_to', timeout=660,
            reader=TEST_READER, equalizer=TEST_EQUALIZER, judges=TEST_JUDGES, runner=timeout_probe,
        )
        self.assertEqual(seen_timeouts['stage2'], 660)

    def test_resume_re_reads_replaced_peer_detects_changed_spec_and_heals_phase2(self):
        from unittest.mock import patch

        spec_path = _make_raw_spec(self.root, mode='idea')
        # 1. verify_refs integration passes dict and blocks MANUAL_CHECK unless allow_manual_refs=True.
        with patch.object(arena.verify_refs, 'verify_reference', return_value={'status': 'MANUAL_CHECK', 'reasons': ['http_403']}) as m_vr:
            with self.assertRaisesRegex(ValueError, 'manual verification'):
                arena.run_sealed(spec_path, self.root / 'o_ref', check_refs=True, runner=lambda *_a: (0, '', ''))
            self.assertIsInstance(m_vr.call_args.args[0], dict)

        # 2. Replace peer 1 after Stage 1 block -> --resume re-reads ONLY the replaced peer (1 call, not 5)!
        read_sources = []

        def block_once_runner(_cmd, prompt, cwd, _timeout):
            if 'isolated paper reader' in prompt:
                txt = (Path(cwd) / 'source.md').read_text(encoding='utf-8')
                read_sources.append(txt)
                tag = 'NEW' if 'BrandNew' in txt or 'replacement' in txt else re.search(r'Core (?:problem|intro) (\d)', txt).group(1)
                payload = json.dumps({'text': {k: f'{k} neutral line {tag}' for k in jury.STORY}, 'constraints': 'ok'})
                return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': payload}}), ''
            if 'Comparability Gate' in prompt:
                cards = json.loads(prompt.split('CARDS:\n')[1])
                verdict = 'INCOMPATIBLE' if len(read_sources) == 5 else 'PASS'
                incompat = [next(iter(cards))] if verdict == 'INCOMPATIBLE' else []
                return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': json.dumps({
                    'comparability': verdict, 'incompatible_ids': incompat, 'comparability_reason': 'check', 'cards': cards,
                })}}), ''
            tickets = re.findall(r'"ticket":\s*"([0-9a-f]+)"', prompt)
            reply = {'ticket': tickets[-1], 'phase': 'idea', 'order': list('ABCDE'), 'reasons': {k: 'ok' for k in 'ABCDE'}, 'recognized_cards': [], 'recognition': 'None'}
            payload = json.dumps(reply)
            if _cmd[0] == 'codex':
                Path(_cmd[_cmd.index('-o') + 1]).write_text(payload, encoding='utf-8')
                return 0, json.dumps({'type': 'turn.completed'}), ''
            return 0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': payload}}), ''

        out = self.root / 'out_swap'
        r1 = arena.run_sealed(
            spec_path, out, reader=TEST_READER, equalizer=TEST_EQUALIZER, judges=TEST_JUDGES, runner=block_once_runner,
        )
        self.assertEqual(r1['status'], 'BLOCKED_INCOMPATIBLE')
        self.assertEqual(len(read_sources), 5)

        new_peer = self.root / 'raw_replacement.md'
        new_peer.write_text('## 1 Introduction\nCore replacement source text.\n', encoding='utf-8')
        spec = jury.read(spec_path)
        spec['peers'][0]['source'] = str(new_peer)
        spec['peers'][0]['title'] = 'Peer Replacement'
        spec_path.write_text(json.dumps(spec), encoding='utf-8')

        r2 = arena.run_sealed(
            spec_path, out, resume=True, reader=TEST_READER, equalizer=TEST_EQUALIZER, judges=TEST_JUDGES, runner=block_once_runner,
        )
        self.assertEqual(r2['status'], 'COMPLETED')
        self.assertEqual(len(read_sources), 6)  # Only the 1 replaced peer was re-read!
        self.assertIn('NEW', jury.read(out / 'run/private.json')['deck']['cards'][1]['text']['problem'])

        # 3. Changing spec.json AFTER run/private.json is sealed MUST fail on --resume.
        spec['venues'].append('NeurIPS')
        spec_path.write_text(json.dumps(spec), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'changed since run/ was sealed'):
            arena.run_sealed(
                spec_path, out, resume=True, reader=TEST_READER, equalizer=TEST_EQUALIZER, judges=TEST_JUDGES, runner=block_once_runner,
            )

    def test_universal_detect_overrides_inline_non_agy_reader_and_custom_cmd(self):
        # 1. detect_clis across different installed subsets.
        none_det = arena.detect_clis(which=lambda _n: None)
        self.assertEqual(none_det['diversity'], 'none')
        self.assertIsNone(none_det['recommended_reader'])
        self.assertEqual(none_det['recommended_judges'], [])

        two_det = arena.detect_clis(which=lambda n: f'/usr/bin/{n}' if n in ('claude', 'codex') else None)
        self.assertEqual(two_det['diversity'], 'partial-cross-model')
        self.assertEqual(two_det['recommended_reader'], 'codex')
        self.assertEqual(two_det['recommended_judges'], ['codex', 'claude', 'codex'])

        all_det = arena.detect_clis(which=lambda n: f'/usr/bin/{n}' if n in ('claude', 'codex', 'gemini', 'agy') else None)
        self.assertEqual(all_det['diversity'], 'full-cross-model')
        self.assertEqual(all_det['recommended_reader'], 'agy')
        self.assertEqual(all_det['recommended_judges'], ['codex', 'claude', 'gemini'])

        agy_only = arena.detect_clis(which=lambda n: '/usr/bin/agy' if n == 'agy' else None)
        self.assertEqual(agy_only['diversity'], 'undisclosed')
        self.assertEqual(agy_only['recommended_judges'], ['agy', 'agy', 'agy'])

        # 2. Missing CLIs without overrides fails clearly.
        with self.assertRaisesRegex(ValueError, 'no local agent CLI'):
            arena.resolve_agents({}, which=lambda _n: None)

        # 3. Precedence: CLI flags > spec['agents'] > auto-detect.
        spec_agents = {'agents': {'reader': 'claude', 'equalizer': 'gemini', 'judges': ['codex', 'claude', 'gemini']}}
        r, e, js = arena.resolve_agents(spec_agents, reader='codex', which=lambda _n: None)
        self.assertEqual((r, e, js), ('codex', 'gemini', ('codex', 'claude', 'gemini')))

        # 4. Full universal run with zero agy: claude reader (inlines stripped source, zero tools) + custom cmd judge!
        spec_path = _make_raw_spec(self.root, mode='idea')
        spec = jury.read(spec_path)
        spec['agents'] = {
            'reader': 'claude',
            'equalizer': 'claude',
            'judges': ['codex', 'claude', 'cmd@xai/grok-4:fake-grok --quiet'],
        }
        spec_path.write_text(json.dumps(spec), encoding='utf-8')
        seen_cmds = []

        def universal_runner(cmd, prompt, _cwd, _timeout):
            seen_cmds.append(cmd[0])
            if 'SOURCE:' in prompt:
                self.assertIn('# De-identified Source', prompt)
                self.assertNotIn('--settings', cmd)
                m = re.search(r'Core (?:problem|intro) (\d)', prompt)
                idx = m.group(1) if m else '0'
                return 0, json.dumps({'text': {k: f'{k} neutral line {idx}' for k in jury.STORY}, 'constraints': 'ok'}), ''
            if 'Comparability Gate' in prompt:
                cards = json.loads(prompt.split('CARDS:\n')[1])
                return 0, json.dumps({'comparability': 'PASS', 'incompatible_ids': [], 'comparability_reason': 'ok', 'cards': cards}), ''
            tickets = re.findall(r'"ticket":\s*"([0-9a-f]+)"', prompt)
            reply = {'ticket': tickets[-1], 'phase': 'idea', 'order': list('ABCDE'), 'reasons': {k: 'ok' for k in 'ABCDE'}, 'recognized_cards': [], 'recognition': 'None'}
            payload = json.dumps(reply)
            if cmd[0] == 'codex':
                Path(cmd[cmd.index('-o') + 1]).write_text(payload, encoding='utf-8')
                return 0, json.dumps({'type': 'turn.completed'}), ''
            return 0, payload, ''

        res = arena.run_sealed(spec_path, self.root / 'out_universal', runner=universal_runner, which=lambda _n: None)
        self.assertEqual(res['status'], 'COMPLETED')
        self.assertEqual(res['panel']['diversity'], 'full-cross-model')
        self.assertEqual(res['panel']['families'], ['anthropic', 'openai', 'xai'])
        self.assertIn('fake-grok', seen_cmds)
        self.assertNotIn('agy', seen_cmds)

        # 5. Bare agy judge works cleanly and reports undisclosed diversity honestly.
        res_agy = arena.run_sealed(
            spec_path, self.root / 'out_agy_bare',
            reader='claude', equalizer='claude', judges=['agy', 'agy', 'agy'],
            runner=lambda cmd, prompt, _c, _t: (
                (0, json.dumps({'text': {k: f'{k} item {re.search(r"Core (?:problem|intro) ([0-9])", prompt).group(1)}' for k in jury.STORY}, 'constraints': 'ok'}), '')
                if 'SOURCE:' in prompt else
                (0, json.dumps({'comparability': 'PASS', 'incompatible_ids': [], 'comparability_reason': 'ok', 'cards': json.loads(prompt.split('CARDS:\n')[1])}), '')
                if 'Comparability Gate' in prompt else
                (0, json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': json.dumps({
                    'ticket': re.findall(r'"ticket":\s*"([0-9a-f]+)"', prompt)[-1], 'phase': 'idea',
                    'order': list('ABCDE'), 'reasons': {k: 'ok' for k in 'ABCDE'}, 'recognized_cards': [], 'recognition': 'None',
                })}}), '')
            ),
            which=lambda _n: None,
        )
        self.assertEqual(res_agy['panel']['diversity'], 'undisclosed')

        # 6. PDF source paired with non-agy reader fails fast before invoking agents.
        pdf = self.root / 'paper.pdf'
        pdf.write_bytes(b'%PDF-1.4 fake')
        spec_pdf = jury.read(spec_path)
        spec_pdf['mode'] = 'results'
        spec_pdf['evaluation_role'] = 'dev_retest'
        spec_pdf['peers'][0]['source'] = str(pdf)
        spec_pdf_path = self.root / 'spec_pdf.json'
        spec_pdf_path.write_text(json.dumps(spec_pdf), encoding='utf-8')
        never = lambda *_a: (_ for _ in ()).throw(AssertionError('must fail before invoking agents'))
        with self.assertRaisesRegex(ValueError, 'direct PDF reading requires an agy reader'):
            arena.run_sealed(spec_pdf_path, self.root / 'out_pdf', reader='claude', runner=never)
