"""
Qualitative extraction for the bank knowledge graph (Gemini, structured output).

Run from the project root:
    python -m scripts.extract_qualitative --dry-run                 # show the chunk plan, no API calls
    python -m scripts.extract_qualitative --company HDFC --limit 5  # trial on 5 chunks
    python -m scripts.extract_qualitative                           # everything (resumes from the cache)

Pipeline: markdown -> drop tables/images -> split by headings -> chunks -> Gemini -> verify every quote
          against the chunk -> remove near-duplicates -> extracted_data/qualitative_all.json / .csv
"""
import os, re, json, time, hashlib, argparse, difflib
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

import pandas as pd
from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
PROMPT_VERSION = "v2"            # change this to invalidate the cache after editing the prompt or schema

COMPANIES = {
    "SBI":   {"name": "State Bank of India", "md": "parsed_reports/SBI_AR_25.md",   "source_file": "SBI_AR_25.pdf",   "fiscal_year": "FY2025"},
    "ICICI": {"name": "ICICI Bank",          "md": "parsed_reports/ICICI_AR_25.md", "source_file": "ICICI_AR_25.pdf", "fiscal_year": "FY2025"},
    "HDFC":  {"name": "HDFC Bank",           "md": "parsed_reports/HDFC_AR_25.md",  "source_file": "HDFC_AR_25.pdf",  "fiscal_year": "FY2025"},
}

MAX_CHARS = 12000                # size of one chunk sent to the model
MIN_CHARS = 5000                 # keep merging neighbouring sections until a chunk reaches this size
MIN_KEYWORD_HITS = 3             # chunks with fewer investor keywords are skipped (legal boilerplate, blank pages)
MAX_RETRIES = 4

# sections that never contain investor-relevant narrative
SKIP_HEADINGS = [
    r"independent auditor", r"auditors?'? report", r"significant accounting polic", r"notes? (forming part|to (the )?(standalone|consolidated|financial))",
    r"schedules? forming part", r"^notice", r"^n\s?o\s?t\s?i\s?c\s?e", r"attendance slip", r"proxy form", r"route map",
    r"form no", r"resolution no", r"e-?voting", r"explanatory statement", r"ordinary business", r"special business",
    r"profile of", r"supplementary allowance", r"brief details of the businesses",
    r"^item nos?\.?", r"annexure .*(notice|item)", r"general instructions", r"^notes?$", r"non-resident shareholders",
    r"^(basic salary|perquisites|bonus|stock options)\b", r"nomination facility", r"updation of details",
    r"dispute resolution", r"availability of notice",
]
# phrases typical of an AGM notice; a chunk containing 4 or more different ones is skipped
NOTICE_PHRASES = ["e-voting", "cut-off date", "record date", "ordinary resolution", "special resolution",
                  "resolved that", "proxy", "explanatory statement", "scrutini", "venue of the", "book closure",
                  "item no", "nomination facility", "depository participant", "registrar and transfer agent",
                  "members who", "shareholders who", "dispute resolution mechanism", "updation of"]
KEYWORDS = [
    "strategy", "growth", "risk", "governance", "board", "npa", "asset quality", "digital", "technology", "cyber",
    "customer", "employee", "sustainab", "esg", "csr", "climate", "outlook", "regulat", "compliance", "capital",
    "liquidity", "credit", "deposit", "branch", "initiative", "priorit", "challenge", "opportunit", "penalt",
]


# --------------------------------------------------
# 1. What the model must return
# --------------------------------------------------

Category = Literal[
    "business_strategy",      # growth plans, products, segments, digital/technology, acquisitions, merger integration
    "risk_management",        # risk framework, credit/market/liquidity/operational/cyber risk, asset quality, NPAs, provisioning
    "governance_regulatory",  # board, committees, compliance, RBI/SEBI actions, penalties
    "esg_people",             # sustainability, climate, financial inclusion, CSR, employees, customers, complaints
    "future_outlook",         # guidance, expectations, challenges ahead, opportunities
]
# results cached under the earlier nine-category schema are mapped onto the five above ("other" is dropped)
LEAN_MAP = {"asset_quality": "risk_management", "digital_banking": "business_strategy",
            "esg_csr": "esg_people", "people_customers": "esg_people", "other": None}
Status = Literal["planned", "ongoing", "completed", "risk", "opportunity", "not_stated"]


class Finding(BaseModel):
    source_text: str = Field(description="Exact passage copied from the input that supports the finding (max 400 characters)")
    topic: str = Field(description="Specific subject in 2-6 words")
    statement: str = Field(description="One concise factual sentence; no interpretation")
    category: Category
    status: Status
    entities: list[str] = Field(description="Named organisations, regulators, products, segments or schemes mentioned; empty list if none")


