"""Quality checks on the generated PDF and its editable source.

    python reports/tools/qa_pdf.py        (writes reports/build/qa_results.json)
"""
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

import pymupdf

REP = Path(__file__).resolve().parents[1]
PDF = REP / "CryptoSentinel_Project_Report.pdf"
MD = REP / "CryptoSentinel_Project_Report.md"
E = json.loads((REP / "assets" / "evidence.json").read_text(encoding="utf-8"))
S = json.loads((REP / "assets" / "chart_stats.json").read_text(encoding="utf-8"))


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"[^a-z0-9]", "", s.lower())


doc = pymupdf.open(PDF)
pages_text = [p.get_text() for p in doc]
text = "\n".join(pages_text)
ntext = norm(text)
res: dict = {"file": str(PDF), "bytes": PDF.stat().st_size, "pages": doc.page_count, "issues": []}

# page size and text scale (Chrome shrinks every page if anything overflows)
w, h = doc[0].rect.width, doc[0].rect.height
res["page_size_mm"] = [round(w / 72 * 25.4, 1), round(h / 72 * 25.4, 1)]
body_sizes = Counter()
for p in doc:
    for b in p.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            for sp in line["spans"]:
                if "Cambria" in sp["font"]:
                    body_sizes[round(sp["size"], 1)] += len(sp["text"])
res["body_font_sizes"] = dict(body_sizes.most_common(3))
if body_sizes and body_sizes.most_common(1)[0][0] != 10.0:
    res["issues"].append(f"body text is {body_sizes.most_common(1)[0][0]} pt, expected 10 pt (page scaled?)")
res["fonts"] = sorted({f[3] for p in doc for f in p.get_fonts()})

# structure
outline = doc.get_toc()
chapters = [t for t in outline if t[0] == 1 and re.match(r"^\d+", t[1])]
res["chapters"] = len(chapters)
res["outline_entries"] = len(outline)
if len(chapters) != 23:
    res["issues"].append(f"expected 23 chapters, found {len(chapters)}")
heading_counts = Counter(t[1] for t in outline)
dups = [k for k, v in heading_counts.items() if v > 1]
if dups:
    res["issues"].append(f"duplicated headings: {dups}")

# numbering of figures / tables / references
figs = re.findall(r"Figure (\d+)\.(\d+)\.", text)
tabs = re.findall(r"Table ([\dA]+)\.(\d+)\.", text)
res["figures"] = len(set(figs))
res["tables"] = len(set(tabs))
for kind, items in (("Figure", figs), ("Table", tabs)):
    by = {}
    for c, n in set(items):
        by.setdefault(c, []).append(int(n))
    for c, ns in by.items():
        if sorted(ns) != list(range(1, max(ns) + 1)):
            res["issues"].append(f"{kind} numbering gap in chapter {c}: {sorted(ns)}")
refs_listed = sorted({int(n) for n in re.findall(r"^\[(\d+)\]", text, re.M)})
res["references_listed"] = len(refs_listed)
if refs_listed != list(range(1, len(refs_listed) + 1)):
    res["issues"].append("reference list numbering is not continuous")
cited = {int(n) for grp in re.findall(r"\[(\d+(?:,\s*\d+)*)\]", text) for n in re.split(r",\s*", grp)}
res["max_citation"] = max(cited) if cited else 0
if res["max_citation"] > len(refs_listed):
    res["issues"].append("a citation number exceeds the reference list")

# leftovers and broken values
for pat, label in ((r"\{\{|\}\}", "template braces"), (r"\[\[", "directive brackets"), (r"@(fig|tab|eq):", "unresolved cross-reference"),
                   (r"(:\s*None\b|\bNone\s*[|,)\]]|=\s*None\b)", "Python None value"), (r"\bnan\b", "NaN"), (r"Traceback", "traceback"), (r"�", "replacement character")):
    hits = [i + 1 for i, t in enumerate(pages_text) if re.search(pat, t)]
    if hits:
        res["issues"].append(f"{label} on pages {hits}")

# links
internal = external = 0
for p in doc:
    for ln in p.get_links():
        if ln.get("kind") in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED):
            internal += 1
        elif ln.get("kind") == pymupdf.LINK_URI:
            external += 1
res["links"] = {"internal": internal, "external": external}
if internal < 100:
    res["issues"].append(f"only {internal} internal links (table of contents / cross-references)")

# TOC numbers equal real heading pages
toc_ok = json.loads((REP / "build" / "pages.json").read_text()) == json.loads((REP / "build" / "pages_used.json").read_text())
res["toc_page_numbers_verified"] = toc_ok
if not toc_ok:
    res["issues"].append("table of contents page numbers differ from heading pages")

# key numbers from the evidence must appear in the PDF
aud = E["dataset"]["audit"]
checks = {
    "candles": f"{aud['rows']:,}", "endpoints": f"{len(E['endpoints'])} endpoints", "models": "36 coin–horizon",
    "baseline_selected": f"baseline was selected for {S['models']['selected_baseline']} of {S['models']['n']}",
    "dm_worse": f"significantly less accurate in {S['models']['dm_sig_worse']}",
    "pytest": (REP / "assets" / "pytest_summary.txt").read_text(encoding="utf-8").strip().splitlines()[-1],
    "oos_test_rows": f"{E['models']['oos_rows']['test']:,} test predictions",
    "wicks": f"{S['wicks']['n']} stored candles have a daily low",
    "first_day": "17 Aug 2017", "last_day": "23 Oct 2026",
}
res["key_numbers"] = {k: (norm(v) in ntext) for k, v in checks.items()}
missing = [k for k, ok in res["key_numbers"].items() if not ok]
if missing:
    res["issues"].append(f"key numbers not found in PDF text: {missing}")

# the editable source matches the PDF: paragraphs of the Markdown appear in the PDF text
md = MD.read_text(encoding="utf-8")
paras = [p for p in re.split(r"\n\s*\n", md) if len(p) > 120 and not p.lstrip().startswith(("|", "!", "<", "```", "$$", "#", "*Figure", "**Table"))]
found = 0
for p in paras:
    plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", p)
    plain = re.sub(r"[*`_]|<[^>]+>", "", plain)
    probe = norm(plain)[20:110]
    found += probe in ntext
res["markdown_paragraphs_checked"] = len(paras)
res["markdown_paragraphs_in_pdf"] = found
if found < len(paras):
    res["issues"].append(f"{len(paras) - found} Markdown paragraphs not found verbatim in the PDF")

(REP / "build" / "qa_results.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
print(json.dumps({k: v for k, v in res.items() if k not in ("fonts",)}, indent=1))
