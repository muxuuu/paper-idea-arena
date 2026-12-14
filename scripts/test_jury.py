"""Run with: python3 -B -m unittest discover -s scripts"""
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
        c = dict(
            role='candidate' if i == 0 else 'reference',
            title=f'Secret {i}',
            aliases=[f'Brand{i}'],
            source='private locator',
            text=text,
        )
        if i:
            flag = 'verified_main' if venue_type == 'conference' else 'verified_published'
            c.update(
                venue='VenueX',
                year=2025,
                proof=f'https://example.org/{i}',
                match='same task',
                **{flag: True},
            )
        cards.append(c)
    return dict(mode=mode, venue_type=venue_type, workflow_tier=tier, cards=cards, venues=['VenueX'])


def ballot(run, n, phase, order, recognition='None', recognized_cards=None):
    p = jury.read(run / f'{n}-{phase}.json')
    perm = jury.read(run / 'private.json')['orders'][n - 1]
    out = dict(
        ticket=p['ticket'],
        phase=phase,
        order=[jury.LABELS[perm.index(i)] for i in order],
        reasons={k: f'item {i}' for k, i in zip(jury.LABELS, perm)},
        recognition=recognition,
    )
    if recognized_cards is not None:
        out['recognized_cards'] = list(recognized_cards)
    return out


class JuryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runpath = Path(tmp.name) / 'new'

    def test_unified_phase2_unlock_stateless_redaction_and_judge_guard(self):
        r = self.runpath
        jury.prepare(sample('results'), r)
        with self.assertRaises(FileExistsError):
            jury.prepare(sample(), r)
        seen = [set() for _ in range(5)]
        judges = [
            dict(model='gpt-5.4', family='openai', via='codex-cli', isolation='sandbox_workdir'),
            dict(model='claude-opus-4', family='anthropic', via='claude-cli', isolation='tool_disabled'),
            dict(model='gemini-2.5-pro', family='google', via='gemini-cli', isolation='prompt_and_workdir'),
        ]

        # Phase 1: submit rounds 1 and 2 -> Phase-2 packets must NOT unlock yet!
        for n in (1, 2):
            p = jury.read(r / f'{n}-idea.json')
            for i, c in enumerate(p['cards'].values()):
                self.assertEqual(set(c), set(jury.STORY))
                seen[i].add(c['gap'])
            prompt1 = jury.build_judge_prompt(r, n, 'idea', field_profile='Quantitative empirical')
            for term in ('Secret', 'Brand', 'VenueX', 'candidate', 'measured', 'private'):
                self.assertNotIn(term, str(p))
                self.assertNotIn(term, prompt1)
            v1 = ballot(r, n, 'idea', range(5), recognition=f'Suspected FamousPaper-{n}', recognized_cards=['A'])
            jury.submit(r, n, v1, judge=judges[n - 1])
            self.assertFalse((r / f'{n}-results.json').exists())
            with self.assertRaisesRegex(ValueError, 'lock all three Phase-1'):
                jury.build_judge_prompt(r, n, 'results', stateless=True)

        # Locking round 3 unlocks ALL three Phase-2 evidence packets simultaneously.
        p3 = jury.read(r / '3-idea.json')
        for i, c in enumerate(p3['cards'].values()):
            seen[i].add(c['gap'])
        jury.submit(r, 3, ballot(r, 3, 'idea', range(5)), judge=judges[2])
        self.assertTrue(all(len(x) == 3 for x in seen))
        for n in (1, 2, 3):
            self.assertTrue((r / f'{n}-results.json').exists())
            p = jury.read(r / f'{n}-idea.json')
            data = jury.read(r / f'{n}-results.json')
            for k, c in data['cards'].items():
                self.assertEqual(set(c), set(jury.DATA))
                self.assertEqual(c['results'][-2], p['cards'][k]['gap'][-1])

        # Stateless Phase-2 prompt must strip Phase-1 recognition notes so named papers do not anchor Phase 2.
        prompt2 = jury.build_judge_prompt(r, 1, 'results', stateless=True)
        self.assertIn(jury.read(r / '1-idea.json')['ticket'], prompt2)
        self.assertIn(jury.read(r / '1-results.json')['ticket'], prompt2)
        prior_section = prompt2.split('Current Phase-2 evidence packet:')[0]
        self.assertNotIn('FamousPaper-1', prior_section)
        self.assertNotIn('recognized_cards', prior_section)
        self.assertNotIn('"recognition"', prior_section)

        # Phase-2 judge identity guard: omitting metadata or swapping family must fail.
        with self.assertRaisesRegex(ValueError, 'must match phase-1'):
            jury.verify_phase2_judge(r, 1, None)
        with self.assertRaisesRegex(ValueError, 'must match phase-1'):
            jury.submit(r, 1, ballot(r, 1, 'results', reversed(range(5))), judge=None)
        with self.assertRaisesRegex(ValueError, 'must match phase-1'):
            jury.submit(
                r,
                1,
                ballot(r, 1, 'results', reversed(range(5))),
                judge=dict(model='other', family='xai', via='custom-cmd'),
            )

        for n in (1, 2, 3):
            jury.submit(r, n, ballot(r, n, 'results', reversed(range(5))), judge=judges[n - 1])

        summary = jury.report(r)
        self.assertEqual(summary['idea']['ranking'][0]['role'], 'candidate')
        self.assertEqual(summary['results']['ranking'][-1]['role'], 'candidate')
        self.assertEqual(summary['results']['panel']['diversity'], 'full-cross-model')
        self.assertEqual(summary['results']['panel']['distinct_families'], 3)
        self.assertEqual(
            summary['results']['panel']['isolation_levels'],
            ['prompt_and_workdir', 'sandbox_workdir', 'tool_disabled'],
        )
        self.assertEqual(summary['idea']['agreement']['kendall_w'], 1.0)
        self.assertEqual(len(summary['mode_shift']['flipped_pairs']), 4)

    def test_ties_custom_family_exclusion_and_single_round_elimination_risk(self):
        r = self.runpath
        jury.prepare(sample(tier='light'), r)
        orders = [[0, 1, 2, 3, 4], [0, 1, 2, 3, 4], [2, 3, 1, 4, 0]]
        # Only round 1 flagged recognition, BUT recognized 3 cards in a single round -> elimination_risk!
        jury.submit(
            r,
            1,
            ballot(r, 1, 'idea', orders[0], recognition='A, B, C look familiar', recognized_cards=['A', 'B', 'C']),
            judge=dict(model='gpt-5.4', family='openai', via='codex-cli'),
        )
        jury.submit(
            r,
            2,
            ballot(r, 2, 'idea', orders[1], recognition='无', recognized_cards=[]),
            judge=dict(model='claude-opus-4', family='anthropic', via='claude-cli'),
        )
        # 'custom' family MUST NOT count as a 3rd model family!
        # Explanatory "None. No specific paper..." with empty recognized_cards must NOT false-flag!
        jury.submit(
            r,
            3,
            ballot(
                r,
                3,
                'idea',
                orders[2],
                recognition='None. No specific published work was recognized from the cards.',
                recognized_cards=[],
            ),
            judge=dict(model='wrapper', family='custom', via='custom-cmd'),
        )
        out = jury.report(r)
        self.assertEqual(out['workflow']['workflow_tier'], 'light')
        self.assertEqual(out['idea']['panel']['distinct_families'], 2)
        self.assertEqual(out['idea']['panel']['diversity'], 'partial-cross-model')
        self.assertEqual(out['idea']['panel']['unknown_family_rounds'], [3])
        rec_sum = out['idea']['recognition_summary']
        self.assertEqual(rec_sum['flagged_rounds'], 1)
        self.assertEqual(rec_sum['max_cards_in_round'], 3)
        self.assertTrue(rec_sum['elimination_risk'])

        rows = {x['title']: x for x in out['idea']['ranking']}
        self.assertEqual(rows['Secret 0']['ranks'], [1, 1, 5])
        self.assertEqual(rows['Secret 1']['candidate_wins'], 2)
        self.assertEqual(rows['Secret 0']['place'], rows['Secret 1']['place'])
        self.assertEqual(rows['Secret 3']['place'], 4)

    def test_swapped_vote_files_and_bad_ballot(self):
        r = self.runpath
        jury.prepare(sample(), r)
        v = ballot(r, 1, 'idea', range(5))
        for bad in [
            dict(v, order=list('AABCD')),
            dict(v, reasons={}),
            dict(v, phase='results'),
            dict(v, recognized_cards=['A', 'A']),
            dict(v, recognized_cards=['Z']),
        ]:
            with self.assertRaises(ValueError):
                jury.submit(r, 1, bad)
        with self.assertRaises(ValueError):
            jury.submit(r, 2, v)
        self.assertFalse(list(r.glob('*.vote.json')))

        for n in range(1, 4):
            jury.submit(r, n, ballot(r, n, 'idea', range(5)))
        (r / '1-idea.vote.json').write_bytes((r / '2-idea.vote.json').read_bytes())
        with self.assertRaisesRegex(ValueError, 'wrong ticket'):
            jury.report(r)

    def test_composition_and_journal_separation(self):
        for change in [
            dict(role='candidate'),
            dict(role='rejected'),
            dict(verified_main=False),
            dict(venue='Workshop'),
            dict(title='Secret 2'),
            dict(proof='https://example.org/2'),
        ]:
            d = sample()
            d['cards'][1].update(change)
            with self.assertRaises(ValueError):
                jury.validate(d)

        d = sample('results', venue_type='conference')
        d['venue_type'] = 'journal'
        with self.assertRaises(ValueError):
            jury.validate(d)
        for c in d['cards'][1:]:
            c['verified_published'] = c.pop('verified_main')
        jury.prepare(d, self.runpath)
        for n in (1, 2, 3):
            jury.submit(self.runpath, n, ballot(self.runpath, n, 'idea', range(5)))
        for n in (1, 2, 3):
            jury.submit(self.runpath, n, ballot(self.runpath, n, 'results', range(5)))
        self.assertEqual(jury.report(self.runpath)['results']['ranking'][0]['role'], 'candidate')

    def test_regex_precision_and_no_false_positives(self):
        must_reject = [
            '中稿',
            'accepted at the conference',
            'rejected paper from track',
            'published in a top journal',
            'bioRxiv',
            'doi: 10.1234/xyz',
            'Candidate Study',
            'virgin blind test',
            '处女盲测',
            'Brand4',
            'Secret 3',
            'VenueX',
            '实测',
            '计划在',
            'will evaluate',
            '8.2%',
            'p < 0.01',
            'F1=0.91',
            'AUROC 为0.98',
            '曲线下面积由0.711升至0.756',
            'TBD',
            '待定',
            '备选方案',
            'use either adversarial alignment or conditional independence',
            '采用站点对抗或条件独立去偏',
            'could alternatively use',
        ]
        for leak in must_reject:
            d = sample()
            d['cards'][0]['text']['gap'] += ' ' + leak
            with self.assertRaises(ValueError, msg=f'failed to reject leak: {leak}'):
                jury.validate(d)

        # Negative controls: domain-normal scientific phrases (incl. clinical preregistered RCT) must pass.
        must_allow = [
            'Social interventions reshape accepted norms across classrooms.',
            'Classical tests examine whether the rejected null hypothesis holds.',
            'Cross-modal decoding of EEG or MEG recordings under noise.',
            'A preregistered randomized trial evaluates clinical interventions.',
        ]
        for phrase in must_allow:
            ok = sample()
            for c in ok['cards']:
                c['text']['problem'] = phrase
            jury.validate(ok)

        # Tightened 1.15x length cap: 1.17x imbalance must now fail, 1.10x must pass.
        tight = sample()
        base_len = len(''.join(tight['cards'][0]['text'].values()).replace(' ', ''))
        tight['cards'][0]['text']['why'] += ' ' + ('x' * int(base_len * 0.18))
        with self.assertRaisesRegex(ValueError, '1.15x'):
            jury.validate(tight)

        # Recognition exception guard: "None for A-D, except E looks like Paper X" must still flag!
        self.assertFalse(jury._is_no_recognition('None for A-D, except E looks like Paper X', []))
        self.assertTrue(jury._is_no_recognition('None. No specific work recognized.', []))
        self.assertTrue(jury._is_no_recognition('无，未识别出具体论文。', []))
        self.assertFalse(jury._is_no_recognition('无，但疑似对应某顶会论文', []))

    def test_shared_reference_check_strict_conditions(self):
        d1 = sample()
        d2 = copy.deepcopy(d1)
        d2['cards'][0]['title'] = 'Secret Candidate B'
        d2['cards'][0]['aliases'] = ['BrandB']
        d2['cards'][0]['text']['insight'] = 'insight content about candidate B'
        res = jury.check_shared_references([d1, d2])
        self.assertTrue(res['ok'])

        # Duplicate candidate story text (only title changed) must fail.
        dup_story = copy.deepcopy(d1)
        dup_story['cards'][0]['title'] = 'Renamed Same Story'
        with self.assertRaisesRegex(ValueError, 'candidate card texts must be distinct'):
            jury.check_shared_references([d1, dup_story])

        # Mismatched workflow tier or venue_type must fail.
        diff_tier = copy.deepcopy(d2)
        diff_tier['workflow_tier'] = 'light'
        with self.assertRaisesRegex(ValueError, 'conditions'):
            jury.check_shared_references([d1, diff_tier])

        # Mutated reference text must fail.
        d2['cards'][2]['text']['gap'] += '!'
        with self.assertRaisesRegex(ValueError, 'do not match'):
            jury.check_shared_references([d1, d2])

    def test_historical_cues_and_negative_control(self):
        for cue in (
            'couples three end-to-end modules',
            'couples three trainable modules',
            'three coupled modules',
            '三个耦合模块',
        ):
            self.assertTrue(jury.CUE.search(cue))
        self.assertFalse(jury.CUE.search('The encoder separates polling from event arrivals.'))
        jury.validate(sample())
