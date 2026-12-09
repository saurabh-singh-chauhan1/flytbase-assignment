#!/usr/bin/env bash
# Export docs/REPORT.md to docs/Drone_Security_Analyst_Report.pdf
# Needs pandoc and Google Chrome (or Edge). Run from anywhere: bash docs/export_pdf.sh
set -euo pipefail
cd "$(dirname "$0")"

CHROME="${CHROME:-}"
for c in "/c/Program Files/Google/Chrome/Application/chrome.exe" \
         "/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe" \
         "$(command -v google-chrome || true)" "$(command -v chromium || true)"; do
  [ -z "$CHROME" ] && [ -n "$c" ] && [ -x "$c" ] && CHROME="$c"
done
[ -n "$CHROME" ] || { echo "Chrome/Edge not found; set CHROME=/path/to/chrome" >&2; exit 1; }

OUT="Drone_Security_Analyst_Report.pdf"
TMP_HTML="$(mktemp -d)/report.html"

pandoc REPORT.md --from gfm --to html5 --standalone --embed-resources \
  --css report.css --metadata pagetitle="Drone Security Analyst Agent – Report" \
  --output "$TMP_HTML"

# Chrome wants a native path on Windows
HTML_PATH="$TMP_HTML"; PDF_PATH="$PWD/$OUT"
if command -v cygpath >/dev/null; then HTML_PATH="$(cygpath -m "$TMP_HTML")"; PDF_PATH="$(cygpath -m "$PWD/$OUT")"; fi

"$CHROME" --headless=new --disable-gpu --no-pdf-header-footer \
  --print-to-pdf="$PDF_PATH" "file:///$HTML_PATH" 2>/dev/null

echo "Wrote docs/$OUT"

LEFT=$(grep -c "⟦" REPORT.md || true)
if [ "$LEFT" -gt 0 ]; then
  echo "WARNING: REPORT.md still has $LEFT ⟦...⟧ placeholder line(s). This PDF is a DRAFT; do not submit it:" >&2
  grep -n "⟦" REPORT.md | cut -c1-110 >&2
fi
