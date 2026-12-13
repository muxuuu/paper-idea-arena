"""Offline tests for scripts/verify_refs.py using mocked HTTP fetchers."""
import json
import unittest

import verify_refs


class VerifyRefsTest(unittest.TestCase):
    def test_preprint_servers_rejected_immediately(self):
        for url in (
            'https://arxiv.org/abs/2501.00001',
            'https://www.biorxiv.org/content/10.1101/2025.01.01.123456v1',
            'https://medrxiv.org/content/10.1101/2025.01.01.123456v1',
            'https://papers.ssrn.com/sol3/papers.cfm?abstract_id=12345',
            'https://osf.io/preprints/psyarxiv/abcde',
        ):
            res = verify_refs.verify_reference(dict(proof=url, title='Test Paper'))
            self.assertEqual(res['status'], 'FAIL', url)
            self.assertIn('preprint_server_not_allowed', res['reasons'])

    def test_doi_extraction_preserves_balanced_parens_and_strips_suffixes(self):
        self.assertEqual(
            verify_refs.extract_doi('https://doi.org/10.1234/test(01)'),
            '10.1234/test(01)',
        )
        self.assertEqual(
            verify_refs.extract_doi('https://publisher.org/doi/10.1234/abc.2025/full'),
            '10.1234/abc.2025',
        )
        self.assertEqual(
            verify_refs.extract_doi('(see https://doi.org/10.1234/abc).'),
            '10.1234/abc',
        )

    def test_openreview_underscore_rejections_and_bare_submissions(self):
        def make_fetcher(venue, venueid='', title='Sparse Alignment for Sensor Streams'):
            body = json.dumps({
                'notes': [{
                    'content': {
                        'title': {'value': title},
                        'venue': {'value': venue},
                        'venueid': {'value': venueid},
                    }
                }]
            })
            return lambda url, **_kw: (200, url, body)

        ok = verify_refs.verify_reference(
            dict(
                proof='https://openreview.net/forum?id=abc123',
                title='Sparse Alignment for Sensor Streams',
                venue='ICLR',
                year=2025,
            ),
            venue_type='conference',
            fetcher=make_fetcher('ICLR 2025 Poster', 'ICLR.cc/2025/Conference'),
        )
        self.assertEqual(ok['status'], 'PASS')

        # Underscore venueids previously bypassed \b word boundary!
        for bad_venue, bad_vid in [
            ('', 'ICLR.cc/2025/Conference/Rejected_Submission'),
            ('', 'ICLR.cc/2025/Conference/Withdrawn_Submission'),
            ('', 'ICLR.cc/2025/Conference/Submission'),
            ('ICLR 2025 Conference Withdrawn Submission', 'ICLR.cc/2025/Conference/Withdrawn_Submission'),
            ('NeurIPS 2025 Workshop on Biosignals', 'NeurIPS.cc/2025/Workshop/Bio'),
        ]:
            res = verify_refs.verify_reference(
                dict(proof='https://openreview.net/forum?id=bad1', title='Sparse Alignment'),
                venue_type='conference',
                fetcher=make_fetcher(bad_venue, bad_vid),
            )
            self.assertEqual(res['status'], 'FAIL', f'must reject {(bad_venue, bad_vid)}')

    def test_crossref_updated_by_retraction_dataset_and_year_venue_checks(self):
        def journal_fetcher(url, **_kw):
            if 'api.crossref.org' in url:
                return 200, url, json.dumps({
                    'message': {
                        'type': 'journal-article',
                        'title': ['Causal Effects of Peer Feedback in Classrooms'],
                        'container-title': ['Nature Human Behaviour'],
                        'issued': {'date-parts': [[2025]]},
                    }
                })
            if 'api.openalex.org' in url:
                return 200, url, json.dumps({'is_retracted': False, 'type': 'article'})
            return 404, url, ''

        ok = verify_refs.verify_reference(
            dict(
                proof='https://doi.org/10.1038/s41562-025-00001-x',
                title='Causal Effects of Peer Feedback in Classrooms',
                venue='Nature Human Behaviour',
                year=2025,
            ),
            venue_type='journal',
            fetcher=journal_fetcher,
        )
        self.assertEqual(ok['status'], 'PASS')

        # Major year mismatch (claimed 2025 vs official 2015) -> FAIL!
        wrong_year = verify_refs.verify_reference(
            dict(
                proof='https://doi.org/10.1038/s41562-025-00001-x',
                title='Causal Effects of Peer Feedback in Classrooms',
                venue='Nature Human Behaviour',
                year=2015,
            ),
            venue_type='journal',
            fetcher=journal_fetcher,
        )
        self.assertEqual(wrong_year['status'], 'FAIL')
        self.assertTrue(any('year_mismatch' in r for r in wrong_year['reasons']))

        # Wrong venue -> MANUAL_CHECK!
        wrong_venue = verify_refs.verify_reference(
            dict(
                proof='https://doi.org/10.1038/s41562-025-00001-x',
                title='Causal Effects of Peer Feedback in Classrooms',
                venue='ICLR',
                year=2025,
            ),
            venue_type='journal',
            fetcher=journal_fetcher,
        )
        self.assertEqual(wrong_venue['status'], 'MANUAL_CHECK')

        # Crossref dataset type -> FAIL!
        def dataset_fetcher(url, **_kw):
            if 'api.crossref.org' in url:
                return 200, url, json.dumps({'message': {'type': 'dataset', 'title': ['Raw Data']}})
            return 404, url, ''

        ds = verify_refs.verify_reference(
            dict(proof='https://doi.org/10.5281/zenodo.1234', title='Raw Data'),
            fetcher=dataset_fetcher,
        )
        self.assertEqual(ds['status'], 'FAIL')

        # Crossref `updated-by` retraction on original paper (even when OpenAlex fails) -> FAIL!
        def updated_by_retracted_fetcher(url, **_kw):
            if 'api.crossref.org' in url:
                return 200, url, json.dumps({
                    'message': {
                        'type': 'journal-article',
                        'title': ['Original Paper Later Retracted'],
                        'container-title': ['Journal X'],
                        'updated-by': [{'type': 'retraction', 'label': 'Retraction', 'DOI': '10.1000/ret'}],
                    }
                })
            return 429, url, ''

        ret = verify_refs.verify_reference(
            dict(proof='https://doi.org/10.1000/orig', title='Original Paper Later Retracted'),
            fetcher=updated_by_retracted_fetcher,
        )
        self.assertEqual(ret['status'], 'FAIL')
        self.assertIn('crossref_retraction_update', ret['reasons'])

    def test_no_false_positives_on_404_with_doi_antibot_200_or_doi_unavailable(self):
        # 404 proof URL even with a separate valid DOI must FAIL!
        def dead_proof_valid_doi(url, **_kw):
            if 'example.org/dead' in url:
                return 404, url, ''
            if 'api.crossref.org' in url:
                return 200, url, json.dumps({'message': {'type': 'journal-article', 'title': ['Valid']}})
            return 200, url, json.dumps({'is_retracted': False, 'type': 'article'})

        res404 = verify_refs.verify_reference(
            dict(proof='https://example.org/dead', doi='10.1000/valid', title='Valid'),
            fetcher=dead_proof_valid_doi,
        )
        self.assertEqual(res404['status'], 'FAIL')

        # HTTP 200 anti-bot stub page with no bibliographic metadata must be MANUAL_CHECK (never PASS)!
        stub_html = '<html><head><title>Just a moment...</title></head><body>Enable JS</body></html>'
        stub = verify_refs.verify_reference(
            dict(proof='https://publisher.org/article/1', title='Some Paper'),
            fetcher=lambda url, **_kw: (200, url, stub_html),
        )
        self.assertEqual(stub['status'], 'MANUAL_CHECK')
        self.assertIn('missing_bibliographic_metadata', stub['reasons'])

        # HTML with citation_doi where Crossref=503 & OpenAlex=429 must propagate MANUAL_CHECK!
        html_with_doi = (
            '<html><head>'
            '<meta name="citation_title" content="Residual State Updates">'
            '<meta name="citation_doi" content="10.1000/test">'
            '</head></html>'
        )

        def flaky_apis(url, **_kw):
            if 'api.crossref.org' in url:
                return 503, url, ''
            if 'api.openalex.org' in url:
                return 429, url, ''
            return 200, url, html_with_doi

        flaky = verify_refs.verify_reference(
            dict(proof='https://proceedings.mlr.press/v235/example.html', title='Residual State Updates'),
            fetcher=flaky_apis,
        )
        self.assertEqual(flaky['status'], 'MANUAL_CHECK')

        # Empty inputs must fail cleanly.
        with self.assertRaises(ValueError):
            verify_refs.verify_deck({'cards': []})
        with self.assertRaises(ValueError):
            verify_refs.verify_deck({})
