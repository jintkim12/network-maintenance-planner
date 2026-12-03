"""Embed the engine's evidence in the browser view so the lab works offline."""

import argparse
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
PLACEHOLDER = "__PLANNER_EVIDENCE_JSON__"


def render():
    template = (ROOT / "ui" / "page.html").read_text(encoding="utf-8")
    if template.count(PLACEHOLDER) != 1:
        raise ValueError("Expected one evidence placeholder in the page template")
    evidence = json.loads((ROOT / "evidence.json").read_text(encoding="utf-8"))
    payload = json.dumps(evidence, ensure_ascii=True, separators=(",", ":"))
    return template.replace(PLACEHOLDER, payload.replace("<", "\\u003c"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if the built page is stale")
    args = parser.parse_args()
    output = ROOT / "index.html"
    page = render()
    if args.check:
        if not output.is_file() or output.read_text(encoding="utf-8") != page:
            raise SystemExit("index.html is stale; rebuild with python build_ui.py")
    else:
        output.write_text(page, encoding="utf-8", newline="\n")
