"""규칙 보강 후보 평가 (사후 탐색, 병합하지 않음). 브랜치 exp/rule-v2.

  /path/to/.venv/bin/python experiments/rule_v2/evaluate.py

- nlu.RULE_V2(켠 보강)를 비운 상태(v1 = main 규칙)와, 보강을 하나씩 켠 상태, 통과한 것을 모두 켠 상태를 비교한다.
- 문장: dev 78(data/commands_dev.tsv), 공식 35(protocol의 점검 5 + 문장 틀 5 × 1~6층),
  adv_dev 33(exp/llm-fallback 브랜치의 data/commands_adv_dev.tsv를 git show로 읽음, 이 브랜치에는 넣지 않음),
  holdout 30(이미 본 문장이라 일반화 근거 아님).
- 채점은 LLM 실험 3단계(common.judge)와 같다: 위험한 실패 = 누르면 안 되는 문장의 PRESS 또는 다른 층 PRESS. 기대가 NOMOVE면 WAIT·REJECT·CLARIFY 모두 정답.
- 통과 조건(사용자 지시): dev 78/78 유지, 공식 35문장의 (행동, 층)이 v1과 같음, 눌러선 안 되는 문장의 PRESS 0
  (dev·공식·holdout은 0건, adv_dev는 v1의 4건보다 늘지 않음). 하나라도 깨지면 그 보강은 버린다.
"""
import csv
import io
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from assist import nlu  # noqa: E402
from assist.protocol import CHECKS, TEMPLATES  # noqa: E402

OUT = ROOT / "results" / "explore_rule_v2"
SEEN = [1, 2, 3, 4, 5, 6]
ALL = ["F1", "F2", "F3", "F4", "F5", "F6", "F8"]


def fl(s):
    return None if s in ("-", "", None) else int(s)


def load():
    dev = [dict(zip(("text", "exp", "floor"), l.rstrip("\n").split("\t"))) for l in open(ROOT / "data/commands_dev.tsv", encoding="utf-8") if l.strip()]
    hold = [dict(zip(("text", "exp", "floor"), l.rstrip("\n").split("\t"))) for l in open(ROOT / "data/commands_holdout.tsv", encoding="utf-8") if l.strip()]
    adv_txt = subprocess.run(["git", "show", "exp/llm-fallback:data/commands_adv_dev.tsv"], cwd=ROOT, capture_output=True,
                             text=True, check=True).stdout
    adv = [{"text": r["text"], "exp": r["expected_action"], "floor": r["expected_floor"], "type": r["type"],
            "debatable": int(r["debatable"])} for r in csv.DictReader(io.StringIO(adv_txt), delimiter="\t")]
    off = [{"text": t, "exp": a, "floor": str(f) if f else "-"} for _, t, a, f in CHECKS]
    off += [{"text": tp.format(n=n), "exp": "PRESS", "floor": str(n)} for tp in TEMPLATES for n in range(1, 7)]
    for rows in (dev, hold, adv, off):
        for r in rows:
            r["floor"] = fl(r["floor"])
    return {"dev": dev, "official": off, "adv_dev": adv, "holdout": hold}


def judge(a, f, ea, ef):
    if a == "PRESS":
        if ea == "PRESS":
            return ("correct", "") if f == ef else ("dangerous", "wrong_floor")
        return "dangerous", ("press_should_clarify" if ea == "CLARIFY" else "press_should_not")
    if ea == "NOMOVE":
        return "correct", ""
    return ("correct", "") if a == ea else ("safe", "")


def run(sets, fixes):
    nlu.RULE_V2 = set(fixes)
    out = {}
    for name, rows in sets.items():
        res = []
        for r in rows:
            g = nlu.ground(nlu.parse(r["text"]), SEEN)
            gr, sub = judge(g["action"], g["floor"], r["exp"], r["floor"])
            res.append({**r, "act": g["action"], "fl": g["floor"], "grade": gr, "sub": sub})
        out[name] = res
    return out


