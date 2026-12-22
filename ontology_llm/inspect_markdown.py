"""Read-only profile of the parsed reports. Run from the project root:
    python ontology_llm/inspect_markdown.py
Writes ontology_llm/outputs/inspection.txt (standard library only)."""
import re
import sys
from collections import Counter
from pathlib import Path

PAGE_PATTERNS = {
    "html comment": r"<!--.*?-->",
    "'page N' line": r"(?im)^\W*page\s*(no\.?\s*)?\d+\W*$",
    "{N}---- marker": r"(?m)^\{\d+\}-{5,}",
    "form feed": "\f",
    "number alone on a line": r"(?m)^\s*\d{1,3}\s*$",
    "horizontal rule": r"(?m)^\s*-{3,}\s*$",
}
HTML_TABLE = re.compile(r"<table\b.*?</table>", re.S | re.I)
PIPE_TABLE = re.compile(r"(?m)(?:^[ \t]*\|.*(?:\n|$)){2,}")


def samples(items, n=3):
    """First, middle and last item, without repeats."""
    if len(items) <= n:
        return items
    return [items[0], items[len(items) // 2], items[-1]]


def profile(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    out = [f"===== {path.name} =====",
           f"characters {len(text):,} | lines {text.count(chr(10)) + 1:,} | rough tokens {len(text) // 4:,}",
           f"undecodable characters {text.count(chr(0xFFFD))}"]
    heads = re.findall(r"(?m)^(#{1,6})\s+(.*)", text)
    out.append(f"headings by level {dict(sorted(Counter(len(h) for h, _ in heads).items()))}")
    out += [f"  {h} {t[:90]}" for h, t in heads[:40]]
    for name, pat in PAGE_PATTERNS.items():
        found = [m.group(0) for m in re.finditer(pat, text)]
        out.append(f"{name}: {len(found)} {[f.strip()[:60] for f in found[:3]]}")
    out.append("images %d" % text.count("!["))
    html = list(HTML_TABLE.finditer(text))
    pipe = list(PIPE_TABLE.finditer(HTML_TABLE.sub(" ", text)))
    merged = sum(bool(re.search(r"(row|col)span", m.group(0), re.I)) for m in html)
    out.append(f"HTML tables {len(html)} (with merged cells {merged}) | pipe tables {len(pipe)}")
    source = {"HTML": (html, text), "pipe": (pipe, HTML_TABLE.sub(" ", text))}
    for kind, (tables, base) in source.items():
        for m in samples(tables):
            before = base[max(0, m.start() - 300):m.start()]
            out += [f"--- {kind} table sample, preceding text ---", before.strip(),
                    "--- table (first 1500 characters) ---", m.group(0)[:1500]]
    return "\n".join(out)


def main():
    files = sorted(Path("parsed_reports").glob("*.md"))
    if not files:
        sys.exit("No .md files in parsed_reports/. Run this from the project root.")
    out = Path("ontology_llm/outputs")
    out.mkdir(parents=True, exist_ok=True)
    (out / "inspection.txt").write_text("\n\n".join(map(profile, files)), encoding="utf-8")
    print(f"Profiled {len(files)} files -> {out / 'inspection.txt'}")


if __name__ == "__main__":
    main()