"""기존 문장 집합에 사유 코드만 붙인다 (v2 작업 4). 판정은 바꾸지 않는다.

  .venv/bin/python experiments/v2/label_reasons.py   → results/v2/nlu_reasons.csv, nlu_reasons.md

dev·holdout은 커밋된 results/nlu/*.csv의 행동·층과 같은지 확인한다(다르면 멈춘다).
holdout을 다시 '평가'하는 것이 아니라, 같은 규칙으로 사유 이름만 붙이는 일이다.
"""
import csv
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from assist import nlu  # noqa: E402
from assist.protocol import CHECKS  # noqa: E402
from assist.reasons import explain  # noqa: E402

SEEN = [1, 2, 3, 4, 5, 6]
OUT = ROOT / "results" / "v2"


def load(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f):
            parts = line.rstrip("\n").split("\t")
            if not line.strip() or (i == 0 and parts[0] == "text"):
                continue
            fl = parts[2].strip()
            rows.append((parts[0], parts[1].strip(), None if fl in ("-", "") else int(fl)))
    return rows


def committed(name):
    p = ROOT / "results" / "nlu" / f"{name}.csv"
    if not p.exists():
        return None
    with open(p, encoding="utf-8") as f:
        return {r["text"]: (r["action"], r["floor"]) for r in csv.DictReader(f)}


def main():
    sets = {"dev": load(ROOT / "data/commands_dev.tsv"), "holdout": load(ROOT / "data/commands_holdout.tsv"),
            "checks": [(c[1], c[2], c[3]) for c in CHECKS]}
    if (ROOT / "data/commands_adv_dev.tsv").exists():
        sets["adv_dev"] = load(ROOT / "data/commands_adv_dev.tsv")
    rows = []
    for name, items in sets.items():
        ref = committed(name)
        for text, exp_a, exp_f in items:
            p = nlu.parse(text)
            g = nlu.ground(p, SEEN)
            stage = "ground" if (p["intent"] == "PRESS" and g["action"] != "PRESS") else "nlu"
            reason = explain(p, g["action"], g["floor"], stage=stage)
            if ref is not None:
                a, fl = ref[text]
                assert (a, fl) == (g["action"], "" if g["floor"] is None else str(g["floor"])), (name, text)
            rows.append({"set": name, "text": text, "expected_action": exp_a,
                         "expected_floor": "" if exp_f is None else exp_f, "action": g["action"],
                         "floor": "" if g["floor"] is None else g["floor"], "reason": reason})
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "nlu_reasons.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    lines = ["# 사유 코드 분포 (v2 작업 4)", "",
             "`experiments/v2/label_reasons.py`가 만든 표. 행동·층은 v1 규칙 그대로이고(dev·holdout은 커밋된 결과와 같음을 확인), "
             "사유 이름만 붙였다. 사유 정의: `src/assist/reasons.py`.", "",
             "| 집합 | " + " | ".join(REASONS) + " |", "|---|" + "---|" * len(REASONS)]
    for name in sets:
        c = Counter(r["reason"] for r in rows if r["set"] == name)
        lines.append(f"| {name} ({sum(c.values())}) | " + " | ".join(str(c.get(k, 0)) for k in REASONS) + " |")
    lines += ["", "- 행동이 기대와 다른 문장의 사유는 `nlu_reasons.csv`에서 `action`과 `expected_action`을 비교해 본다."]
    (OUT / "nlu_reasons.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


REASONS = ["ok", "wait", "forbidden", "not_in_scene", "multi_target", "ambiguous", "not_command", "out_of_scope"]

if __name__ == "__main__":
    main()
