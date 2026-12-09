"""v1 detect와 v2 detect_v2를 같은 장면에서 비교 (v2 작업 5·6 확인용, 개발 시험).

  .venv/bin/python experiments/v2/stress_perception.py   → results/v2/stress_perception.json

장면: 공식 B01~B10, V01~V10 조건(시드는 이미 본 것이므로 개발 시험이다).
교란: (a) 패널 밖(왼쪽 위 배경)에 검출된 버튼 영상을 복사한 가짜 후보, (b) RGB 가우스 잡음 σ=3, 5 (시드 0).
지표: 맞게 읽은 라벨 수(정답 중심 1 cm 안), 6개를 모두 읽은 장면 수, 법선 최대 오차(도).
"""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from assist.camera import Frame, capture  # noqa: E402
from assist.perception import detect, detect_v2, make_templates  # noqa: E402
from assist.protocol import official_trials  # noqa: E402
from assist.scene import Scene  # noqa: E402


def ang(a, b):
    return float(np.degrees(np.arccos(np.clip(abs(a @ b), -1, 1))))


def main():
    rng = np.random.default_rng(0)
    res = {k: {"v1": [], "v2": []} for k in ("clean", "fake", "noise3", "noise5")}
    for tr in official_trials()[:20]:
        sc = Scene(layout=tr.layout)
        sc.reset(tr.dpos, tr.yaw_deg, tr.light)
        T = make_templates(sc.floors)
        fr = capture(sc.renderer, sc.model, sc.data)
        truth = sc.truth()
        n0 = truth[1]["normal"]
        r = detect(fr, T)[0]
        u, v = (int(x) for x in fr.project(r["center"]))
        rgb = fr.rgb.copy()
        rgb[60:150, 60:150] = fr.rgb[v - 45:v + 45, u - 45:u + 45]
        frames = {"clean": fr, "fake": Frame(rgb, fr.depth, fr.fovy, fr.cam_xpos, fr.cam_xmat)}
        for s in (3, 5):
            noisy = np.clip(fr.rgb + rng.normal(0, s, fr.rgb.shape), 0, 255).astype(np.uint8)
            frames[f"noise{s}"] = Frame(noisy, fr.depth, fr.fovy, fr.cam_xpos, fr.cam_xmat)
        for key, F in frames.items():
            for name, fn in (("v1", detect), ("v2", detect_v2)):
                dd = fn(F, T)
                ok = sum(1 for x in dd if np.linalg.norm(x["center"] - truth[x["floor"]]["center"]) < 0.01)
                res[key][name].append({"ok": ok, "n": len(dd),
                                       "normal_err": max([ang(x["normal"], n0) for x in dd], default=None)})
        sc.close()
    out = {}
    for key, by in res.items():
        out[key] = {}
        for name, rows in by.items():
            errs = [r["normal_err"] for r in rows if r["normal_err"] is not None]
            out[key][name] = {"labels_ok": sum(r["ok"] for r in rows), "labels_total": 6 * len(rows),
                              "wrong_labels": sum(r["n"] - r["ok"] for r in rows),
                              "scenes_all6": sum(r["ok"] == 6 for r in rows),
                              "max_normal_err_deg": round(max(errs), 2) if errs else None}
    p = ROOT / "results" / "v2" / "stress_perception.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
