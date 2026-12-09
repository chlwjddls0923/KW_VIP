"""팔 링크 관통 검사 (v2 작업 3, 팀원 elevbot의 '팔 전체 충돌'을 기록만 하는 방식으로 가져옴).

  .venv/bin/python experiments/v2/penetration.py official        공식 20회 + 명령 점검 5회
  .venv/bin/python experiments/v2/penetration.py supplementary   추가 200회
  .venv/bin/python experiments/v2/penetration.py baseline        고정 좌표 기준선 20회

v1 장면·코드 그대로 다시 돌리면서(충돌은 켜지 않음), 충돌이 꺼진 팔 geom 8개(base_link, link1~5, link7·8 본체)와
환경 geom(휠체어, 패널, 버튼, 탁자, 큐브, 바닥)의 부호 있는 거리를 mj_geomDistance로 잰다(10 스텝 = 20 ms마다).
거리 < 0이면 관통이다. 시작 자세에서 이미 겹친 쌍(팔 받침대 위 base_link 등)은 따로 표시한다.
같은 시드로 다시 돌린 행이 커밋된 trials.csv와 같은지도 함께 확인한다(시간 열 제외).
출력: results/v2/penetration/<set>/ (pairs.csv, trials.csv, summary.json)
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
from assist import pipeline  # noqa: E402
from assist.pipeline import SceneCache, run_trial  # noqa: E402
from assist.protocol import baseline_trials, official_trials, supplementary_trials  # noqa: E402

EVERY = 10
DISTMAX = 0.05
PEN_TOL = -0.001          # 1 mm 넘게 겹치면 관통으로 센다
TIME_COLS = {"t_parse_ms", "t_perception_ms", "t_ik_ms"}
OUT = ROOT / "results" / "v2" / "penetration"


def geom_sets(m):
    base = m.body("base_link").id

    def under(b):
        while b != 0:
            if b == base:
                return True
            b = m.body_parentid[b]
        return False

    arm = [g for g in range(m.ngeom) if under(m.geom_bodyid[g]) and m.geom_contype[g] == 0]
    env = [g for g in range(m.ngeom) if not under(m.geom_bodyid[g]) and (m.geom_contype[g] or m.geom_conaffinity[g])]
    return arm, env


def gname(m, g):
    n = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, g)
    b = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_BODY, m.geom_bodyid[g])
    return n or f"{b}_geom{g}"


class Probe:
    def __init__(self, m):
        self.m = m
        self.arm, self.env = geom_sets(m)
        self.pairs = [(a, e) for a in self.arm for e in self.env]
        self.fromto = np.zeros(6)

    def dist(self, d):
        return np.array([mujoco.mj_geomDistance(self.m, d, a, e, DISTMAX, self.fromto) for a, e in self.pairs])

    def start(self, d):
        self.k = 0
        self.d0 = self.dist(d)
        self.dmin = self.d0.copy()

    def hook(self, _m, d):
        self.k += 1
        if self.k % EVERY == 0:
            np.minimum(self.dmin, self.dist(d), out=self.dmin)


def closest_moving(p):
    """base_link(움직이지 않음)를 뺀 팔 geom 중 환경에 가장 가까이 간 쌍과 거리(mm). 50 mm 넘으면 50."""
    m = p.m
    cand = [j for j, (a, _e) in enumerate(p.pairs) if m.geom_bodyid[a] != m.body("base_link").id]
    j = min(cand, key=lambda j: p.dmin[j])
    a, e = p.pairs[j]
    return f"{gname(m, a)}~{gname(m, e)}:{p.dmin[j] * 1000:.1f}mm"


def install(probe_box):
    """Assistant.run이 매번 step_hooks를 새로 만들므로 _monitor를 감싸 탐침 훅을 끼운다."""
    orig = pipeline.Assistant._monitor

    def _monitor(self):
        rec, on_step, t0 = orig(self)
        probe = probe_box.setdefault(id(self.scene.model), Probe(self.scene.model))
        probe.start(self.scene.data)
        probe_box["current"] = probe

        def both(m, d):
            on_step(m, d)
            probe.hook(m, d)
        return rec, both, t0
    pipeline.Assistant._monitor = _monitor


def main(which):
    trials = {"official": official_trials, "supplementary": supplementary_trials, "baseline": baseline_trials}[which]()
    ref_dir = ROOT / "results" / {"official": "official_run1", "supplementary": "supplementary",
                                  "baseline": "baseline_run1"}[which]
    with open(ref_dir / "trials.csv", encoding="utf-8") as f:
        ref = {r["trial_id"]: r for r in csv.DictReader(f)}
    out = OUT / which
    out.mkdir(parents=True, exist_ok=True)
    box = {}
    install(box)
    cache = SceneCache(mode="baseline_fixed" if which == "baseline" else "full")
    pair_rows, trial_rows = [], []
    t0 = time.time()
    for i, tr in enumerate(trials):
        row, rec = run_trial(tr, cache)
        p = box["current"]
        m = p.m
        diff = [k for k in row if k not in TIME_COLS and str(row[k]) != str(ref[tr.trial_id].get(k))]
        pen = [(j, float(p.dmin[j]), float(p.d0[j])) for j in range(len(p.pairs)) if p.dmin[j] < PEN_TOL]
        new_pen = [x for x in pen if x[2] >= PEN_TOL]           # 시작 자세에서는 겹치지 않았던 쌍
        trial_rows.append({"trial_id": tr.trial_id, "action": row["action"], "success": row["success"],
                           "same_as_v1": int(not diff), "diff_cols": ";".join(diff),
                           "n_pen_pairs": len(pen), "n_new_pen_pairs": len(new_pen),
                           "min_dist_mm": round(float(p.dmin.min()) * 1000, 2),
                           "closest_moving": closest_moving(p),
                           "worst_new_pen": "" if not new_pen else
                           f"{gname(m, p.pairs[min(new_pen, key=lambda x: x[1])[0]][0])}~"
                           f"{gname(m, p.pairs[min(new_pen, key=lambda x: x[1])[0]][1])}:"
                           f"{min(x[1] for x in new_pen) * 1000:.1f}mm"})
        for j, dm, d0 in pen:
            a, e = p.pairs[j]
            pair_rows.append({"trial_id": tr.trial_id, "arm_geom": gname(m, a), "env_geom": gname(m, e),
                              "min_dist_mm": round(dm * 1000, 2), "start_dist_mm": round(d0 * 1000, 2),
                              "new": int(d0 >= PEN_TOL)})
        print(f"[{i + 1}/{len(trials)}] {tr.trial_id} {row['action']} ok={row['success']} same={not diff} "
              f"new_pen={len(new_pen)} {time.time() - t0:.0f}s", flush=True)
    cache.close()
    for name, rows in (("trials.csv", trial_rows), ("pairs.csv", pair_rows)):
        if rows:
            with open(out / name, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
    s = {"set": which, "n": len(trial_rows), "every_steps": EVERY, "pen_tol_m": PEN_TOL,
         "same_as_v1": sum(r["same_as_v1"] for r in trial_rows),
         "trials_with_new_penetration": sum(r["n_new_pen_pairs"] > 0 for r in trial_rows),
         "trials_with_any_penetration": sum(r["n_pen_pairs"] > 0 for r in trial_rows),
         "new_pen_by_pair": {}, "seconds": round(time.time() - t0, 1)}
    for r in pair_rows:
        if r["new"]:
            k = f"{r['arm_geom']}~{r['env_geom']}"
            s["new_pen_by_pair"][k] = s["new_pen_by_pair"].get(k, 0) + 1
    (out / "summary.json").write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(s, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "official")
