"""v2 평가 조건 (사전 등록). 실행 전에 data/eval_protocol_v2.json으로 커밋한다.

  .venv/bin/python experiments/v2/protocol_v2.py write [r1|r2]   조건 파일 작성 (이미 있으면 내용 비교만)

1차(r1, data/eval_protocol_v2.json): 아래 표. 2차(r2, data/eval_protocol_v2_r2.json): 같은 구성, 시드만 20001 이상
(ID XB/XV/XL). 2차는 v2 보완(경로 검사 보완, head·wrist 불일치 시 누르지 않음) 뒤 다시 하는 평가다.

시드는 v1(1001~8100)·사후 탐색(9001~9999)과 겹치지 않는 10001 이상.
| 집합 | 시행 | 시드 | 조건 |
| v2_basic | 50 | 10001~10050 | v1 기본과 같은 분포 |
| v2_variation | 100 | 10101~10200 | v1 변화와 같은 분포 |
| v2_low | 100 | 10301~10400 | v1 변화와 같은 분포, 목표만 아래 줄(P1·P2 칸) 층 — 가림 한계를 겨냥 |
| check | 5 | 없음 | C01~C05 그대로 |
v1 코드와 v2 코드를 같은 시행에 한 번씩 돌린다. 판정은 v1과 같다(protocol.judge).
"""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from assist.protocol import (OTHER_LIMIT, STILL_JOINT, STILL_SLIDE, SUCCESS_SLIDE, TEMPLATES,  # noqa: E402
                             TIME_LIMIT, Trial, basic_trial, check_trials, variation_trial)
from assist.scene import POSITIONS  # noqa: E402

ROUNDS = {"r1": {"path": ROOT / "data" / "eval_protocol_v2.json", "base": 10000, "prefix": "W"},
          "r2": {"path": ROOT / "data" / "eval_protocol_v2_r2.json", "base": 20000, "prefix": "X"}}
PATH = ROUNDS["r1"]["path"]


def low_trial(trial_id, seed):
    """변화 조건을 그대로 뽑은 뒤, 목표를 아래 줄(P1, P2) 칸의 층 중 하나로 바꾼다(별도 난수 seed + 100000)."""
    t = variation_trial(trial_id, seed, "v2_low")
    rng = np.random.default_rng(seed + 100000)
    slot = int(rng.integers(1, 3))                           # 1 또는 2
    floor = int(t.perm[slot - 1]) + 1                        # P(i)에 놓인 층 = perm[i-1] + 1
    assert t.layout[floor] == POSITIONS[slot]
    tmpl = int(rng.integers(0, 5))
    d = dict(t.__dict__)
    d.update(text=TEMPLATES[tmpl].format(n=floor), expected_floor=floor, template=tmpl)
    return Trial(**d)


def all_trials(rnd="r1"):
    b, p = ROUNDS[rnd]["base"], ROUNDS[rnd]["prefix"]
    return ([basic_trial(f"{p}B{i:03d}", b + i, "v2_basic") for i in range(1, 51)]
            + [variation_trial(f"{p}V{i:03d}", b + 100 + i, "v2_variation") for i in range(1, 101)]
            + [low_trial(f"{p}L{i:03d}", b + 300 + i) for i in range(1, 101)]
            + check_trials())


EVAL_FILES = ["src/assist/pipeline.py", "src/assist/pipeline_v2.py", "src/assist/perception.py",
              "src/assist/panel_grid.py", "src/assist/planning.py", "src/assist/motion.py", "src/assist/ik.py",
              "src/assist/scene.py", "src/assist/camera.py", "src/assist/nlu.py", "src/assist/reasons.py",
              "src/assist/protocol.py", "experiments/v2/run_v2.py", "experiments/v2/protocol_v2.py"]


def build(rnd="r1"):
    trials = all_trials(rnd)
    return {
        "description": "v2 평가 조건. 실행 전에 커밋한다. v1 코드와 v2 코드를 같은 시행에 한 번씩 돌린다.",
        "success_criteria": {"success_slide_m": SUCCESS_SLIDE, "other_limit_m": OTHER_LIMIT,
                             "still_slide_m": STILL_SLIDE, "still_joint_rad": STILL_JOINT,
                             "time_limit_s": TIME_LIMIT, "judge": "assist.protocol.judge (v1과 같음)"},
        "extra_metrics": {
            "lateral_contact_mm": "목표 slide가 처음 0.5 mm를 넘는 순간 손목 캡슐 끝(ee_site + 12 mm)과 정답 라벨 중심의 "
                                  "법선에 수직인 거리. 채점 전용(정답 사용)",
            "arm_contact": "손목 캡슐을 뺀 팔 geom과 환경(휠체어·패널·버튼·탁자·큐브·바닥) 거리 < 0.5 mm가 있었던 시행 수 "
                           "(20 ms마다 mj_geomDistance). v1은 충돌이 꺼져 있어 관통으로도 나타날 수 있다",
            "time": "t_task_s (시뮬레이션 시간), t_wrist_ms"},
        "versions": {"v1": "main과 같은 파이프라인(Assistant, detect, 적분 보상 없음, 팔 충돌 손목 캡슐·손가락 패드만)",
                     "v2": "AssistantV2 (detect_v2, 패널 격자 + wrist 확인, 경로 충돌 검사, 적분 보상, 팔 전체 충돌)"},
        "trials": [{"trial_id": t.trial_id, "set": t.set, "seed": t.seed, "text": t.text,
                    "expected_action": t.expected_action, "expected_floor": t.expected_floor,
                    "dpos": [round(v, 6) for v in t.dpos], "yaw_deg": round(t.yaw_deg, 6),
                    "light": round(t.light, 6), "layout": t.layout_str} for t in trials],
        "code_sha256": {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in EVAL_FILES},
    }


def load_trials(rnd="r1"):
    """커밋된 조건 파일과 지금 생성한 조건·코드 해시가 같을 때만 시행 목록을 돌려준다."""
    saved = json.loads(ROUNDS[rnd]["path"].read_text(encoding="utf-8"))
    now = build(rnd)
    if saved["trials"] != now["trials"]:
        sys.exit("조건이 커밋된 파일과 다르다")
    bad = [f for f, h in saved["code_sha256"].items() if now["code_sha256"].get(f) != h]
    if bad:
        sys.exit(f"사전 등록 뒤 바뀐 코드: {bad}")
    return all_trials(rnd)


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "write":
        rnd = sys.argv[2] if len(sys.argv) > 2 else "r1"
        path = ROUNDS[rnd]["path"]
        if path.exists():
            same = json.loads(path.read_text(encoding="utf-8")) == build(rnd)
            sys.exit(f"이미 있음. 지금 코드·조건과 같은가: {same}")
        data = build(rnd)
        if rnd == "r2":
            data["description"] = ("v2 2차 평가 조건(보완 뒤). 실행 전에 커밋한다. 1차(eval_protocol_v2.json)와 같은 구성, 시드만 20001 이상. "
                                   "v1 코드와 v2 코드를 같은 시행에 한 번씩 돌린다.")
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"작성: {path} ({len(all_trials(rnd))}개 시행)")
