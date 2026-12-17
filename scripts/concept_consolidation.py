"""Conservative, deterministic normalization before concept scoring."""
import csv
from collections import Counter, defaultdict

# Protect ambiguous or invariant noun heads; expand only after review.
PROTECTED = {'reporting bank', 'securities', 'series', 'species', 'means', 'news', 'status', 'business', 'analysis', 'basis', 'analytics', 'analytic', 'economics', 'statistics', 'operations'}

def discover_merges(freq, nlp):
    aliases = {}
    reasons = {}
    terms = sorted(freq)
    for term, doc in zip(terms, nlp.pipe(terms, batch_size=128)):
        words = term.split()
        if not words or not len(doc) or term in PROTECTED or words[-1] in PROTECTED:
            continue
        head = words[-1]
        # Only regular, reversible plural spelling changes. Require observed singular.
        candidates = set()
        if head.endswith('ies') and len(head) > 4:
            candidates.add(head[:-3] + 'y')
        if head.endswith(('ches', 'shes', 'xes', 'sses', 'zes')):
            candidates.add(head[:-2])
        if head.endswith('s') and not head.endswith(('ss', 'us', 'is', 'ics')):
            candidates.add(head[:-1])
        lemma = doc[-1].lemma_.lower()
        if doc[-1].tag_ == 'NNS' and lemma != head:
            candidates.add(lemma)
        targets = {' '.join(words[:-1] + [c]) for c in candidates
                   if c.isalpha() and c not in PROTECTED}
        targets = {t for t in targets if t in freq and t != term and t not in PROTECTED}
        if len(targets) == 1 and not any(t.pos_ == 'PROPN' for t in doc[:-1]):
            aliases[term] = next(iter(targets))
            reasons[term] = 'observed singular variant'
    # Automatic spacing candidates: restrict to one word versus two words,
    # alphabetic forms, and require both forms to occur in the corpus.
    groups = defaultdict(list)
    for term in terms:
        words = term.split()
        if len(words) in (1, 2) and all(w.isalpha() and len(w) >= 3 for w in words) and term not in PROTECTED:
            groups[''.join(words)].append(term)
    for group in groups.values():
        if len(group) != 2 or sorted(len(t.split()) for t in group) != [1, 2]:
            continue
        a, b = group
        if a in aliases or b in aliases:
            continue
        # Require shared sentence context for automatic spelling merges is
        # deferred: these are candidates, not automatic equivalences.
        # Keep the two previously reviewed spelling pairs only.
        if frozenset(group) not in {frozenset(('cybersecurity','cyber security')), frozenset(('startup','start up'))}:
            continue
        canonical = min(group, key=lambda t: (-freq[t], len(t), t))
        alternative = b if canonical == a else a
        aliases[alternative] = canonical
        reasons[alternative] = 'reviewed spacing variant'
    for term in list(aliases):
        target = aliases[term]
        seen = {term}
        while target in aliases:
            if target in seen:
                raise ValueError('Concept alias cycle')
            seen.add(target)
            target = aliases[target]
        aliases[term] = target
    records = [{'alternative_label': t, 'canonical_concept': c,
                'frequency_before': freq[t], 'reason': reasons[t]}
               for t,c in sorted(aliases.items())]
    return aliases, records


def consolidate(C, sentences, aliases):
    def canon(t): return aliases.get(t, t)
    freq, ctx = Counter(), defaultdict(set)
    for term, count in C.freq.items():
        freq[canon(term)] += count
        ctx[canon(term)].update(C.ctx[term])
    C.freq, C.ctx = freq, ctx
    C.sent_terms = [{canon(t) for t in terms} for terms in C.sent_terms]
    C.by_company, C.by_category = defaultdict(Counter), defaultdict(Counter)
    for terms, meta in zip(C.sent_terms, sentences):
        for term in terms:
            C.by_company[term][meta['company']] += 1
            if meta['category'] not in ('', '?'):
                C.by_category[term][meta['category']] += 1
    C.dep_raw = [[(canon(s), p, canon(o), k) for s,p,o,k in triples]
                 for triples in C.dep_raw]


def save_merges(records, path):
    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=['alternative_label','canonical_concept','frequency_before','reason'])
        writer.writeheader()
        writer.writerows(records)
