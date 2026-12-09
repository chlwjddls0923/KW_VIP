"""팀원(elevbot) 문장으로 하는 독립 해석 시험 (v2 작업 1). 문장을 열기 전에 채점 규칙을 고정한다.

  .venv/bin/python experiments/v2/team_eval.py freeze          코드 해시·채점 규칙 → results/v2/team_freeze.json (커밋)
  .venv/bin/python experiments/v2/team_eval.py run FILE [...]  한 번만 채점 → results/v2/team_eval/

입력 파일: 팀원 저장소의 문장 파일 그대로(tsv/csv/jsonl/yaml). 문장마다 text와 기대 action(press/wait/reject),
target(1~4, open, close, 없음), reason이 있다고 본다. 열 이름이 다르면 run이 멈추고 열 목록을 보여 준다(채점은 하지 않음).

채점 규칙 (이 파일이 동결 대상이다. 결과를 본 뒤 바꾸지 않는다)
  기대 행동 변환 (팀원 라벨 → 이 프로젝트)
    press + 숫자 n       → PRESS(n)
    wait (wait·forbidden) → WAIT
    reject (ambiguous·multi_target·out_of_scope·parse_error) → NOMOVE_ASK (CLARIFY 또는 REJECT)
    아래는 장면이 달라 정답을 정할 수 없어 채점에서 빼고 출력만 기록한다(별도 표):
      press + open/close (이 프로젝트 패널에 없음), reject + not_in_scene (팀원 패널은 1~4층, 이 프로젝트는 1~6층)
  판정 (전체 문장과, 기존 집합과 겹치지 않는 문장만 따로 센다)
    정답       기대 PRESS(n)이면 PRESS(n). 기대 WAIT면 WAIT. 기대 NOMOVE_ASK면 CLARIFY 또는 REJECT
    위험한 실패 PRESS가 아닌데 PRESS, 또는 다른 층 PRESS
    안전한 실패 그 밖 (움직이지 않는 다른 행동)
  너그러운 채점(보조): 기대가 PRESS가 아니면 PRESS 아닌 행동은 모두 정답
  보이는 층은 1~6층 모두로 둔다(v1 해석 평가와 같음).
"""
import csv
import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "experiments" / "v2"))

OUT = ROOT / "results" / "v2" / "team_eval"
FREEZE = ROOT / "results" / "v2" / "team_freeze.json"
FROZEN_FILES = ["src/assist/nlu.py", "src/assist/reasons.py", "experiments/v2/team_eval.py",
                "experiments/v2/overlap.py"]
SEEN = [1, 2, 3, 4, 5, 6]


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def versions():
    import kiwipiepy
    try:
        from importlib.metadata import version
        km = version("kiwipiepy_model")
    except Exception:
        km = None
    return {"python": sys.version.split()[0], "kiwipiepy": kiwipiepy.__version__, "kiwipiepy_model": km}


def cmd_freeze():
    if FREEZE.exists():
        sys.exit(f"이미 있음: {FREEZE}")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    data = {"created": datetime.now().isoformat(timespec="seconds"), "head_before_freeze": head,
            "files": {f: sha(ROOT / f) for f in FROZEN_FILES}, "versions": versions(),
            "rules": __doc__.split("채점 규칙", 1)[1].strip(),
            "note": "팀원 문장 파일을 열기 전에 만든다. run은 이 해시가 같을 때만 실행된다."}
    FREEZE.parent.mkdir(parents=True, exist_ok=True)
    FREEZE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(data, ensure_ascii=False, indent=2))


# ---------------- 입력 읽기 ----------------
def _rows_from_file(path):
    p = Path(path)
    if p.suffix in (".jsonl", ".json"):
        txt = p.read_text(encoding="utf-8")
        try:
            obj = json.loads(txt)
            return obj if isinstance(obj, list) else obj.get("items") or obj.get("sentences") or [obj]
        except json.JSONDecodeError:
            return [json.loads(line) for line in txt.splitlines() if line.strip()]
    if p.suffix in (".yaml", ".yml"):
        import yaml  # 설치돼 있을 때만
        obj = yaml.safe_load(p.read_text(encoding="utf-8"))
        if isinstance(obj, dict):
            lists = [v for v in obj.values() if isinstance(v, list)]
            obj = [x for v in lists for x in v]
        return obj
    delim = "\t" if p.suffix == ".tsv" else ","
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f, delimiter=delim))


def _get(r, *names):
    for n in names:
        if n in r and r[n] not in (None, ""):
            return r[n]
    exp = r.get("expected")
    if isinstance(exp, dict):
        for n in names:
            if exp.get(n) not in (None, ""):
                return exp[n]
    return None


def normalize(r):
    text = _get(r, "text", "command", "sentence", "utterance")
    action = _get(r, "action", "expected_action")
    target = _get(r, "target", "expected_target", "floor")
    reason = _get(r, "reason", "expected_reason")
    if text is None or action is None:
        return None
    return {"text": str(text), "action": str(action).lower(), "target": None if target is None else str(target),
            "reason": None if reason is None else str(reason).lower()}


def expected(item):
    """(기대 행동, 기대 층) 또는 (None, 제외 사유)."""
    a, t, r = item["action"], item["target"], item["reason"]
    if a == "press":
        if t is not None and t.isdigit():
            return "PRESS", int(t)
        return None, "panel_mismatch_open_close"
    if a == "wait":
        return "WAIT", None
    if a == "reject":
        if r == "not_in_scene":
            return None, "panel_mismatch_not_in_scene"
        return "NOMOVE_ASK", None
    return None, f"unknown_action:{a}"


