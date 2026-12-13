"""Optional zero-dependency cross-disciplinary reference verifier.

Checks official publication URLs across conferences and journals using public
metadata endpoints (OpenReview, Crossref, OpenAlex) and Highwire HTML meta tags.
Separately checks URL reachability, positive publication identity/type, venue,
year, and retraction status. Marks anti-bot / ambiguous responses as
MANUAL_CHECK instead of bypassing access controls or falsely passing.
"""
import argparse
import html.parser
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PREPRINT_HOSTS = {
    'arxiv.org',
    'export.arxiv.org',
    'biorxiv.org',
    'medrxiv.org',
    'chemrxiv.org',
    'ssrn.com',
    'papers.ssrn.com',
    'researchsquare.com',
    'techrxiv.org',
    'psyarxiv.com',
    'socarxiv.com',
    'eartharxiv.org',
    'engrxiv.org',
}
DOI_HOSTS = {'doi.org', 'dx.doi.org'}
DOI_RE = re.compile(r'(10\.\d{4,9}/[^\s"\'<>?#]+)')
DOI_TAIL_SUFFIX = re.compile(r'/(?:full|abstract|pdf|html|epdf|meta|references)$', re.I)

# Non-alphanumeric boundary checks so OpenReview underscore IDs (e.g., Rejected_Submission) match.
OPENREVIEW_BAD = re.compile(
    r'(?<![a-z0-9])(?:rejected|withdrawn|desk[\s_-]*reject(?:ed)?|submitted|'
    r'under[\s_-]*review|blind[\s_-]*submission)(?![a-z0-9])',
    re.I,
)
OPENREVIEW_BARE_SUBMISSION = re.compile(r'(?:/|^)submission$', re.I)
OPENREVIEW_WORKSHOP = re.compile(r'(?<![a-z0-9])workshop(?![a-z0-9])', re.I)

CROSSREF_PUBLISHED_TYPES = {
    'journal-article',
    'proceedings-article',
    'book-chapter',
    'monograph',
}
CROSSREF_REJECTED_TYPES = {
    'posted-content',
    'dataset',
    'peer-review',
    'component',
    'erratum',
    'retraction',
    'reference-entry',
    'grant',
}
RETRACTION_TEXT = re.compile(
    r'\b(?:retracted\s+article|this\s+article\s+has\s+been\s+retracted|'
    r'retraction\s+notice|article\s+retracted)\b|^retracted\s*:',
    re.I,
)
STOPWORDS = {
    'a', 'an', 'the', 'of', 'for', 'in', 'on', 'to', 'with', 'via', 'and', 'or', 'by', 'from', 'at', 'as',
    'conference', 'proceedings', 'international', 'journal', 'annual', 'meeting', 'symposium', 'transactions',
}


