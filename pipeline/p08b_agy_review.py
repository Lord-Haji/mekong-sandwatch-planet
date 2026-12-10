"""P13 (part 2): Ask an independent image model (Gemini through the `agy` CLI) to label the chips.

Runs one non-interactive `agy -p` call per contact sheet. The agent reads the
sheet image and the review guide and returns JSON labels. Results are merged
into review/labels_gemini.json.

Note: chips are PlanetScope imagery. They are only sent to the model for this
check and are not published anywhere.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess

from common import ROOT, read_json, write_json

REVIEW = ROOT / "review"
SCHEMA = {
    "type": "object",
    "properties": {"labels": {"type": "array", "items": {
        "type": "object",
        "properties": {"n": {"type": "integer"}, "label": {"type": "string", "enum": ["boat", "not", "unclear"]}},
        "required": ["n", "label"]}}},
    "required": ["labels"],
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemini-4-neon-medium")
    args = ap.parse_args()
    agy = shutil.which("agy")
    if not agy:
        raise SystemExit("agy CLI not found")
    sample = read_json(REVIEW / "sample.json")
    guide = (REVIEW / "REVIEW_GUIDE.md").read_text(encoding="utf-8")
    out_path = REVIEW / "labels_gemini.json"
    labels = read_json(out_path) if out_path.exists() else {}
    per = 20
    for i, sheet in enumerate(sample["sheets"]):
        nums = [r["n"] for r in sample["chips"][i * per:(i + 1) * per]]
        if all(str(n) in labels for n in nums):
            continue
        sheet_path = (REVIEW / "chips" / sheet).resolve()
        prompt = (
            f"You are labelling satellite image chips for a research project. Open the image file {sheet_path} "
            f"and look at it carefully. It is a contact sheet of chips numbered #{nums[0]} to #{nums[-1]} "
            f"(the number is printed above each chip). Follow this guide exactly:\n\n{guide}\n\n"
            f"Return one label for every chip number from {nums[0]} to {nums[-1]}. Do not edit any files."
        )
        cmd = [agy, "-p", prompt, "--model", args.model, "--output-format", "json",
               "--json-schema", json.dumps(SCHEMA), "--add-dir", str(sheet_path.parent),
               "--mode", "plan", "--print-timeout", "600s"]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=900)
        text = res.stdout.strip()
        try:
            obj = json.loads(text)
            if "labels" not in obj:
                inner = obj.get("result") or obj.get("structured_output") or obj.get("output")
                obj = json.loads(inner) if isinstance(inner, str) else inner
        except Exception:
            m = re.search(r"\{.*\"labels\".*\}", text, re.S)
            obj = json.loads(m.group(0)) if m else {"labels": []}
        got = {str(x["n"]): x["label"] for x in obj.get("labels", []) if x.get("n") in nums}
        labels.update(got)
        write_json(out_path, labels)
        print(f"{sheet}: {len(got)}/{len(nums)} labels" + ("" if got else f" | stderr: {res.stderr[-300:]}"))
    print(f"total {len(labels)} labels -> {out_path.name}")


if __name__ == "__main__":
    main()