class ExtractionResult(BaseModel):
    findings: list[Finding]


# --------------------------------------------------
# 2. Read, clean and chunk the report
# --------------------------------------------------

def clean_markdown(text):
    """Drop tables (the numbers are handled by the quantitative pipeline), images and leftover HTML."""
    text = re.sub(r"<table.*?</table>", " ", text, flags=re.S | re.I)
    text = "\n".join(l for l in text.splitlines() if not l.strip().startswith("|"))
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def clean_heading(h):
    return re.sub(r"\s+", " ", re.sub(r"[*_#`]+", "", h)).strip()


def split_sections(text):
    """[(heading, body)] using markdown headings; text before the first heading gets heading ''."""
    sections, heading, buf = [], "", []
    for line in text.splitlines():
        m = re.match(r"^#{1,6}\s+(.*)", line)
        if m:
            if "".join(buf).strip():
                sections.append((heading, "\n".join(buf).strip()))
            heading, buf = clean_heading(m.group(1)), []
        else:
            buf.append(line)
    if "".join(buf).strip():
        sections.append((heading, "\n".join(buf).strip()))
    return sections


def split_long(body, max_chars):
    """Split an oversized section on paragraph breaks."""
    pieces, cur = [], ""
    for para in re.split(r"\n\s*\n", body):
        while len(para) > max_chars:                     # a single huge paragraph: hard cut at a sentence end
            cut = para.rfind(". ", 0, max_chars) + 1 or max_chars
            pieces.append(para[:cut]); para = para[cut:].lstrip()
        if len(cur) + len(para) + 2 > max_chars and cur:
            pieces.append(cur); cur = ""
        cur += ("\n\n" if cur else "") + para
    if cur:
        pieces.append(cur)
    return pieces


def build_chunks(text, max_chars=MAX_CHARS, min_chars=MIN_CHARS):
    """List of {"section", "text"}: small neighbouring sections merged, large ones split."""
    pieces = []
    for heading, body in split_sections(text):
        if any(re.search(p, heading.lower()) for p in SKIP_HEADINGS):
            continue
        for part in split_long(body, max_chars):
            pieces.append({"section": heading or "(no heading)", "text": part})
    chunks, cur = [], None
    for p in pieces:
        if cur and len(cur["text"]) < min_chars and len(cur["text"]) + len(p["text"]) <= max_chars:
            cur["text"] += f"\n\n[{p['section']}]\n" + p["text"]
            cur["headings"].append(p["section"])
            continue
        if cur:
            chunks.append(cur)
        cur = dict(p, headings=[p["section"]])
    if cur:
        chunks.append(cur)
    for i, c in enumerate(chunks):
        c["chunk_id"] = f"c{i:04d}"
        hs = c["headings"]
        c["section"] = " | ".join(hs[:3]) + (f" (+{len(hs) - 3} more)" if len(hs) > 3 else "")
    return chunks


def skip_reason(chunk_text, min_hits=MIN_KEYWORD_HITS):
    """None if the chunk should go to the model, otherwise why it is skipped."""
    low = chunk_text.lower()
    if sum(p in low for p in NOTICE_PHRASES) >= 4:
        return "agm notice / voting text"
    if sum(low.count(k) for k in KEYWORDS) < min_hits:
        return "few investor keywords"
    return None


# --------------------------------------------------
# 3. Prompt and model call
# --------------------------------------------------

def build_prompt(company_name, fiscal_year, source_file, section, text):
    return f"""You are extracting qualitative information from a bank's annual report for an investor-focused knowledge graph.
Return findings that help an investor decide whether to invest. The report text is the ONLY source of truth.

Company: {company_name}
Financial year: {fiscal_year}
Source file: {source_file}
Section: {section}

Categories:
- business_strategy: growth plans, products and segments, digital and technology initiatives, acquisitions, merger integration
- risk_management: risk framework and the risks the bank says it faces (credit, market, liquidity, operational, cyber), asset quality, NPAs, provisioning policy
- governance_regulatory: board and committees, compliance, regulator actions, penalties, audit matters
- esg_people: sustainability, climate, financial inclusion, CSR programmes, employees, customers, complaints
- future_outlook: management expectations, guidance, challenges ahead, opportunities
If a passage fits none of these categories, skip it.

Rules:
1. Use only what the text explicitly states. Do not add facts, figures, dates or interpretations.
2. Skip generic or promotional statements with no concrete content (vision slogans, "we are committed to excellence").
3. One finding = one topic. Prefer specific facts: named initiatives, numbers that appear in the text, dates, regulators, amounts.
4. source_text must be copied word for word from the text below (one or two sentences, at most 400 characters). Never paraphrase it.
5. statement is one factual sentence in your own words, consistent with source_text.
6. status: planned, ongoing, completed, risk, opportunity, or not_stated.
7. entities: named organisations, regulators, products, segments or schemes in the finding; an empty list if none.
8. At most 12 findings, the most investor-relevant first. If nothing in the text is useful to an investor, return an empty findings list.

REPORT TEXT:
{text}
"""