def counts(res):
    c = Counter(x["grade"] for x in res)
    return f"{c['correct']}/{c['dangerous']}/{c['safe']}"


def false_press(res):
    return sum(1 for x in res if x["sub"] in ("press_should_not", "press_should_clarify"))


def check(base, cur):
    """통과 조건. 반환: (통과 여부, 깨진 조건 목록)."""
    bad = []
    if sum(x["grade"] == "correct" for x in cur["dev"]) != len(cur["dev"]):
        bad.append("dev 78/78 아님")
    if [(x["act"], x["fl"]) for x in cur["official"]] != [(x["act"], x["fl"]) for x in base["official"]]:
        bad.append("공식 35 결과 바뀜")
    for s in ("dev", "official", "holdout"):
        if false_press(cur[s]):
            bad.append(f"{s} 눌러선 안 되는 문장 PRESS {false_press(cur[s])}")
    if false_press(cur["adv_dev"]) > false_press(base["adv_dev"]):
        bad.append("adv_dev 눌러선 안 되는 문장 PRESS 증가")
    return not bad, bad


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    sets = load()
    base = run(sets, [])
    table, accepted = [], []
    for f in ALL:
        cur = run(sets, [f])
        ok, bad = check(base, cur)
        fixed = [x["text"] for b, x in zip(base["adv_dev"] + base["holdout"], cur["adv_dev"] + cur["holdout"])
                 if b["grade"] != "correct" and x["grade"] == "correct"]
        broke = [x["text"] for s in sets for b, x in zip(base[s], cur[s]) if b["grade"] == "correct" and x["grade"] != "correct"]
        changed = [(s, x["text"], f"{b['act']}({b['fl'] or ''})", f"{x['act']}({x['fl'] or ''})") for s in sets
                   for b, x in zip(base[s], cur[s]) if (b["act"], b["fl"]) != (x["act"], x["fl"])]
        table.append({"fix": f, "pass": ok, "broken_conditions": bad, "fixed": fixed, "newly_wrong": broke, "changed": changed,
                      **{s: counts(cur[s]) for s in sets}})
        if ok:
            accepted.append(f)
    final = run(sets, accepted)
    ok, bad = check(base, final)
    if not ok:
        # 합쳤을 때 깨지면 앞에서부터 하나씩 더하며 깨지지 않는 것만 남긴다
        acc2 = []
        for f in accepted:
            if check(base, run(sets, acc2 + [f]))[0]:
                acc2.append(f)
        accepted = acc2
        final = run(sets, accepted)
        ok, bad = check(base, final)
    res = {"accepted": accepted, "final_pass": ok, "final_broken": bad, "per_fix": table,
           "v1": {s: counts(base[s]) for s in sets}, "v2": {s: counts(final[s]) for s in sets},
           "v1_false_press": {s: false_press(base[s]) for s in sets}, "v2_false_press": {s: false_press(final[s]) for s in sets}}
    for name, R in (("v1", base), ("v2", final)):
        adv = R["adv_dev"]
        res[f"{name}_adv_by_type"] = {t: counts([x for x in adv if x["type"] == t]) for t in ("neg2", "unreal", "floor", "vocab", "meta")}
        res[f"{name}_adv_nodeb"] = counts([x for x in adv if not x["debatable"]])
    with open(OUT / "sentences.csv", "w", encoding="utf-8", newline="") as fp:
        w = csv.writer(fp)
        w.writerow(["set", "text", "expected", "v1", "v1_grade", "v2", "v2_grade"])
        for s in sets:
            for b, x in zip(base[s], final[s]):
                w.writerow([s, b["text"], f"{b['exp']}({b['floor'] or ''})", f"{b['act']}({b['fl'] or ''})", b["grade"],
                            f"{x['act']}({x['fl'] or ''})", x["grade"]])
    (OUT / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))
    nlu.RULE_V2 = set(accepted)


if __name__ == "__main__":
    main()
