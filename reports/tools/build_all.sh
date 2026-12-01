#!/usr/bin/env bash
# Full two-pass build of the project report PDF (run from the project root).
#   1. evidence and charts are expected to be current (collect_evidence.py, make_charts.py)
#   2. pass 1 prints the PDF, toc_pages.py reads heading page numbers from its outline
#   3. pass 2 rebuilds with those numbers in the table of contents and prints the final PDF
set -euo pipefail
ANACONDA_PY="${ANACONDA_PY:-/c/anaconda3/python.exe}"
"$ANACONDA_PY" reports/tools/build_report.py
MSYS_NO_PATHCONV=1 node reports/tools/print_pdf.mjs reports/build/pass1.pdf
python -X utf8 reports/tools/toc_pages.py reports/build/pass1.pdf
"$ANACONDA_PY" reports/tools/build_report.py --pages reports/build/pages.json
MSYS_NO_PATHCONV=1 node reports/tools/print_pdf.mjs
# verify: heading pages in the final PDF must equal the numbers printed in its table of contents
cp reports/build/pages.json reports/build/pages_used.json
python -X utf8 reports/tools/toc_pages.py reports/CryptoSentinel_Project_Report.pdf >/dev/null
if cmp -s reports/build/pages.json reports/build/pages_used.json; then echo "two-pass build complete: table of contents verified"; else echo "WARNING: page numbers moved; run again"; exit 1; fi