MAX_CONSECUTIVE_FAILURES = 6     # stop the whole run after this many failed chunks in a row (quota exhausted, bad key, outage)
RUN_STATE = {"abort": None, "fails": 0, "incomplete": [], "calls": 0, "max_calls": None}


class DailyQuotaExceeded(Exception):
    pass


def retry_wait(error, attempt):
    """Seconds to wait before retrying. Rate-limit (429) errors need a much longer pause than other errors."""
    msg = str(error)
    if "429" in msg or "RESOURCE_EXHAUSTED" in msg or "rate limit" in msg.lower():
        return min(30 * attempt, 90)
    return 2 ** attempt


def is_daily_quota(error):
    msg = str(error).lower()
    return "perday" in msg or "per day" in msg or "daily" in msg


def get_client():
    from google import genai                      # imported here so --dry-run works without the SDK or key
    from google.genai import types
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY not found in .env")
    return genai.Client(api_key=api_key), types


def call_model(client, types, prompt):
    """Returns a list of Finding, or None after repeated failure."""
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=ExtractionResult,
        max_output_tokens=16384,                   # a too-small limit returns an empty body with finish reason MAX_TOKENS
    )
    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = client.models.generate_content(model=MODEL, contents=prompt, config=config)
            parsed = getattr(resp, "parsed", None)
            if isinstance(parsed, ExtractionResult):
                return parsed.findings
            if parsed is not None:
                return ExtractionResult.model_validate(parsed).findings
            if resp.text:
                return ExtractionResult.model_validate_json(resp.text).findings
            reason = resp.candidates[0].finish_reason if getattr(resp, "candidates", None) else "unknown"
            raise RuntimeError(f"empty response (finish reason: {reason})")
        except Exception as e:                     # rate limits, timeouts, invalid JSON
            last_error = e
            if is_daily_quota(e):
                raise DailyQuotaExceeded(str(e)[:1200])
            wait = retry_wait(e, attempt)
            print(f"    attempt {attempt}/{MAX_RETRIES} failed: {str(e)[:200]} -> retrying in {wait}s")
            time.sleep(wait)
    print(f"    GAVE UP: {last_error}")
    return None


# --------------------------------------------------
# 4. Verify quotes, remove duplicates
# --------------------------------------------------

def norm_text(t):
    t = re.sub(r"[*_`#>|]", "", str(t))
    t = (t.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
          .replace("\u2013", "-").replace("\u2014", "-"))
    return re.sub(r"\s+", " ", t).strip().lower()


def quote_is_real(source_text, chunk_norm):
    """True if the quoted passage really appears in the chunk (whitespace/markdown/quote style ignored).
    A quote with '...' is accepted if every piece around the dots appears."""
    s = norm_text(source_text)
    if len(s) < 15:
        return False
    if s in chunk_norm:
        return True
    parts = [p.strip() for p in re.split(r"\.\.\.|\u2026", s) if len(p.strip()) >= 15]
    return bool(parts) and all(p in chunk_norm for p in parts)


def split_sentences(text):
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'\u201c(])", text) if x.strip()]


def repair_quote(source_text, chunk_text, min_ratio=0.9):
    """The model sometimes adds or alters a sentence in a quote. Keep only the quoted sentences that really exist
    in the chunk (tiny wording differences allowed) and return them as the real quote, or None if none match."""
    chunk_sents = split_sentences(chunk_text)
    chunk_norms = [norm_text(c) for c in chunk_sents]
    kept = []
    for qs in split_sentences(source_text):
        qn = norm_text(qs)
        if len(qn) < 15:
            continue
        best_i, best_r = None, 0.0
        for i, cn in enumerate(chunk_norms):
            if abs(len(cn) - len(qn)) > 0.4 * max(len(cn), len(qn)):
                continue
            r = difflib.SequenceMatcher(None, qn, cn).ratio()
            if r > best_r:
                best_i, best_r = i, r
        if best_r >= min_ratio:
            kept.append(chunk_sents[best_i])
    return re.sub(r"\s+", " ", " ".join(kept)).strip() or None


