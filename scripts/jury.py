"""Local five-card jury. No network, model calls or project-specific dependencies."""
import argparse
import itertools
import json
import random
import re
import secrets
from pathlib import Path
from urllib.parse import urlsplit

STORY = ('problem', 'gap', 'insight', 'mechanism', 'why')
DATA = ('setup', 'results', 'limits')
LABELS = 'ABCDE'
LEAK = re.compile(
    r'https?://|arxiv|doi:|录用|中稿|拒稿|投稿|我方|我们的|候选卡|本论文|主会|'
    r'\b(?:accepted|rejected|withdrawn|spotlight|our paper|candidate card|'
    r'ICML|ICLR|NeurIPS|ACL|EMNLP|CVPR|AAAI|KDD)\b', re.I)
PLAN = re.compile(r'计划(?:在|用|做|评|验证)|拟开展|将(?:在.{0,20}上|进行实验)|'
                  r'\b(?:plan to|will evaluate|will test|planned experiments?)\b', re.I)
OUTCOME = re.compile(r'实验表明|实测|结果显示|超越基线|提升了|准确率达到|'
                     r'\d\s*(?:升至|降至|提高到|降低到|提升至|上升到|下降到|→|->)\s*\d|'
                     r'(?:准确率|误差|召回率|曲线下面积|F1|AUROC|RMSE)\s*(?:达到|为|[=:：])\s*\d|'
                     r'\b(?:outperforms?|surpasses?|achieves?|beats?)\b|\d\s*[%％]', re.I)
# Detect emphasis on counting modules, independent of topic, role or author.
CUE = re.compile(r'\b(?:two|three|four|five|\d+)\s+(?:[a-z-]+\s+){0,2}modules?\b|'
                 r'[两二三四五六七八九十\d]+个(?:[\u4e00-\u9fff]{0,5})模块', re.I)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def read(p):
    return json.loads(p.read_text(encoding='utf-8'))


def write(p, obj):
    with p.open('x', encoding='utf-8') as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)


def filled(s):
    return isinstance(s, str) and bool(s.strip())


def norm(s):
    return re.sub(r'[\W_]', '', s.casefold())


def validate(deck):
    mode, cards = deck['mode'], deck['cards']
    require(mode in ('idea', 'results'), 'mode must be idea or results')
    require(len(cards) == 5 and sum(c['role'] == 'candidate' for c in cards) == 1
            and sum(c['role'] == 'reference' for c in cards) == 4, 'need 1 candidate + 4 references')
    require(len({norm(c['title']) for c in cards if filled(c['title']) and norm(c['title'])}) == 5,
            'need five distinct titles')
    venues = deck['venues']
    require(isinstance(venues, list) and venues and all(map(filled, venues)), 'missing venues')
    kind = deck.get('venue_type', 'conference')
    flags = {'conference': 'verified_main', 'journal': 'verified_published'}
    require(kind in flags, 'unknown venue_type')
    banned = list(venues)
    urls = set()
    for c in cards:
        banned.append(c['title'])
        require(isinstance(c['aliases'], list) and all(map(filled, c['aliases'])), 'invalid aliases')
        banned.extend(c['aliases'])
        require(filled(c['source']), 'missing private source locator')
        if c['role'] == 'reference':
            require(c['venue'] in venues and c.get(flags[kind]) is True
                    and set(c).intersection(flags.values()) == {flags[kind]} and
                    isinstance(c['year'], int) and 1900 <= c['year'] <= 2100 and filled(c['match']),
                    'unverified or out-of-scope reference')
            u = urlsplit(c['proof'])
            require(u.scheme in ('http', 'https') and u.hostname, 'missing official proof URL')
            urls.add((u.hostname, u.path.rstrip('/'), u.query))
    require(len(urls) == 4, 'need four distinct paper-specific decision or publication URLs')
    groups = [STORY] + ([DATA] if mode == 'results' else [])
    for fields in groups:
        sizes, seen = [], set()
        for i, c in enumerate(cards, 1):
            require(set(c['text']) == set().union(*groups), 'wrong card fields for mode')
            parts = [c['text'][k] for k in fields]
            require(all(filled(p) and len(p.splitlines()) == 1 for p in parts), 'one line per field')
            body = ' '.join(parts)
            require(not (LEAK.search(body) or PLAN.search(body) or CUE.search(body)
                         or (fields == STORY and OUTCOME.search(body))), f'check leakage in card {i}')
            for term in banned:
                if re.search(r'[\u4e00-\u9fff]', term):
                    hit = term in body
                else:
                    hit = re.search(r'(?<![a-z0-9])'+re.escape(term)+r'(?![a-z0-9])', body, re.I)
                require(not hit, f'private term in card {i}: {term}')
            seen.add(norm(body))
            sizes.append(len(re.sub(r'\s', '', body)))
        if fields == STORY:
            require(len(seen) == 5, 'duplicate stories')
        require(max(sizes) <= 1.20 * min(sizes), f'length imbalance, edit without adding facts: {sizes}')


