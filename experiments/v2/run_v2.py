"""v1·v2 파이프라인으로 시행 집합을 돌린다 (개발 확인과 사전 등록 평가 공용).

  .venv/bin/python experiments/v2/run_v2.py dev            v1 공식·추가 225회 조건(이미 본 시드), v2 코드 → results/v2/dev_seen_seeds/
  .venv/bin/python experiments/v2/run_v2.py eval v1|v2     data/eval_protocol_v2.json의 시행 → results/v2/eval_<v>/ (한 번만)
  .venv/bin/python experiments/v2/run_v2.py eval2 v1|v2    data/eval_protocol_v2_r2.json(2차 사전 등록) → results/v2/eval2_<v>/ (한 번만)

판정은 v1과 같은 protocol.judge. 추가 측정(채점 전용, 정답 사용)
  lateral_contact_mm  목표 slide가 처음 0.5 mm를 넘는 순간 손목 캡슐 끝(ee_site + 12 mm)과 라벨 중심의 법선 수직 거리
  arm_min_dist_mm     손목 캡슐을 뺀 팔 geom과 환경 geom(라벨 제외)의 최소 거리 (20 ms마다, 20 mm에서 자름)
  arm_contact         arm_min_dist_mm < 0.5
"""
import csv
import json
import sys
import time
from pathlib import Path

import mujoco
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from assist import pipeline  # noqa: E402
from assist.pipeline import CSV_COLUMNS, SceneCache, run_trial  # noqa: E402
from assist.protocol import official_trials, supplementary_trials  # noqa: E402

EXTRA = ["lateral_contact_mm", "arm_min_dist_mm", "arm_contact", "head_seen_floors", "inferred",
         "candidates_tried", "wrist_confirmed", "wrist_shift_mm", "wrist_read", "route", "clearance_mm",
         "reason", "t_wrist_ms", "grid_ambiguous"]


def _geoms(m):
    base = m.body("base_link").id

    def under(b):
        while b != 0:
            if b == base:
                return True
            b = m.body_parentid[b]
        return False
    wrist = m.geom("wrist_collider").id
    arm = [g for g in range(m.ngeom) if under(m.geom_bodyid[g]) and g != wrist]
    env = [g for g in range(m.ngeom) if not under(m.geom_bodyid[g])
           and not (mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, g) or "").startswith("label_")]
    return arm, env


class Meter:
    """Assistant._monitor를 감싸 측정 훅을 끼운다. 시행마다 target을 정해 준다."""

    def __init__(self):
        self.cache = {}
        self.target = None
        self.st = None
        orig = pipeline.Assistant._monitor
        meter = self

        def _monitor(asst):
            rec, on_step, t0 = orig(asst)
            sc = asst.scene
            m = sc.model
            if id(m) not in meter.cache:
                meter.cache[id(m)] = _geoms(m)
            arm, env = meter.cache[id(m)]
            truth = sc.truth()
            site = m.site("ee_site").id
            ft = np.zeros(6)
            st = {"k": 0, "lat": None, "dmin": np.inf}
            meter.st = st
            n = meter.target

            def hook(mm, dd):
                on_step(mm, dd)
                st["k"] += 1
                if n is not None and st["lat"] is None and sc.slides()[n] > 0.0005:
                    tip = dd.site_xpos[site] + 0.012 * dd.site_xmat[site].reshape(3, 3)[:, 2]
                    r = tip - truth[n]["center"]
                    nrm = truth[n]["normal"]
                    st["lat"] = float(np.linalg.norm(r - (r @ nrm) * nrm))
                if st["k"] % 10 == 0:
                    for a in arm:
                        for e in env:
                            v = mujoco.mj_geomDistance(mm, dd, a, e, 0.02, ft)
                            if v < st["dmin"]:
                                st["dmin"] = v
            return rec, hook, t0

        pipeline.Assistant._monitor = _monitor

    def run(self, tr, cache):
        self.target = tr.expected_floor if tr.expected_action == "PRESS" else None
        self.st = None
        row, rec = run_trial(tr, cache)
        st = self.st or {}
        rec["lateral_contact_mm"] = None if st.get("lat") is None else st["lat"] * 1000
        dmin = st.get("dmin", np.inf)
        rec["arm_min_dist_mm"] = None if dmin == np.inf else min(dmin, 0.02) * 1000
        rec["arm_contact"] = int(dmin < 0.0005)
        return row, rec


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return round(v, 3)
    if isinstance(v, list):
        return "".join(map(str, v))
    return v


def run(trials, out, version):
    if out.exists():
        sys.exit(f"이미 있음(덮어쓰지 않음): {out}")
    out.mkdir(parents=True)
    meter = Meter()
    cache = SceneCache(version=version)
    rows = []
    t0 = time.time()
    with open(out / "trials.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(CSV_COLUMNS) + EXTRA)
        w.writeheader()
        for i, tr in enumerate(trials):
            row, rec = meter.run(tr, cache)
            row.update({k: _cell(rec.get(k)) for k in EXTRA})
            w.writerow(row)
            rows.append(row)
            print(f"[{i + 1}/{len(trials)}] {tr.trial_id} {row['action']} ok={row['success']} {row['failure_type']} "
                  f"lat={row['lateral_contact_mm']} contact={row['arm_contact']} {time.time() - t0:.0f}s", flush=True)
    cache.close()
    return rows


def summarize(rows):
    by = {}
    for r in rows:
        s = by.setdefault(r["set"], {"n": 0, "success": 0, "failures": {}, "arm_contact": 0, "lateral_mm": []})
        s["n"] += 1
        s["success"] += int(r["success"])
        s["arm_contact"] += int(r["arm_contact"] or 0)
        if r["lateral_contact_mm"] != "":
            s["lateral_mm"].append(float(r["lateral_contact_mm"]))
        if r["failure_type"]:
            s["failures"][r["failure_type"]] = s["failures"].get(r["failure_type"], 0) + 1
    for s in by.values():
        lat = s.pop("lateral_mm")
        s["lateral_contact_mm"] = ({"median": round(float(np.median(lat)), 2), "max": round(max(lat), 2)}
                                   if lat else None)
    return by


def main():
    which = sys.argv[1]
    if which == "dev":
        trials = official_trials() + supplementary_trials()
        version = sys.argv[2] if len(sys.argv) > 2 else "v2"
        out = ROOT / "results" / "v2" / ("dev_seen_seeds" if version == "v2" else f"dev_seen_seeds_{version}")
    else:
        from protocol_v2 import load_trials
        version = sys.argv[2]
        rnd = "r2" if which == "eval2" else "r1"
        trials = load_trials(rnd)
        out = ROOT / "results" / "v2" / (f"eval2_{version}" if rnd == "r2" else f"eval_{version}")
    rows = run(trials, out, version)
    s = summarize(rows)
    (out / "summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(s, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