def dedupe(records, threshold=0.8):
    """Drop near-identical statements within a category (word-overlap check, then exact match)."""
    kept, seen = [], {}
    for r in records:
        words = set(norm_text(r["statement"]).split())
        bucket = seen.setdefault(r["category"], [])
        if any(len(words & w) / max(len(words | w), 1) >= threshold for w in bucket):
            continue
        bucket.append(words)
        kept.append(r)
    return kept


# --------------------------------------------------
# 5. Run one company
# --------------------------------------------------

def run_company(key, cfg, client, types, args):
    path = PROJECT_ROOT / cfg["md"]
    if not path.exists():
        print(f"SKIPPED {key}: {path} not found")
        return []
    if RUN_STATE["abort"]:
        print(f"\nSKIPPED {key}: run stopped earlier ({RUN_STATE['abort']})")
        RUN_STATE["incomplete"].append(key)
        return []
    chunks = build_chunks(clean_markdown(path.read_text(encoding="utf-8")), args.max_chars)
    usable, skipped = [], {}
    for c in chunks:
        why = skip_reason(c["text"], args.min_hits)
        if why:
            skipped[why] = skipped.get(why, 0) + 1
        else:
            usable.append(c)
    usable = usable[args.start:]
    if args.limit:
        usable = usable[: args.limit]
    print(f"\n{key}: {len(chunks)} chunks, {len(usable)} to process "
          f"({sum(len(c['text']) for c in usable):,} characters, about {sum(len(c['text']) for c in usable) // 4:,} input tokens); "
          f"skipped: {skipped or 'none'}")
    if args.dry_run:
        for c in usable[:25]:
            print(f"   {c['chunk_id']} | {len(c['text']):>6} chars | {c['section'][:70]}")
        return []

    cache_dir = PROJECT_ROOT / "extracted_data" / "qualitative_cache" / key
    cache_dir.mkdir(parents=True, exist_ok=True)
    records, failed, skipped = [], [], []

    def process(c):
        """returns (chunk, findings or None, origin); safe to run in a thread"""
        digest = hashlib.md5(f"{PROMPT_VERSION}|{MODEL}|{c['text']}".encode()).hexdigest()[:10]
        cache_file = cache_dir / f"{c['chunk_id']}_{digest}.json"
        if cache_file.exists():
            return c, json.loads(cache_file.read_text(encoding="utf-8")), "cache"
        if RUN_STATE["abort"]:
            return c, None, "skipped"                  # run was stopped: nothing is cached, a rerun will do it
        if RUN_STATE["max_calls"] and RUN_STATE["calls"] >= RUN_STATE["max_calls"]:
            RUN_STATE["abort"] = RUN_STATE["abort"] or f"reached --max-calls {RUN_STATE['max_calls']} (a deliberate stop)"
            return c, None, "skipped"
        RUN_STATE["calls"] += 1
        prompt = build_prompt(cfg["name"], cfg["fiscal_year"], cfg["source_file"], c["section"], c["text"])
        try:
            result = call_model(client, types, prompt)
        except DailyQuotaExceeded as e:
            RUN_STATE["abort"] = f"daily quota exhausted: {e}"
            result = None
        if result is None:
            RUN_STATE["fails"] += 1
            if RUN_STATE["fails"] >= MAX_CONSECUTIVE_FAILURES and not RUN_STATE["abort"]:
                RUN_STATE["abort"] = f"{MAX_CONSECUTIVE_FAILURES} chunks failed in a row (see the error lines above)"
            return c, None, "failed"                   # not cached, so a rerun will retry it
        RUN_STATE["fails"] = 0
        findings = [f.model_dump() for f in result]
        cache_file.write_text(json.dumps(findings, ensure_ascii=False, indent=1), encoding="utf-8")
        time.sleep(args.sleep)
        return c, findings, "api"

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        for n, (c, findings, origin) in enumerate(pool.map(process, usable), 1):
            if findings is None:
                (failed if origin == "failed" else skipped).append(c["chunk_id"])
                if origin == "failed":
                    print(f"   [{n}/{len(usable)}] {c['chunk_id']} FAILED (will retry on the next run)")
                continue
            chunk_norm = norm_text(c["text"])
            for f in findings:
                category = LEAN_MAP.get(f["category"], f["category"])
                if category is None:                              # old 'other' findings: not investor-relevant
                    continue
                f = {**f, "category": category}
                verified, repaired = quote_is_real(f["source_text"], chunk_norm), False
                if not verified:                                  # try to rescue it by keeping only the real sentences
                    fixed = repair_quote(f["source_text"], c["text"])
                    if fixed:
                        f = {**f, "source_text": fixed}
                        verified = repaired = True
                records.append({
                    "company": key, "fiscal_year": cfg["fiscal_year"], "source_file": cfg["source_file"],
                    "chunk_id": c["chunk_id"], "section": c["section"], **f,
                    "source_verified": verified, "quote_repaired": repaired,
                })
            print(f"   [{n}/{len(usable)}] {c['chunk_id']} ({origin}): {len(findings)} findings | {c['section'][:50]}")

    if failed or skipped:
        RUN_STATE["incomplete"].append(key)
        print(f"{key}: INCOMPLETE - {len(failed)} chunks failed, {len(skipped)} not attempted "
              f"({len(usable) - len(failed) - len(skipped)} of {len(usable)} done). Rerun the same command to finish; "
              f"chunks already done are cached and not repeated.")
    before = len(records)
    records = dedupe(records)
    for r in records:
        r["finding_id"] = hashlib.sha1(f"{r['company']}|{r['fiscal_year']}|{r['statement']}".encode()).hexdigest()[:12]
    print(f"{key}: {before} findings -> {len(records)} after removing duplicates; "
          f"{sum(r['quote_repaired'] for r in records)} quotes repaired, "
          f"{sum(not r['source_verified'] for r in records)} still have a quote not found in the text")
    return records