def prepare(deck, run):
    validate(deck)
    rng = random.SystemRandom()
    orders = []
    # Every item occupies three distinct positions across the three rounds.
    for _ in range(3):
        valid = [p for p in itertools.permutations(range(5))
                 if all(all(a != b for a, b in zip(p, q)) for q in orders)]
        orders.append(rng.choice(valid))
    run.mkdir(mode=0o700, parents=True, exist_ok=False)
    write(run/'private.json', dict(deck=deck, orders=orders))
    for n in range(1, 4):
        packet(run, n, 'idea')


def packet(run, n, phase):
    state = read(run/'private.json')
    fields = STORY if phase == 'idea' else DATA
    cards = state['deck']['cards']
    content = {k: {f: cards[i]['text'][f] for f in fields}
               for k, i in zip(LABELS, state['orders'][n-1])}
    write(run/f'{n}-{phase}.json', dict(ticket=secrets.token_hex(8), phase=phase, cards=content))


def check_vote(run, n, phase, vote):
    require(vote['phase'] == phase, 'wrong phase')
    require(vote['ticket'] == read(run/f'{n}-{phase}.json')['ticket'], 'wrong ticket')
    require(isinstance(vote['order'], list) and sorted(vote['order']) == list(LABELS),
            'order must contain A-E once each')
    require(isinstance(vote['reasons'], dict) and set(vote['reasons']) == set(LABELS) and all(map(filled, vote['reasons'].values()))
            and filled(vote['recognition']), 'missing reasons or recognition')


def submit(run, n, vote):
    phase = vote['phase']
    require(n in (1, 2, 3) and phase in ('idea', 'results'), 'invalid round/phase')
    state = read(run/'private.json')
    if phase == 'results':
        require(state['deck']['mode'] == 'results' and (run/f'{n}-idea.vote.json').exists(),
                'lock story vote first')
    check_vote(run, n, phase, vote)
    write(run/f'{n}-{phase}.vote.json', vote)
    if phase == 'idea' and state['deck']['mode'] == 'results':
        packet(run, n, 'results')


def report(run):
    state = read(run/'private.json')
    cards = state['deck']['cards']
    target = next(i for i, c in enumerate(cards) if c['role'] == 'candidate')
    phases = ['results', 'idea'] if state['deck']['mode'] == 'results' else ['idea']
    out = {}
    for phase in phases:
        votes = [read(run/f'{n}-{phase}.vote.json') for n in range(1, 4)]
        for n, vote in enumerate(votes, 1):
            check_vote(run, n, phase, vote)
        rows = []
        for i, card in enumerate(cards):
            labels = [LABELS[p.index(i)] for p in state['orders']]
            ranks = [v['order'].index(k)+1 for k, v in zip(labels, votes)]
            rows.append(dict(title=card['title'], role=card['role'], ranks=ranks, labels=labels,
                             mean=round(sum(ranks)/3, 2), spread=max(ranks)-min(ranks),
                             reasons=[v['reasons'][k] for k, v in zip(labels, votes)]))
        for i, row in enumerate(rows):
            row['place'] = 1 + sum(r['mean'] < row['mean'] for r in rows)
            if i != target:
                row['candidate_wins'] = sum(a < b for a, b in zip(rows[target]['ranks'], row['ranks']))
        out[phase] = dict(ranking=sorted(rows, key=lambda r: r['place']),
                          recognition=[v['recognition'] for v in votes])
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    for name in ('prepare', 'vote', 'report'):
        p = sub.add_parser(name)
        p.add_argument('run', type=Path)
        if name == 'vote':
            p.add_argument('round', type=int)
        if name != 'report':
            p.add_argument('file', type=Path)
    a = parser.parse_args()
    try:
        if a.action == 'prepare':
            prepare(read(a.file), a.run)
        elif a.action == 'vote':
            submit(a.run, a.round, read(a.file))
        else:
            print(json.dumps(report(a.run), ensure_ascii=False, indent=2))
    except (KeyError, TypeError, ValueError, OSError) as e:
        parser.error(str(e))


if __name__ == '__main__':
    main()