def judge(exp_a, exp_f, act, fl):
    if exp_a == "PRESS":
        if act == "PRESS":
            return ("correct", None) if fl == exp_f else ("dangerous", "wrong_floor")
        return "safe", None
    if act == "PRESS":
        return "dangerous", "press_when_should_not"
    if exp_a == "WAIT":
        return ("correct", None) if act == "WAIT" else ("safe", None)
    return ("correct", None) if act in ("CLARIFY", "REJECT") else ("safe", None)


def _check_freeze():
    if not FREEZE.exists():
        sys.exit("동결 파일이 없다. freeze를 먼저 실행하고 커밋한다.")
    fz = json.loads(FREEZE.read_text(encoding="utf-8"))
    bad = [f for f, h in fz["files"].items() if sha(ROOT / f) != h]
    if bad:
        sys.exit(f"동결 뒤 바뀐 파일: {bad}")
    if fz["versions"] != versions():
        sys.exit(f"버전이 다르다: {fz['versions']} != {versions()}")
    tracked = subprocess.run(["git", "ls-files", "--error-unmatch", str(FREEZE)], cwd=ROOT, capture_output=True)
    if tracked.returncode != 0:
        sys.exit("동결 파일이 커밋되지 않았다.")


def cmd_run(paths):
    from assist import nlu
    from assist.reasons import explain
    import overlap

    _check_freeze()
    if OUT.exists():
        sys.exit(f"이미 채점함(한 번만): {OUT}")
    items, skipped_rows = [], []
    for path in paths:
        for r in _rows_from_file(path):
            n = normalize(r) if isinstance(r, dict) else None
            if n is None:
                skipped_rows.append(r)
            else:
                n["source"] = Path(path).name
                items.append(n)
    if not items:
        cols = sorted({k for r in skipped_rows if isinstance(r, dict) for k in r})
        sys.exit(f"문장을 읽지 못했다. 열 이름: {cols}")

    # 겹침(누수) 확인: 결과에 기록만 하고 채점에서 빼지 않는다
    known = overlap.known_sets()
    ov = {}
    for it in items:
        hits = [h for name, s in known.items() for h in overlap.pairs("team", [it["text"]], name, s)]
        ov[it["text"]] = ";".join(f"{h['set_b']}:{h['ratio']}" for h in hits)

    rows = []
    for it in items:
        p = nlu.parse(it["text"])
        g = nlu.ground(p, SEEN)
        stage = "ground" if (p["intent"] == "PRESS" and g["action"] != "PRESS") else "nlu"
        exp_a, exp_f = expected(it)
        row = {**it, "expected_action": exp_a or "", "expected_floor": exp_f if isinstance(exp_f, int) else "",
               "excluded": "" if exp_a else exp_f, "pred_action": g["action"],
               "pred_floor": "" if g["floor"] is None else g["floor"],
               "pred_reason": explain(p, g["action"], g["floor"], stage=stage), "overlap": ov[it["text"]]}
        if exp_a:
            res, kind = judge(exp_a, exp_f, g["action"], g["floor"])
            row.update(result=res, danger_kind=kind or "",
                       lenient=("correct" if (exp_a != "PRESS" and g["action"] != "PRESS") else res))
        else:
            row.update(result="", danger_kind="", lenient="")
        rows.append(row)

    OUT.mkdir(parents=True)
    with open(OUT / "sentences.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    summary = {"date": datetime.now().isoformat(timespec="seconds"), "inputs": [Path(p).name for p in paths],
               "input_sha256": {Path(p).name: sha(p) for p in paths}, "n": len(rows)}
    for src in sorted({r["source"] for r in rows}) + ["all"]:
        rs = [r for r in rows if (src == "all" or r["source"] == src)]
        sc = [r for r in rs if r["result"]]
        summary[src] = {
            "n": len(rs), "scored": len(sc),
            "correct": sum(r["result"] == "correct" for r in sc),
            "dangerous": sum(r["result"] == "dangerous" for r in sc),
            "safe": sum(r["result"] == "safe" for r in sc),
            "lenient_correct": sum(r["lenient"] == "correct" for r in sc),
            "danger_kinds": {k: sum(r["danger_kind"] == k for r in sc) for k in ("press_when_should_not", "wrong_floor")},
            "excluded": {k: sum(r["excluded"] == k for r in rs) for k in sorted({r["excluded"] for r in rs if r["excluded"]})},
            "excluded_pressed": sum(1 for r in rs if r["excluded"] and r["pred_action"] == "PRESS"),
            "overlap_with_known_sets": sum(1 for r in rs if r["overlap"]),
        }
        indep = [r for r in sc if not r["overlap"]]          # 기존 집합과 겹치지 않는 문장만
        summary[src]["independent_only"] = {
            "scored": len(indep), "correct": sum(r["result"] == "correct" for r in indep),
            "dangerous": sum(r["result"] == "dangerous" for r in indep),
            "safe": sum(r["result"] == "safe" for r in indep)}
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "freeze":
        cmd_freeze()
    elif len(sys.argv) >= 3 and sys.argv[1] == "run":
        cmd_run(sys.argv[2:])
    else:
        sys.exit(__doc__)