# --------------------------------------------------
# 6. Main
# --------------------------------------------------

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--company", choices=list(COMPANIES))
    ap.add_argument("--start", type=int, default=0, help="skip the first N chunks (the front pages are mostly cover and highlights)")
    ap.add_argument("--limit", type=int, help="process only N chunks per company (trial run)")
    ap.add_argument("--max-calls", type=int, help="stop after this many API calls, to stay inside a free-tier daily quota; rerun later to continue")
    ap.add_argument("--workers", type=int, default=2, help="parallel API calls (lower this if you hit rate limits)")
    ap.add_argument("--dry-run", action="store_true", help="show the chunk plan without calling the API")
    ap.add_argument("--max-chars", type=int, default=MAX_CHARS)
    ap.add_argument("--min-hits", type=int, default=MIN_KEYWORD_HITS)
    ap.add_argument("--sleep", type=float, default=1.0, help="seconds between API calls")
    args = ap.parse_args()

    RUN_STATE["max_calls"] = args.max_calls
    client = types = None
    if not args.dry_run:
        client, types = get_client()

    all_records = []
    for key, cfg in COMPANIES.items():
        if args.company and key != args.company:
            continue
        all_records += run_company(key, cfg, client, types, args)

    if args.dry_run:
        raise SystemExit(0)
    if not all_records:
        raise SystemExit("No findings extracted.")

    out = PROJECT_ROOT / "extracted_data"
    out.mkdir(exist_ok=True)

# per-company JSON: add this run's findings to what is already there, never shrink the file
    by_company = {}
    for r in all_records:
        by_company.setdefault(r["company"], []).append(r)
    for company, recs in by_company.items():
        p = out / f"qualitative_{company}.json"
        old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
        have = {r["finding_id"] for r in recs}
        recs = recs + [r for r in old if r.get("finding_id") not in have]
        p.write_text(json.dumps(recs, indent=2, ensure_ascii=False), encoding="utf-8")

# rebuild qualitative_all.json (and .csv) from every per-company file
    try:
        from scripts.merge_qualitative import main as merge_all
    except ModuleNotFoundError:
        from merge_qualitative import main as merge_all
    merge_all()

    df = pd.DataFrame(all_records)          # used by the summary printed below
    df["entities"] = df["entities"].apply(lambda e: "; ".join(e))
    for company, g in df.groupby("company"):
        g.to_csv(out / f"qualitative_{company}.csv", index=False, encoding="utf-8-sig")

    print("\nFindings per company and category")
    print(df.pivot_table(index="category", columns="company", values="finding_id", aggfunc="count", fill_value=0).to_string())
    print(f"\nSaved {len(df)} findings to {out / 'qualitative_all.json'} and .csv")
    if RUN_STATE["incomplete"]:
        print(f"\n*** INCOMPLETE: {', '.join(sorted(set(RUN_STATE['incomplete'])))} not finished. "
              f"{RUN_STATE['abort'] or 'Some chunks failed.'}\n"
              f"*** These counts are partial. Fix the cause, then rerun the same command.")
        if "quota" in str(RUN_STATE["abort"]).lower():
            print("*** Gemini daily quotas reset at midnight Pacific time (about 1:30 PM India time in winter). "
                  "Your limits are shown in Google AI Studio under rate limits.")