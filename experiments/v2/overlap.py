"""문장 집합 사이 누수 검사 (v2 작업 2, 팀원 elevbot의 tests/test_language.py 방식을 따름).

  .venv/bin/python experiments/v2/overlap.py                 기존 집합 사이 겹침 → results/v2/sentence_overlap.{csv,md}
  .venv/bin/python experiments/v2/overlap.py --new FILE.tsv   새 문장 파일이 기존 집합과 겹치는지만 확인 (채점하지 않음)

겹침 기준: 공백·문장부호를 지운 정규화 문자열이 같거나, difflib.SequenceMatcher 비율 >= 0.8.
"""
import argparse
import csv
import difflib
import itertools
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from assist.protocol import CHECKS  # noqa: E402

THRESHOLD = 0.8
OUT = ROOT / "results" / "v2"


def norm(s):
    return re.sub(r"[\s.,!?~·]", "", unicodedata.normalize("NFC", s))


def load_tsv(path):
    """첫 열이 문장인 tsv. 첫 줄이 'text'로 시작하면 머리글로 보고 건너뛴다."""
    rows = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f):
            if not line.strip():
                continue
            text = line.rstrip("\n").split("\t")[0]
            if i == 0 and text.strip().lower() == "text":
                continue
            rows.append(text)
    return rows


def known_sets():
    d = ROOT / "data"
    sets = {"dev": load_tsv(d / "commands_dev.tsv"), "holdout": load_tsv(d / "commands_holdout.tsv"),
            "checks": [c[1] for c in CHECKS]}
    adv = d / "commands_adv_dev.tsv"
    if adv.exists():
        sets["adv_dev"] = load_tsv(adv)
    return sets


def pairs(a_name, a, b_name, b, threshold=THRESHOLD):
    out = []
    for x in a:
        for y in b:
            nx, ny = norm(x), norm(y)
            r = 1.0 if nx == ny else difflib.SequenceMatcher(None, nx, ny).ratio()
            if r >= threshold:
                out.append({"set_a": a_name, "text_a": x, "set_b": b_name, "text_b": y, "ratio": round(r, 3),
                            "exact": int(nx == ny)})
    return out


def all_overlaps(sets):
    rows = []
    for a, b in itertools.combinations(sets, 2):
        rows += pairs(a, sets[a], b, sets[b])
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--new", help="새 문장 tsv. 겹침만 보고 채점하지 않는다")
    args = ap.parse_args()
    sets = known_sets()
    if args.new:
        new = load_tsv(args.new)
        rows = []
        for name, s in sets.items():
            rows += pairs("new", new, name, s)
        within = [p for p in pairs("new", new, "new", new) if p["text_a"] != p["text_b"]]
        print(f"새 문장 {len(new)}개, 기존 집합과 겹침 {len(rows)}쌍, 새 집합 안 겹침 {len(within) // 2}쌍")
        for r in rows:
            print(f"  {r['ratio']:.2f} {r['set_b']}: {r['text_a']} | {r['text_b']}")
        return
    rows = all_overlaps(sets)
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "sentence_overlap.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["set_a", "text_a", "set_b", "text_b", "ratio", "exact"])
        w.writeheader()
        w.writerows(rows)
    print(f"{ {k: len(v) for k, v in sets.items()} } 겹침 {len(rows)}쌍 → {OUT / 'sentence_overlap.csv'}")
    for r in rows:
        print(f"  {r['ratio']:.2f} {r['set_a']}~{r['set_b']}: {r['text_a']} | {r['text_b']}")


if __name__ == "__main__":
    main()
