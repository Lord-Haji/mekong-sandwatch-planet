"""P14: Turn the visual-check labels into accuracy numbers.

Reads review/labels_<reviewer>.json files ({"<chip n>": "boat" | "not" | "unclear"})
and the sample list, then reports:
  - precision = boats / (boats + not boats), unclear chips left out
  - separately for detections inside hotspots and outside
  - agreement between reviewers (when there are two)
Writes outputs/review_results.json (picked up by p07 for the web app).
"""

from __future__ import annotations

import glob
from pathlib import Path

from common import OUT, ROOT, read_json, write_json

REVIEW = ROOT / "review"


def precision(rows, labels):
    b = sum(1 for r in rows if labels.get(str(r["n"])) == "boat")
    n = sum(1 for r in rows if labels.get(str(r["n"])) == "not")
    u = sum(1 for r in rows if labels.get(str(r["n"])) == "unclear")
    return {"boat": b, "not_boat": n, "unclear": u, "precision": round(b / (b + n), 3) if b + n else None}


def main() -> None:
    sample = read_json(REVIEW / "sample.json")["chips"]
    reviewers = {Path(p).stem.replace("labels_", ""): read_json(Path(p)) for p in sorted(glob.glob(str(REVIEW / "labels_*.json")))}
    if not reviewers:
        raise SystemExit("no review/labels_*.json files yet")
    in_hs = [r for r in sample if r["hotspot"]]
    out_hs = [r for r in sample if not r["hotspot"]]
    res = {"n_chips": len(sample), "reviewers": {}}
    for name, lab in reviewers.items():
        res["reviewers"][name] = {"all": precision(sample, lab), "in_hotspots": precision(in_hs, lab),
                                  "outside_hotspots": precision(out_hs, lab)}
    names = list(reviewers)
    if len(names) >= 2:
        a, b = reviewers[names[0]], reviewers[names[1]]
        both = [str(r["n"]) for r in sample if a.get(str(r["n"])) in ("boat", "not") and b.get(str(r["n"])) in ("boat", "not")]
        agree = sum(1 for k in both if a[k] == b[k])
        res["agreement"] = {"pair": names[:2], "decided_by_both": len(both), "agree": agree,
                            "rate": round(agree / len(both), 3) if both else None}
    main_r = res["reviewers"][names[0]]
    p_all, p_hs, p_out = main_r["all"], main_r["in_hotspots"], main_r["outside_hotspots"]
    s = (f"An AI reviewer (Claude) looked at {len(sample)} random detections on the 3 m images. "
         f"{p_all['boat']} were boats, {p_all['not_boat']} were not and {p_all['unclear']} were unclear, "
         f"so {round(100 * p_all['precision'])}% of the decided ones were boats (the precision). "
         f"Inside hotspots the precision was {round(100 * (p_hs['precision'] or 0))}% "
         f"({p_hs['boat']} of {p_hs['boat'] + p_hs['not_boat']}); outside hotspots it was {round(100 * (p_out['precision'] or 0))}%.")
    if "agreement" in res and res["agreement"]["rate"] is not None:
        s += (f" A second AI image model (Gemini) labelled the same chips on its own and agreed on "
              f"{round(100 * res['agreement']['rate'])}% of the chips both could decide.")
    s += (" This measures how often a detection is really a boat. It does not measure how many boats were missed."
          " Team members have not checked the chips yet.")
    res["summary"] = s
    write_json(OUT / "review_results.json", res)
    print(s)


if __name__ == "__main__":
    main()
