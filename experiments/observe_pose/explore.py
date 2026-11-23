"""관찰 자세 탐색 (사후 탐색, 공식 결과 아님, 병합하지 않음). 브랜치 exp/observe-pose.

  .venv/bin/python experiments/observe_pose/explore.py stage1   후보 자세 × 작업 7 격자 검출률
  .venv/bin/python experiments/observe_pose/explore.py stage2   원래 자세 + 상위 3개, 시드 9001~9100 전체 파이프라인

- 바꾸는 것은 관찰 자세(Q_OBSERVE)뿐이다. src/assist의 상수는 고치지 않고, 이 스크립트 안에서
  assist.scene.Q_OBSERVE(reset 자세)와 assist.pipeline.Q_OBSERVE(누른 뒤 돌아갈 자세)만 바꾼다. 인식·IK·동작 코드는 그대로다.
- 후보: joint1 ∈ {−0.8, −0.4, 0, 0.4, 0.8}, joint2 ∈ {0, 0.4, 0.8, 1.2}, joint3 ∈ {−2.6, −2.1, −1.6, −1.1, −0.6}, joint4~6 = 0
  (관절 범위 안). 원래 자세는 [0, 0, −1.6, 0, 0, 0]이다.
- 후보 제외: reset 뒤 0.5초 안정화 후 목표와 관절 차이 > 0.02 rad, 또는 팔과 환경의 접촉이 있으면 제외한다.
- 1차 점수: 작업 7 격자(dz 21 × 회전 3 × dx 3, 기본 배치) 1,134버튼의 검출률.
  같으면 기준 위치 장면 head 화면에서 팔 geom이 차지하는 픽셀 비율(작을수록), 그다음 원래 자세와의 거리 순.
"""
import csv
import json
import sys
import tempfile
import time
from pathlib import Path

import mujoco
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))
import assist.pipeline as PL  # noqa: E402
import assist.scene as SC  # noqa: E402
from assist.camera import capture  # noqa: E402
from assist.perception import detect, make_templates  # noqa: E402
from assist.protocol import variation_trial  # noqa: E402

OUT = ROOT / "results" / "explore_observe_pose"
Q0 = np.array([0.0, 0.0, -1.6, 0.0, 0.0, 0.0])
J1 = [-0.8, -0.4, 0.0, 0.4, 0.8]
J2 = [0.0, 0.4, 0.8, 1.2]
J3 = [-2.6, -2.1, -1.6, -1.1, -0.6]
DZ = [round(-0.10 + 0.01 * i, 2) for i in range(21)]
YAW = [-10.0, 0.0, 10.0]
DX = [-0.10, 0.0, 0.10]
SEEDS = range(9001, 9101)


def set_pose(q):
    q = np.asarray(q, dtype=float)
    SC.Q_OBSERVE = q
    PL.Q_OBSERVE = q


def arm_geoms(m):
    """base_link와 그 자손 body의 geom (팔 전체)."""
    root = m.body("base_link").id
    bodies = set()
    for b in range(m.nbody):
        x = b
        while x > 0:
            if x == root:
                bodies.add(b)
                break
            x = m.body_parentid[x]
    return {g for g in range(m.ngeom) if m.geom_bodyid[g] in bodies}


def check_pose(scene, q, armg):
    m, d = scene.model, scene.data
    scene.reset()
    dev = float(np.max(np.abs(scene.arm_q() - q)))
    contacts = 0
    for i in range(d.ncon):
        c = d.contact[i]
        if (c.geom1 in armg) != (c.geom2 in armg):
            contacts += 1
    # 팔 픽셀 비율 (기준 위치, segmentation은 진단용으로만 씀)
    r = scene.renderer
    r.enable_segmentation_rendering()
    r.update_scene(d, camera="head_rgb")
    seg = r.render().copy()
    r.disable_segmentation_rendering()
    is_geom = seg[..., 1] == int(mujoco.mjtObj.mjOBJ_GEOM)
    arm_px = float((np.isin(seg[..., 0], list(armg)) & is_geom).mean())
    return dev, contacts, arm_px


