"""Read heading page numbers from a printed PDF's outline and write
reports/build/pages.json for the second build pass (table of contents).

    python reports/tools/toc_pages.py reports/build/pass1.pdf
"""
import json
import re
import sys
from pathlib import Path

import pymupdf

BUILD = Path(__file__).resolve().parents[1] / "build"


def norm(s: str) -> str:
    return re.sub(r"[^a-z]", "", s.lower())


def main(pdf_path: str) -> None:
    outline = pymupdf.open(pdf_path).get_toc()
    toc = json.loads((BUILD / "toc_ids.json").read_text(encoding="utf-8"))
    pages, used, missing = {}, set(), []
    for entry in toc:
        key = norm(entry["title"])
        hit = next((i for i, (lv, title, page) in enumerate(outline) if i not in used and norm(title) == key), None)
        if hit is None:
            missing.append(entry["title"])
            continue
        used.add(hit)
        pages[entry["id"]] = outline[hit][2]
    (BUILD / "pages.json").write_text(json.dumps(pages, indent=1), encoding="utf-8")
    print(f"{len(pages)} of {len(toc)} headings located; missing: {missing}")


if __name__ == "__main__":
    main(sys.argv[1])
