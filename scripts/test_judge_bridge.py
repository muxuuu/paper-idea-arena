"""Offline tests for scripts/judge_bridge.py (zero external CLI invocations)."""
import json
import re
import tempfile
import unittest
from pathlib import Path

import judge_bridge
import jury
import test_jury


class JudgeBridgeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runpath = Path(tmp.name) / 'arena'

    def test_parse_spec_isolation_and_family_inference(self):
        c = judge_bridge.parse_spec('claude:opus')
        self.assertEqual((c['family'], c['isolation']), ('anthropic', 'tool_disabled'))

        o = judge_bridge.parse_spec('codex:gpt-5.4')
        self.assertEqual((o['family'], o['isolation']), ('openai', 'sandbox_workdir'))

        g = judge_bridge.parse_spec('gemini')
        self.assertEqual((g['family'], g['isolation']), ('google', 'prompt_and_workdir'))

        # agy without explicit model must NOT assume google family!
        a_def = judge_bridge.parse_spec('agy')
        self.assertEqual(a_def['family'], 'unknown')
        a_mod = judge_bridge.parse_spec('agy:gemini-2.5-pro')
        self.assertEqual(a_mod['family'], 'google')
        agy_cmd, uses_out = judge_bridge.build_command(a_mod, Path('/tmp/x'), Path('/tmp/o'), prompt='hello world')
        self.assertFalse(uses_out)
        self.assertIn('--print=hello world', agy_cmd)
        self.assertNotIn('--print', agy_cmd)
        agy_dry, _ = judge_bridge.build_command(a_mod, Path('/tmp/x'), Path('/tmp/o'))
        self.assertIn('--print=<prompt>', agy_dry)

        # custom command without explicit family -> unknown (never counted as a model family).
        u_cmd = judge_bridge.parse_spec('cmd:python3 my_judge.py --secret-flag')
        self.assertEqual((u_cmd['family'], u_cmd['isolation']), ('unknown', 'custom_trusted_boundary'))

        x_cmd = judge_bridge.parse_spec('cmd@xai/grok-4:my-wrapper --json')
        self.assertEqual((x_cmd['family'], x_cmd['model']), ('xai', 'grok-4'))

        with self.assertRaises(ValueError):
            judge_bridge.parse_spec('unknowncli')
        with self.assertRaises(ValueError):
            judge_bridge.parse_spec('cmd:')

    def test_clean_env_strips_parent_pwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = judge_bridge._clean_env(Path(tmp))
            self.assertEqual(env['PWD'], str(Path(tmp)))
            self.assertNotIn('OLDPWD', env)

    def test_detect_clis_does_not_fabricate_agy_family(self):
        det_agy_only = judge_bridge.detect_clis(
            which=lambda name: '/usr/bin/agy' if name == 'agy' else None
        )
        self.assertEqual(det_agy_only['distinct_families'], [])
        self.assertEqual(det_agy_only['expected_diversity'], 'undisclosed')

        det3 = judge_bridge.detect_clis(
            which=lambda name: f'/usr/bin/{name}' if name in ('codex', 'claude', 'gemini') else None
        )
        self.assertEqual(det3['expected_diversity'], 'full-cross-model')
        self.assertEqual(det3['recommended_judges'], ['codex', 'claude', 'gemini'])

    def test_extract_json_matches_ticket_phase_and_rejects_ambiguity(self):
        p1 = '{"ticket":"t1","phase":"idea","order":["A","B","C","D","E"]}'
        p2 = '{"ticket":"t2","phase":"results","order":["E","D","C","B","A"]}'
        echoed = f'Prior:\n```json\n{p1}\n```\nUpdated:\n```json\n{p2}\n```'
        picked = judge_bridge.extract_json(echoed, expected_ticket='t2', expected_phase='results')
        self.assertEqual(picked['order'][0], 'E')

        # Two conflicting valid ballots for the same ticket/phase must be rejected.
        dup_conflict = f'{p2}\n{{"ticket":"t2","phase":"results","order":["A","B","C","D","E"]}}'
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            judge_bridge.extract_json(dup_conflict, expected_ticket='t2', expected_phase='results')

    def test_preflight_nonzero_exit_resume_and_redacted_errors(self):
        jury.prepare(test_jury.sample('results'), self.runpath)
        calls = []

        def tracking_runner(*args):
            calls.append(args)
            return 0, '{}', ''

        # Invalid second spec must fail in preflight BEFORE spawning round 1 or 3.
        with self.assertRaises(ValueError):
            judge_bridge.run_panel(
                self.runpath, 'idea', ['codex', 'bad-backend', 'claude'], runner=tracking_runner
            )
        self.assertEqual(calls, [])

        # Non-zero exit code MUST NOT lock ballot even when stdout has valid JSON!
        pkt1 = jury.read(self.runpath / '1-idea.json')
        valid_ballot = json.dumps(
            dict(
                ticket=pkt1['ticket'],
                phase='idea',
                order=list('ABCDE'),
                reasons={k: 'ok' for k in 'ABCDE'},
                recognition='None',
            )
        )
        with self.assertRaises(RuntimeError) as ctx:
            judge_bridge.run_single_round(
                self.runpath,
                1,
                'idea',
                'cmd@xai/grok:secret-bin --api-key=DO_NOT_LEAK',
                retries=0,
                runner=lambda *_a: (7, valid_ballot, 'secret stderr token'),
            )
        self.assertNotIn('DO_NOT_LEAK', str(ctx.exception))
        self.assertNotIn('secret stderr', str(ctx.exception))
        self.assertFalse((self.runpath / '1-idea.vote.json').exists())

        # Timeout exit code (124) cleanly fails without locking.
        with self.assertRaisesRegex(RuntimeError, 'timeout'):
            judge_bridge.run_single_round(
                self.runpath, 1, 'idea', 'claude', retries=0, runner=lambda *_a: (124, '', 'timed out')
            )

    def test_cross_model_two_stage_format_repair_resume_and_utf8(self):
        jury.prepare(test_jury.sample('results'), self.runpath)
        specs = ['codex:gpt-5.4', 'claude:opus', 'cmd@xai/grok-4:fake-grok --silent']

        # Dry run never calls runner and redacts custom cmd args.
        dry = judge_bridge.run_panel(
            self.runpath,
            'idea',
            specs,
            dry_run=True,
            runner=lambda *_a: (_ for _ in ()).throw(AssertionError('must not run')),
        )
        self.assertTrue(dry['ok'])
        self.assertEqual(dry['rounds'][2]['command'], ['fake-grok', '<redacted-args>'])

        seen_prompts = []
        attempts = {}

        def fake_runner(cmd, prompt, cwd, _timeout):
            self.assertFalse((Path(cwd) / 'private.json').exists())
            self.assertNotIn('Secret 0', prompt)
            seen_prompts.append((cmd[0], prompt))
            tickets = re.findall(r'"ticket":\s*"([0-9a-f]+)"', prompt)
            phases = re.findall(r'"phase":\s*"(idea|results)"', prompt)
            ticket, phase = tickets[-1], phases[-1]
            key = (ticket, phase)
            attempts[key] = attempts.get(key, 0) + 1
            if cmd[0] == 'codex' and phase == 'idea' and attempts[key] == 1:
                return 0, 'MALFORMED_DRAFT_RANKING: A > B > C > D > E', ''
            ballot = dict(
                ticket=ticket,
                phase=phase,
                order=['A', 'B', 'C', 'D', 'E'] if phase == 'idea' else ['E', 'D', 'C', 'B', 'A'],
                reasons={k: f'中文理由 {k}' for k in 'ABCDE'},
                recognized_cards=[],
                recognition='无',
            )
            payload = f'```json\n{json.dumps(ballot, ensure_ascii=False)}\n```'
            if cmd[0] == 'codex':
                out_idx = cmd.index('-o') + 1
                Path(cmd[out_idx]).write_text(payload, encoding='utf-8')
                return 0, 'codex log noise', ''
            return 0, payload, ''

        res1 = judge_bridge.run_panel(self.runpath, 'idea', specs, retries=1, runner=fake_runner)
        self.assertTrue(res1['ok'], res1)
        self.assertEqual(res1['rounds'][0]['attempts'], 2)
        # Format-repair retry MUST include the judge's own previous malformed reply!
        codex_retry_prompts = [p for bin_name, p in seen_prompts if bin_name == 'codex' and 'FORMAT REPAIR ONLY' in p]
        self.assertEqual(len(codex_retry_prompts), 1)
        self.assertIn('MALFORMED_DRAFT_RANKING', codex_retry_prompts[0])

        # Re-running locked phase without --resume must fail before overwriting replies.
        with self.assertRaisesRegex(ValueError, 'already locked'):
            judge_bridge.run_panel(self.runpath, 'idea', specs, runner=fake_runner)
        # With --resume, all 3 locked rounds skip cleanly without calling runner.
        resumed = judge_bridge.run_panel(
            self.runpath,
            'idea',
            specs,
            resume=True,
            runner=lambda *_a: (_ for _ in ()).throw(AssertionError('should skip locked rounds')),
        )
        self.assertTrue(all(r['status'] == 'skipped_already_locked' for r in resumed['rounds']))

        # Phase-2 preflight MUST reject mismatched judge BEFORE sending evidence!
        wrong_specs = ['claude:opus', 'claude:opus', 'cmd@xai/grok-4:fake-grok --silent']
        with self.assertRaisesRegex(ValueError, 'must match phase-1'):
            judge_bridge.run_panel(
                self.runpath,
                'results',
                wrong_specs,
                submit=False,
                runner=lambda *_a: (_ for _ in ()).throw(AssertionError('mismatched judge must never receive evidence')),
            )

        res2 = judge_bridge.run_panel(self.runpath, 'results', specs, retries=0, runner=fake_runner)
        self.assertTrue(res2['ok'], res2)

        tally = jury.report(self.runpath)
        self.assertEqual(tally['results']['panel']['diversity'], 'full-cross-model')
        self.assertEqual(tally['results']['panel']['families'], ['anthropic', 'openai', 'xai'])