def grid_rate(scene, templates):
    m, d = scene.model, scene.data
    det = tot = det_low = tot_low = 0
    for dx in DX:
        for yaw in YAW:
            for dz in DZ:
                scene.reset((dx, 0.0, dz), yaw, 1.0)
                frame = capture(scene.renderer, m, d)
                seen = {r["floor"] for r in detect(frame, templates)}
                truth = scene.truth()
                for n in scene.floors:
                    ok = n in seen
                    det += ok
                    tot += 1
                    if truth[n]["center"][2] < 0.865:          # 0.86 m 이하 (작업 7의 0.87 m 미만 구간과 같음)
                        det_low += ok
                        tot_low += 1
    return det, tot, det_low, tot_low


def stage1():
    OUT.mkdir(parents=True, exist_ok=True)
    cands = [Q0.copy()] + [np.array([a, b, c, 0, 0, 0.0]) for a in J1 for b in J2 for c in J3
                           if not np.allclose([a, b, c], Q0[:3])]
    rows = []
    t0 = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        scene = SC.Scene(out_dir=Path(tmp))
        armg = arm_geoms(scene.model)
        templates = make_templates(scene.floors)
        for i, q in enumerate(cands):
            set_pose(q)
            dev, con, arm_px = check_pose(scene, q, armg)
            valid = dev <= 0.02 and con == 0
            row = {"id": i, "q": " ".join(f"{x:.2f}" for x in q), "is_original": int(i == 0), "settle_dev_rad": round(dev, 4),
                   "arm_env_contacts": con, "arm_pixel_frac": round(arm_px, 4), "valid": int(valid)}
            if valid:
                det, tot, dl, tl = grid_rate(scene, templates)
                row.update(grid_detected=det, grid_n=tot, grid_rate=round(det / tot, 4),
                           low_detected=dl, low_n=tl)
            rows.append(row)
            print(i, row, f"{time.time() - t0:.0f}s", flush=True)
        scene.close()
    set_pose(Q0)
    cols = ["id", "q", "is_original", "settle_dev_rad", "arm_env_contacts", "arm_pixel_frac", "valid",
            "grid_detected", "grid_n", "grid_rate", "low_detected", "low_n"]
    with open(OUT / "stage1_candidates.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    ranked = sorted([r for r in rows if r["valid"] and not r["is_original"]],
                    key=lambda r: (-r["grid_rate"], r["arm_pixel_frac"],
                                   float(np.linalg.norm(np.array(r["q"].split(), float) - Q0))))
    top = [r["id"] for r in ranked[:3]]
    (OUT / "stage1_top3.json").write_text(json.dumps({"top3_ids": top, "top3": ranked[:3], "original": rows[0],
                                                      "n_candidates": len(rows), "n_valid": sum(r["valid"] for r in rows),
                                                      "seconds": round(time.time() - t0, 1)}, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    print("top3", top)


def stage2():
    info = json.loads((OUT / "stage1_top3.json").read_text(encoding="utf-8"))
    poses = [("original", info["original"]["q"])] + [(f"cand{r['id']}", r["q"]) for r in info["top3"]]
    trials = [variation_trial(f"E{s}", s, "explore") for s in SEEDS]
    summary = []
    for name, qs in poses:
        q = np.array(qs.split(), float)
        set_pose(q)
        cache = PL.SceneCache()
        t0 = time.time()
        rows = []
        for tr in trials:
            row, rec = PL.run_trial(tr, cache)
            row["ik_plan_ok"] = rec.get("plan_ok")
            rows.append(row)
        cache.close()
        with open(OUT / f"stage2_{name}.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        ok = [r for r in rows if r["success"] == "1"]
        ft = {}
        for r in rows:
            if r["failure_type"]:
                ft[r["failure_type"]] = ft.get(r["failure_type"], 0) + 1
        low = [r for r in rows if r["target_z"] and float(r["target_z"]) < 0.865]
        tt = sorted(float(r["t_task_s"]) for r in ok if r["t_task_s"])
        summary.append({"pose": name, "q": qs, "n": len(rows), "success": len(ok), "failures": ft,
                        "low_target_n": len(low), "low_target_success": sum(r["success"] == "1" for r in low),
                        "t_task_median_s": round(tt[len(tt) // 2], 3) if tt else None,
                        "ik_plan_fail": sum(1 for r in rows if r["ik_plan_ok"] is False),
                        "wall_s": round(time.time() - t0, 1)})
        print(summary[-1], flush=True)
    set_pose(Q0)
    (OUT / "stage2_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    {"stage1": stage1, "stage2": stage2}[sys.argv[1]]()
