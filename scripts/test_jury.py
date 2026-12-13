"""Run with python3 -B -m unittest discover -s scripts."""
import tempfile
import unittest
from pathlib import Path

import jury


def sample(mode='idea'):
    cards = []
    for i in range(5):
        text = {k: f'{k} content about item {i}' for k in jury.STORY}
        if mode == 'results':
            text.update({k: f'{k} measured 8{i}%' for k in jury.DATA})
        c = dict(role='candidate' if i == 0 else 'reference', title=f'Secret {i}',
                 aliases=[f'Brand{i}'], source='private locator', text=text)
        if i:
            c.update(venue='VenueX', year=2025, verified_main=True,
                     proof=f'https://example.org/{i}', match='same task')
        cards.append(c)
    return dict(mode=mode, cards=cards, venues=['VenueX'])


def ballot(run, n, phase, order):
    p = jury.read(run/f'{n}-{phase}.json')
    perm = jury.read(run/'private.json')['orders'][n-1]
    return dict(ticket=p['ticket'], phase=phase,
                order=[jury.LABELS[perm.index(i)] for i in order],
                reasons={k: f'item {i}' for k, i in zip(jury.LABELS, perm)}, recognition='无')


class JuryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runpath = Path(tmp.name)/'new'

    def test_stages_and_separation(self):
        r = self.runpath
        jury.prepare(sample('results'), r)
        with self.assertRaises(FileExistsError):
            jury.prepare(sample(), r)
        seen = [set() for _ in range(5)]
        for n in (1, 2, 3):
            p = jury.read(r/f'{n}-idea.json')
            for i, c in enumerate(p['cards'].values()):
                self.assertEqual(set(c), set(jury.STORY))
                seen[i].add(c['gap'])
            self.assertFalse((r/f'{n}-results.json').exists())
            for term in ('Secret', 'Brand', 'VenueX', 'candidate', 'measured', 'private'):
                self.assertNotIn(term, str(p))
            vote = ballot(r, n, 'idea', range(5))
            jury.submit(r, n, vote)
            with self.assertRaises(FileExistsError):
                jury.submit(r, n, vote)
            data = jury.read(r/f'{n}-results.json')
            for k, c in data['cards'].items():
                self.assertEqual(set(c), set(jury.DATA))
                self.assertEqual(c['results'][-2], p['cards'][k]['gap'][-1])
            with self.assertRaises(FileNotFoundError):
                jury.report(r)
            jury.submit(r, n, ballot(r, n, 'results', reversed(range(5))))
        self.assertTrue(all(len(x) == 3 for x in seen))
        summary = jury.report(r)
        self.assertEqual(summary['idea']['ranking'][0]['role'], 'candidate')
        self.assertEqual(summary['results']['ranking'][-1]['role'], 'candidate')

    def test_ties_votes_and_unblinding(self):
        r = self.runpath
        jury.prepare(sample(), r)
        orders = [[0,1,2,3,4], [0,1,2,3,4], [2,3,1,4,0]]
        for n, order in enumerate(orders, 1):
            jury.submit(r, n, ballot(r, n, 'idea', order))
            self.assertFalse((r/f'{n}-results.json').exists())
        out = jury.report(r)
        self.assertEqual(list(out), ['idea'])
        rows = {x['title']: x for x in out['idea']['ranking']}
        self.assertEqual(rows['Secret 0']['ranks'], [1,1,5])
        self.assertEqual(rows['Secret 1']['candidate_wins'], 2)
        self.assertEqual(rows['Secret 0']['place'], rows['Secret 1']['place'])
        self.assertEqual(rows['Secret 2']['reasons'], ['item 2']*3)
        self.assertEqual(rows['Secret 3']['place'], 4)

    def test_swapped_vote_files(self):
        r = self.runpath
        jury.prepare(sample(), r)
        for n in range(1, 4):
            jury.submit(r, n, ballot(r, n, 'idea', range(5)))
        (r/'1-idea.vote.json').write_bytes((r/'2-idea.vote.json').read_bytes())
        with self.assertRaisesRegex(ValueError, 'wrong ticket'):
            jury.report(r)

    def test_bad_ballot(self):
        r = self.runpath
        jury.prepare(sample(), r)
        v = ballot(r, 1, 'idea', range(5))
        for bad in [dict(v, order=list('AABCD')), dict(v, reasons={}), dict(v, phase='results')]:
            with self.assertRaises(ValueError):
                jury.submit(r, 1, bad)
        with self.assertRaises(ValueError):
            jury.submit(r, 2, v)
        self.assertFalse(list(r.glob('*.vote.json')))

    def test_composition(self):
        for change in [dict(role='candidate'), dict(role='rejected'), dict(verified_main=False),
                       dict(venue='Workshop'), dict(title='Secret 2'), dict(proof='https://example.org/2')]:
            d = sample()
            d['cards'][1].update(change)
            with self.assertRaises(ValueError):
                jury.validate(d)
        for d in [sample(), sample('results')]:
            d['cards'].pop()
            with self.assertRaises(ValueError):
                jury.validate(d)

    def test_journal_evidence_and_track_separation(self):
        d = sample('results')
        d['venue_type'] = 'journal'
        with self.assertRaises(ValueError):
            jury.validate(d)
        for c in d['cards'][1:]:
            c['verified_published'] = c.pop('verified_main')
        jury.prepare(d, self.runpath)
        for n in (1, 2, 3):
            for phase in ('idea', 'results'):
                jury.submit(self.runpath, n, ballot(self.runpath, n, phase, range(5)))
        self.assertEqual(jury.report(self.runpath)['results']['ranking'][0]['role'], 'candidate')
        d['cards'][1]['verified_main'] = True
        with self.assertRaises(ValueError):
            jury.validate(d)
        d['venue_type'] = 'conference'
        with self.assertRaises(ValueError):
            jury.validate(d)

    def test_leaks_and_modes(self):
        for leak in ['中稿', 'ICLR', 'Brand4', 'Secret 3', 'VenueX', '实测', '计划在', '8.2%', '曲线下面积由0.711升至0.756']:
            d = sample()
            d['cards'][0]['text']['gap'] += ' ' + leak
            with self.assertRaises(ValueError):
                jury.validate(d)
        d = sample()
        d['cards'][0]['text']['plan'] = 'secret'
        with self.assertRaises(ValueError):
            jury.validate(d)
        d = sample('results')
        del d['cards'][2]['text']['limits']
        with self.assertRaises(ValueError):
            jury.validate(d)
        d = sample()
        d['cards'][1]['text']['why'] *= 4
        with self.assertRaises(ValueError):
            jury.validate(d)

    def test_historical_cues_and_negative_control(self):
        # Historical blind cards revealed their origin through module counts.
        for cue in ('couples three end-to-end modules', 'couples three trainable modules',
                    'three coupled modules'):
            self.assertTrue(jury.CUE.search(cue))
        self.assertFalse(jury.CUE.search('The encoder separates polling from event arrivals.'))
        jury.validate(sample())
