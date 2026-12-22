"""Offline unit tests for scripts/jury.py."""
import copy
import tempfile
import unittest
from pathlib import Path

import jury


def sample(mode='idea', venue_type='conference', tier='strict'):
    cards = []
    for i in range(5):
        text = {k: f'{k} content about item {i}' for k in jury.STORY}
        if mode == 'results':
            text.update({k: f'{k} measured 8{i}%' for k in jury.DATA})
        c = {
            'role': 'candidate' if i == 0 else 'reference',
            'title': f'Secret {i}',
            'aliases': [f'Brand{i}'],
            'source': 'private locator',
            'text': text,
        }
        if i:
            flag = 'verified_main' if venue_type == 'conference' else 'verified_published'
            c.update(venue='VenueX', year=2025, proof=f'https://example.org/{i}', match='same task', **{flag: True})
        cards.append(c)
    return {'mode': mode, 'venue_type': venue_type, 'workflow_tier': tier, 'cards': cards, 'venues': ['VenueX']}


def ballot(run, n, phase, order, recognition='None', recognized_cards=None):
    p = jury.read(run / f'{n}-{phase}.json')
    perm = jury.read(run / 'private.json')['orders'][n - 1]
    out = {
        'ticket': p['ticket'], 'phase': phase,
        'order': [jury.LABELS[perm.index(i)] for i in order],
        'reasons': {k: f'item {i}' for k, i in zip(jury.LABELS, perm)},
        'recognition': recognition,
    }
    if recognized_cards is not None:
        out['recognized_cards'] = list(recognized_cards)
    return out


class JuryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runpath = Path(tmp.name) / 'new'

    def test_two_phase_unlock_stateless_redaction_and_judge_identity(self):
        r = self.runpath
        jury.prepare(sample('results'), r)
        with self.assertRaises(FileExistsError):
            jury.prepare(sample(), r)
        judges = [
            {'model': 'gpt-6.3-astra', 'family': 'openai', 'via': 'codex-cli', 'isolation': 'sandbox_and_stream_audit'},
            {'model': 'gemini-4-carbon-high', 'family': 'google', 'via': 'agy-cli', 'isolation': 'sandbox_and_stream_audit'},
            {'model': 'claude-opus-5-5-high', 'family': 'anthropic', 'via': 'agy-cli', 'isolation': 'sandbox_and_stream_audit'},
        ]
        seen = [set() for _ in range(5)]
        for n in (1, 2):
            p = jury.read(r / f'{n}-idea.json')
            for i, c in enumerate(p['cards'].values()):
                seen[i].add(c['gap'])
            prompt1 = jury.build_judge_prompt(r, n, 'idea', field_profile='Quantitative empirical')
            for term in ('Secret', 'Brand', 'VenueX', 'candidate', 'measured', 'private'):
                self.assertNotIn(term, str(p))
                self.assertNotIn(term, prompt1)
            v1 = ballot(r, n, 'idea', range(5), recognition=f'Suspected Paper-{n}', recognized_cards=['A'])
            jury.submit(r, n, v1, judge=judges[n - 1], allow_unknown=False)
            self.assertFalse((r / f'{n}-results.json').exists())
            with self.assertRaisesRegex(ValueError, 'lock all three Phase-1'):
                jury.build_judge_prompt(r, n, 'results', stateless=True)

        p3 = jury.read(r / '3-idea.json')
        for i, c in enumerate(p3['cards'].values()):
            seen[i].add(c['gap'])
        jury.submit(r, 3, ballot(r, 3, 'idea', range(5)), judge=judges[2], allow_unknown=False)
        self.assertTrue(all(len(x) == 3 for x in seen))
        for n in (1, 2, 3):
            self.assertTrue((r / f'{n}-results.json').exists())

        prompt2 = jury.build_judge_prompt(r, 1, 'results', stateless=True)
        prior_section = prompt2.split('Current Phase-2 evidence packet:')[0]
        ranking_section = prior_section.split('Your locked Phase-1 ranking:')[1]
        self.assertNotIn('Suspected Paper-1', prior_section)
        self.assertNotIn('recognized_cards', prior_section)
        self.assertNotIn('"reasons"', ranking_section)
        self.assertNotIn('item 0', ranking_section)

        with self.assertRaisesRegex(ValueError, 'must match phase-1'):
            jury.submit(r, 1, ballot(r, 1, 'results', reversed(range(5))), judge={'model': 'other', 'family': 'xai', 'via': 'cmd'})

        for n in (1, 2, 3):
            jury.submit(r, n, ballot(r, n, 'results', reversed(range(5))), judge=judges[n - 1], allow_unknown=False)

        rep = jury.report(r)
        self.assertEqual(rep['idea']['ranking'][0]['role'], 'candidate')
        self.assertEqual(rep['results']['ranking'][-1]['role'], 'candidate')
        self.assertEqual(rep['results']['panel']['diversity'], 'full-cross-model')
        self.assertEqual(rep['idea']['agreement']['kendall_w'], 1.0)
        self.assertEqual(len(rep['mode_shift']['flipped_pairs']), 4)

    def test_profile_allowlist_leaks_hedging_and_balance(self):
        row = jury.resolve_profile('Quantitative empirical')
        self.assertIn('**Quantitative Empirical**', row)
        self.assertEqual(jury.resolve_profile(row), row)
        self.assertEqual(jury.resolve_profile(''), '')
        with self.assertRaisesRegex(ValueError, 'fields.md'):
            jury.resolve_profile('Computational & Engineering Experiments + source-free streaming realism')

        for bad in ('中稿', 'accepted at the conference', 'bioRxiv', 'Brand4', 'VenueX', '8.2%', 'TBD', 'use either A or B', 'three coupled modules'):
            d = sample()
            d['cards'][0]['text']['gap'] += ' ' + bad
            with self.assertRaises(ValueError, msg=bad):
                jury.validate(d)

        # Domain-normal negative controls pass.
        ok = sample()
        for c in ok['cards']:
            c['text']['problem'] = 'Cross-modal decoding of EEG or MEG under accepted norms.'
        jury.validate(ok)

        # 1.15x length cap rejects 1.18x imbalance.
        tight = sample()
        base = len(''.join(tight['cards'][0]['text'].values()).replace(' ', ''))
        tight['cards'][0]['text']['why'] += ' ' + ('x' * int(base * 0.18))
        with self.assertRaisesRegex(ValueError, '1.15x'):
            jury.validate(tight)

    def test_candidate_audit_logs_and_ties_recognition(self):
        d = sample('results')
        d['evaluation_role'] = 'fresh_confirm'
        with self.assertRaisesRegex(ValueError, 'candidate_audit'):
            jury.validate(d)

        fail_log = self.runpath.parent / 'FAIL.log'
        fail_log.write_text('Check failed.\nVERDICT: FAIL\n', encoding='utf-8')
        d['candidate_audit'] = {'verdict': 'PASS', 'source_author': 'independent-verifier', 'audit_logs': [str(fail_log)]}
        with self.assertRaisesRegex(ValueError, 'final VERDICT: FAIL'):
            jury.prepare(d, self.runpath)

        d['candidate_audit']['source_author'] = 'coordinator'
        with self.assertRaisesRegex(ValueError, 'independent read-only verifier'):
            jury.validate(d)

        pass_log = self.runpath.parent / 'PASS.log'
        pass_log.write_text('All matched.\nVERDICT: PASS\n', encoding='utf-8')
        d['candidate_audit'] = {'verdict': 'PASS', 'source_author': 'independent-verifier', 'audit_logs': [str(pass_log)]}
        jury.prepare(d, self.runpath, verification_extra={'editor_model': 'gemini-4-neon-high', 'redteam_model': 'gemini-helium-high', 'redteam_verified': True})
        for ph in ('idea', 'results'):
            for n in (1, 2, 3):
                rec = 'A, B, C look familiar' if (ph == 'idea' and n == 1) else '无'
                rc = ['A', 'B', 'C'] if (ph == 'idea' and n == 1) else []
                jury.submit(
                    self.runpath, n, ballot(self.runpath, n, ph, range(5), recognition=rec, recognized_cards=rc),
                    judge={'model': f'm{n}', 'family': ('openai', 'google', 'anthropic')[n - 1], 'via': 'cli'},
                    allow_unknown=False,
                )
        rep = jury.report(self.runpath)
        self.assertTrue(rep['idea']['recognition_summary']['elimination_risk'])
        self.assertEqual(rep['workflow']['candidate_audit_verdict'], 'PASS')
        self.assertEqual(rep['workflow']['audit_logs_verified'], [str(pass_log)])
        self.assertTrue(rep['workflow']['redteam_verified'])
        self.assertEqual(rep['workflow']['editor_model'], 'gemini-4-neon-high')
        self.assertEqual(rep['workflow']['redteam_model'], 'gemini-helium-high')

    def test_shared_reference_check_and_swapped_vote_guard(self):
        d1 = sample()
        d2 = copy.deepcopy(d1)
        d2['cards'][0]['title'] = 'Secret Candidate B'
        d2['cards'][0]['text']['insight'] = 'insight content about candidate B'
        self.assertTrue(jury.check_shared_references([d1, d2])['ok'])

        d2['cards'][2]['text']['gap'] += '!'
        with self.assertRaisesRegex(ValueError, 'do not match'):
            jury.check_shared_references([d1, d2])

        jury.prepare(d1, self.runpath)
        for n in (1, 2, 3):
            jury.submit(self.runpath, n, ballot(self.runpath, n, 'idea', range(5)))
        (self.runpath / '1-idea.vote.json').write_bytes((self.runpath / '2-idea.vote.json').read_bytes())
        with self.assertRaisesRegex(ValueError, 'wrong ticket'):
            jury.report(self.runpath)