class _MetaParser(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_title = False
        self.title_chunks = []
        self.meta = {}

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t == 'title':
            self.in_title = True
        elif t == 'meta':
            d = {k.lower(): (v or '') for k, v in attrs}
            name = (d.get('name') or d.get('property') or '').lower()
            content = d.get('content', '').strip()
            if name and content and name not in self.meta:
                self.meta[name] = content

    def handle_endtag(self, tag):
        if tag.lower() == 'title':
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title_chunks.append(data)

    @property
    def page_title(self):
        return ' '.join(''.join(self.title_chunks).split())


def default_fetch(url, accept='*/*', timeout=15, max_bytes=131072):
    req = urllib.request.Request(
        url,
        headers={
            'User-Agent': 'PaperIdeaArenaRefVerifier/2.1 (academic metadata check)',
            'Accept': accept,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(max_bytes)
            charset = resp.headers.get_content_charset() or 'utf-8'
            return resp.status, resp.geturl(), raw.decode(charset, errors='replace')
    except urllib.error.HTTPError as err:
        return err.code, url, ''
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        return 0, url, str(err)


def _strip_www(host):
    h = (host or '').casefold()
    return h[4:] if h.startswith('www.') else h


def _tokens(text):
    words = re.findall(r'[a-z0-9\u4e00-\u9fff]+', (text or '').casefold())
    return {w for w in words if len(w) > 1 and w not in STOPWORDS}


def title_overlap(claimed, observed):
    c_toks = _tokens(claimed)
    o_toks = _tokens(observed)
    if not c_toks or not o_toks:
        return None
    return round(len(c_toks & o_toks) / len(c_toks), 3)


def venue_compatible(claimed, observed):
    """Check whether claimed venue loosely matches observed container/venue title or acronym."""
    c_clean = (claimed or '').strip()
    o_clean = (observed or '').strip()
    if not c_clean or not o_clean:
        return True
    c_low, o_low = c_clean.casefold(), o_clean.casefold()
    if c_low in o_low or o_low in c_low:
        return True
    c_toks = _tokens(c_clean)
    o_toks = _tokens(o_clean)
    if c_toks and o_toks and (c_toks & o_toks):
        return True
    # Acronym match (e.g., ICML <-> International Conference on Machine Learning, ACL, JMLR)
    o_words = re.findall(r'[A-Za-z]+', o_clean)
    acronym_all = ''.join(w[0] for w in o_words).casefold()
    acronym_sig = ''.join(w[0] for w in o_words if w.casefold() not in {'of', 'on', 'in', 'the', 'and', 'for', 'to'}).casefold()
    c_alpha = re.sub(r'[^a-z]', '', c_low)
    if len(c_alpha) >= 2 and (c_alpha in acronym_all or c_alpha in acronym_sig):
        return True
    return False


def extract_doi(text):
    """Extract DOI while preserving balanced parentheses and stripping publisher path suffixes."""
    if not text:
        return None
    m = DOI_RE.search(text)
    if not m:
        return None
    doi = m.group(1)
    while doi and doi[-1] in '.,;':
        doi = doi[:-1]
    # Trim unmatched closing brackets/parens only.
    for open_ch, close_ch in (('(', ')'), ('[', ']'), ('{', '}')):
        while doi.endswith(close_ch) and doi.count(close_ch) > doi.count(open_ch):
            doi = doi[:-1]
    doi = DOI_TAIL_SUFFIX.sub('', doi)
    return doi or None


def is_preprint_url(url):
    u = urllib.parse.urlsplit(url)
    host = _strip_www(u.hostname)
    if host in PREPRINT_HOSTS:
        return True
    if host == 'osf.io' and '/preprints' in u.path.casefold():
        return True
    return False


def _or_val(content, key):
    val = content.get(key)
    if isinstance(val, dict):
        return str(val.get('value', '') or '').strip()
    return str(val or '').strip()


def _extract_year(text):
    m = re.search(r'\b(19\d{2}|20\d{2}|2100)\b', str(text or ''))
    return int(m.group(1)) if m else None


def _check_openreview(note_id, venue_type, fetcher, timeout):
    for base in ('https://api2.openreview.net/notes?id=', 'https://api.openreview.net/notes?id='):
        status, _, body = fetcher(base + urllib.parse.quote(note_id), accept='application/json', timeout=timeout)
        if status == 200 and body:
            try:
                data = json.loads(body)
            except json.JSONDecodeError:
                continue
            notes = data.get('notes') or []
            if not notes:
                continue
            content = notes[0].get('content') or {}
            title = _or_val(content, 'title')
            venue = _or_val(content, 'venue')
            venueid = _or_val(content, 'venueid')
            combined = f'{venue} | {venueid}'.strip(' |')
            if not venue and not venueid:
                return 'FAIL', ['openreview_missing_venue'], title, '', None
            # Reject explicit non-acceptance statuses in EITHER venue or venueid.
            if OPENREVIEW_BAD.search(venue) or OPENREVIEW_BAD.search(venueid):
                return 'FAIL', [f'openreview_not_accepted:{combined}'], title, combined, _extract_year(combined)
            # Reject bare Submission venueid (e.g., ICLR.cc/2025/Conference/Submission) without acceptance decision.
            if OPENREVIEW_BARE_SUBMISSION.search(venueid) or OPENREVIEW_BARE_SUBMISSION.search(venue):
                return 'FAIL', [f'openreview_bare_submission:{combined}'], title, combined, _extract_year(combined)
            if venue_type == 'conference' and (OPENREVIEW_WORKSHOP.search(venue) or OPENREVIEW_WORKSHOP.search(venueid)):
                return 'FAIL', [f'openreview_workshop_not_main:{combined}'], title, combined, _extract_year(combined)
            if not venue:
                # Only venueid present without human-readable accepted venue string -> verify manually.
                return 'MANUAL_CHECK', [f'openreview_venue_unconfirmed:{venueid}'], title, venueid, _extract_year(venueid)
            return 'PASS', ['openreview_verified'], title, venue, _extract_year(venue) or _extract_year(venueid)
    return 'MANUAL_CHECK', ['openreview_api_unavailable'], '', '', None


def _has_retraction_update(entries):
    for u in entries or []:
        if not isinstance(u, dict):
            continue
        blob = ' '.join(str(u.get(k, '')) for k in ('type', 'label', 'record-type')).casefold()
        if 'retract' in blob:
            return True
    return False


def _check_doi(doi, fetcher, timeout):
    reasons = []
    status = 'MANUAL_CHECK'
    official_title = ''
    official_venue = ''
    official_year = None
    quoted = urllib.parse.quote(doi, safe='')

    cr_code, _, cr_body = fetcher(
        f'https://api.crossref.org/works/{quoted}',
        accept='application/json',
        timeout=timeout,
    )
    if cr_code == 200 and cr_body:
        try:
            msg = (json.loads(cr_body) or {}).get('message') or {}
            ctype = (msg.get('type') or '').casefold()
            titles = msg.get('title') or []
            official_title = titles[0] if titles else ''
            containers = msg.get('container-title') or []
            official_venue = containers[0] if containers else ''
            for key in ('published-print', 'published-online', 'issued', 'published'):
                parts = (msg.get(key) or {}).get('date-parts') or []
                if parts and parts[0]:
                    official_year = parts[0][0]
                    break
            if ctype in CROSSREF_REJECTED_TYPES:
                return 'FAIL', [f'crossref_disallowed_type:{ctype}'], official_title, official_venue, official_year
            if RETRACTION_TEXT.search(official_title):
                return 'FAIL', ['crossref_retracted_title'], official_title, official_venue, official_year
            # Check BOTH updated-by (on the retracted paper) and update-to (on notices).
            if _has_retraction_update(msg.get('updated-by')) or _has_retraction_update(msg.get('update-to')):
                return 'FAIL', ['crossref_retraction_update'], official_title, official_venue, official_year
            relation = msg.get('relation') or {}
            if 'is-retracted-by' in relation:
                return 'FAIL', ['crossref_retracted_relation'], official_title, official_venue, official_year
            if ctype in CROSSREF_PUBLISHED_TYPES:
                status = 'PASS'
                reasons.append(f'crossref_verified:{ctype}')
            else:
                status = 'MANUAL_CHECK'
                reasons.append(f'crossref_unverified_type:{ctype or "unknown"}')
        except json.JSONDecodeError:
            status = 'MANUAL_CHECK'
            reasons.append('crossref_parse_error')
    elif cr_code == 404:
        # Non-Crossref registries (e.g., DataCite) may return 404 on Crossref; fall through to OpenAlex.
        status = 'MANUAL_CHECK'
        reasons.append('crossref_doi_not_found')
    else:
        status = 'MANUAL_CHECK'
        reasons.append(f'crossref_unavailable:{cr_code}')

    # OpenAlex secondary retraction & type verification
    oa_code, _, oa_body = fetcher(
        f'https://api.openalex.org/works/https://doi.org/{quoted}',
        accept='application/json',
        timeout=timeout,
    )
    if oa_code == 200 and oa_body:
        try:
            oa = json.loads(oa_body) or {}
            if oa.get('is_retracted') is True:
                return 'FAIL', ['openalex_retracted'], official_title or oa.get('title', ''), official_venue, official_year
            oa_type = (oa.get('type') or '').casefold()
            if oa_type in ('preprint', 'dataset', 'erratum', 'retraction', 'paratext'):
                return 'FAIL', [f'openalex_disallowed_type:{oa_type}'], official_title or oa.get('title', ''), official_venue, official_year
            if not official_title and oa.get('title'):
                official_title = oa['title']
            if not official_year and isinstance(oa.get('publication_year'), int):
                official_year = oa['publication_year']
            if not official_venue:
                src = ((oa.get('primary_location') or {}).get('source') or {})
                official_venue = src.get('display_name') or ''
            reasons.append('openalex_not_retracted')
            if status == 'MANUAL_CHECK' and oa_type in ('article', 'book-chapter', 'book'):
                status = 'PASS'
        except json.JSONDecodeError:
            pass
    elif oa_code not in (200,):
        reasons.append(f'openalex_unavailable:{oa_code}')

    return status, reasons, official_title, official_venue, official_year


def _merge_status(a, b):
    order = {'PASS': 0, 'MANUAL_CHECK': 1, 'FAIL': 2}
    return a if order[a] >= order[b] else b


def verify_reference(ref, venue_type='conference', fetcher=default_fetch, timeout=15):
    url = (ref.get('proof') or ref.get('url') or '').strip()
    claimed_title = (ref.get('title') or '').strip()
    claimed_venue = (ref.get('venue') or '').strip()
    claimed_year = ref.get('year') if isinstance(ref.get('year'), int) else None
    out = dict(
        title=claimed_title,
        proof=url,
        status='MANUAL_CHECK',
        reasons=[],
        official_title='',
        official_venue='',
        official_year=None,
        doi=extract_doi(ref.get('doi') or '') or None,
    )

    u = urllib.parse.urlsplit(url)
    if u.scheme not in ('http', 'https') or not u.hostname:
        out['status'] = 'FAIL'
        out['reasons'].append('invalid_url')
        return out

    if is_preprint_url(url):
        out['status'] = 'FAIL'
        out['reasons'].append('preprint_server_not_allowed')
        return out

    host = _strip_www(u.hostname)
    if host == 'openreview.net':
        qs = urllib.parse.parse_qs(u.query)
        note_id = (qs.get('id') or [''])[0].strip()
        if not note_id:
            out['status'] = 'FAIL'
            out['reasons'].append('openreview_missing_id')
            return out
        st, reasons, o_title, o_venue, o_year = _check_openreview(note_id, venue_type, fetcher, timeout)
        out.update(status=st, reasons=reasons, official_title=o_title, official_venue=o_venue, official_year=o_year)
    elif host in DOI_HOSTS:
        doi = out['doi'] or extract_doi(urllib.parse.unquote(u.path))
        if not doi:
            out['status'] = 'FAIL'
            out['reasons'].append('invalid_doi_url')
            return out
        out['doi'] = doi
        st, reasons, o_title, o_venue, o_year = _check_doi(doi, fetcher, timeout)
        out.update(status=st, reasons=reasons, official_title=o_title, official_venue=o_venue, official_year=o_year)
    else:
        # Always verify proof URL reachability first even if a separate DOI was supplied.
        code, final_url, body = fetcher(url, accept='text/html,application/xhtml+xml,*/*', timeout=timeout)
        url_status = 'PASS'
        if code in (404, 410):
            out['status'] = 'FAIL'
            out['reasons'].append(f'http_{code}')
            return out
        if code in (401, 403, 429, 503):
            url_status = 'MANUAL_CHECK'
            out['reasons'].append(f'http_{code}_manual_verify')
        elif code != 200:
            url_status = 'MANUAL_CHECK'
            out['reasons'].append(f'http_error_{code}')
        elif is_preprint_url(final_url):
            out['status'] = 'FAIL'
            out['reasons'].append('redirected_to_preprint_server')
            return out

        page_doi = None
        has_bib_meta = False
        if code == 200:
            parser = _MetaParser()
            parser.feed(body)
            page_doi = extract_doi(parser.meta.get('citation_doi') or parser.meta.get('dc.identifier') or '')
            o_title = parser.meta.get('citation_title') or parser.meta.get('dc.title') or ''
            o_venue = (
                parser.meta.get('citation_journal_title')
                or parser.meta.get('citation_conference_title')
                or parser.meta.get('citation_inbook_title')
                or ''
            )
            o_year = _extract_year(
                parser.meta.get('citation_publication_date')
                or parser.meta.get('citation_date')
                or parser.meta.get('dc.date')
                or ''
            )
            has_bib_meta = bool(o_title or o_venue or page_doi)
            if RETRACTION_TEXT.search(o_title) or RETRACTION_TEXT.search(parser.page_title):
                out['status'] = 'FAIL'
                out['reasons'].append('retracted_notice_in_page')
                out['official_title'] = o_title or parser.page_title
                return out
            out['official_title'] = o_title or parser.page_title
            out['official_venue'] = o_venue
            out['official_year'] = o_year
            if has_bib_meta:
                out['reasons'].append('official_page_metadata_found')
            else:
                url_status = 'MANUAL_CHECK'
                out['reasons'].append('missing_bibliographic_metadata')

        doi = out['doi'] or page_doi or extract_doi(urllib.parse.unquote(url))
        if doi:
            out['doi'] = doi
            d_st, d_reasons, d_title, d_venue, d_year = _check_doi(doi, fetcher, timeout)
            out['reasons'].extend(d_reasons)
            if d_title:
                out['official_title'] = d_title
            if d_venue:
                out['official_venue'] = d_venue
            if d_year is not None:
                out['official_year'] = d_year
            # Propagate BOTH URL failures/manual-checks AND DOI failures/manual-checks!
            out['status'] = _merge_status(url_status, d_st)
        else:
            out['status'] = url_status

    # Consistency checks against claimed title, year, and venue (never mask FAIL).
    if out['status'] != 'FAIL':
        if claimed_title and out['official_title']:
            overlap = title_overlap(claimed_title, out['official_title'])
            out['title_overlap'] = overlap
            if overlap is not None and overlap < 0.4:
                out['status'] = _merge_status(out['status'], 'MANUAL_CHECK')
                out['reasons'].append(f'low_title_overlap:{overlap}')
        if claimed_year is not None and out['official_year'] is not None:
            diff = abs(claimed_year - out['official_year'])
            if diff > 1:
                out['status'] = 'FAIL'
                out['reasons'].append(f'year_mismatch:claimed={claimed_year},official={out["official_year"]}')
            elif diff == 1:
                out['status'] = _merge_status(out['status'], 'MANUAL_CHECK')
                out['reasons'].append(f'year_off_by_one:claimed={claimed_year},official={out["official_year"]}')
        if claimed_venue and out['official_venue']:
            if not venue_compatible(claimed_venue, out['official_venue']):
                out['status'] = _merge_status(out['status'], 'MANUAL_CHECK')
                out['reasons'].append(f'venue_mismatch:claimed={claimed_venue},official={out["official_venue"]}')

    return out


def verify_deck(deck, fetcher=default_fetch, timeout=15):
    if not isinstance(deck, dict) or not isinstance(deck.get('cards'), list):
        raise ValueError('expected deck JSON object with cards list')
    venue_type = deck.get('venue_type', 'conference')
    refs = [c for c in deck['cards'] if isinstance(c, dict) and c.get('role') == 'reference']
    if not refs:
        raise ValueError('no reference cards found to verify')
    results = [verify_reference(r, venue_type=venue_type, fetcher=fetcher, timeout=timeout) for r in refs]
    counts = {
        'PASS': sum(r['status'] == 'PASS' for r in results),
        'MANUAL_CHECK': sum(r['status'] == 'MANUAL_CHECK' for r in results),
        'FAIL': sum(r['status'] == 'FAIL' for r in results),
    }
    return dict(venue_type=venue_type, summary=counts, references=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', nargs='?', type=Path, help='deck.json or non-empty JSON list of reference objects')
    parser.add_argument('--url', default='', help='Single reference proof URL to check')
    parser.add_argument('--title', default='', help='Claimed paper title for single-URL check')
    parser.add_argument('--venue', default='', help='Claimed venue for single-URL check')
    parser.add_argument('--year', type=int, default=None, help='Claimed year for single-URL check')
    parser.add_argument('--doi', default='', help='Optional DOI override for single-URL check')
    parser.add_argument('--venue-type', choices=('conference', 'journal'), default='conference')
    parser.add_argument('--timeout', type=int, default=15)
    parser.add_argument(
        '--allow-manual',
        action='store_true',
        help='Exit 0 when no FAIL occurs even if some references require MANUAL_CHECK',
    )
    a = parser.parse_args()

    if a.url:
        res = verify_reference(
            dict(proof=a.url, title=a.title, venue=a.venue, year=a.year, doi=a.doi or None),
            venue_type=a.venue_type,
            timeout=a.timeout,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if res['status'] == 'FAIL':
            sys.exit(2)
        if res['status'] == 'MANUAL_CHECK' and not a.allow_manual:
            sys.exit(1)
        return

    if not a.file:
        parser.error('provide a deck.json file or --url')

    try:
        data = json.loads(a.file.read_text(encoding='utf-8'))
        if isinstance(data, list):
            if not data or not all(isinstance(x, dict) for x in data):
                raise ValueError('reference list must be a non-empty list of objects')
            deck = dict(venue_type=a.venue_type, cards=[{**x, 'role': 'reference'} for x in data])
        elif isinstance(data, dict):
            deck = data
        else:
            raise ValueError('input JSON must be a deck object or non-empty list of references')
        report = verify_deck(deck, timeout=a.timeout)
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        parser.error(str(exc))

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report['summary']['FAIL'] > 0:
        sys.exit(2)
    if report['summary']['MANUAL_CHECK'] > 0 and not a.allow_manual:
        sys.exit(1)


if __name__ == '__main__':
    main()
