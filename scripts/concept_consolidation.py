"""Conservative, deterministic normalization before concept scoring."""
import csv
from collections import Counter, defaultdict

# Restrict spelling joins to known safe examples; do not join arbitrary words.
SPELLINGS = {'cybersecurity': 'cyber security'}
PROTECTED = {'reporting bank', 'securities', 'series', 'species', 'means', 'news', 'status', 'business', 'analysis', 'basis'}

def discover_merges(freq, nlp):
    aliases = {}
    records = []
    terms = sorted(freq)
    for term, doc in zip(terms, nlp.pipe(terms, batch_size=128)):
        if term in PROTECTED or not len(doc):
            continue
        canonical = SPELLINGS.get(term)
        reason = 'orthographic variant'
        if canonical is None:
            head = doc[-1]
            if head.tag_ != 'NNS' or head.lower_ in PROTECTED:
                continue
            lemma = head.lemma_.lower()
            if not lemma.isalpha() or lemma == head.lower_:
                continue
            canonical = ' '.join(term.split()[:-1] + [lemma])
            reason = 'plural noun head'
        # Require an observed target, preserve proper names and all modifiers.
        if canonical not in freq or canonical == term or canonical in PROTECTED:
            continue
        if any(t.pos_ == 'PROPN' for t in doc):
            continue
        aliases[term] = canonical
        records.append({'alternative_label': term, 'canonical_concept': canonical,
                        'frequency_before': freq[term], 'reason': reason})
    # Resolve chains defensively; fail rather than silently introduce cycles.
    for term in aliases:
        target = aliases[term]
        seen = {term}
        while target in aliases:
            if target in seen:
                raise ValueError('Concept alias cycle')
            seen.add(target)
            target = aliases[target]
        aliases[term] = target
    for row in records:
        row['canonical_concept'] = aliases[row['alternative_label']]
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
