"""패널 격자로 가려진 버튼 위치 추정 (v2 작업 7, 팀원 elevbot의 '다른 라벨 기준 재조준'을 바꿔 가져옴).

사전 정보(패널 설계): 버튼 배치 2열 3행(scene.POSITIONS, 가로 14 cm, 세로 10 cm 간격)과 '패널을 마주 보면 패널 +x가 왼쪽'.
어느 칸에 어느 층이 있는지는 모른다(변화 조건에서 섞인다).
읽은 라벨 중심과 파란 성분 중심(라벨을 못 읽은 버튼도 파란 부분은 보인다)을 격자에 맞춰 평행이동을 구한다.
라벨이 없는 칸의 중심을 돌려주고, 그 칸의 층은 wrist 카메라로 가까이서 읽어 확인한다(pipeline).
"""
import numpy as np

from .perception import plane_axes
from .scene import POSITIONS

FIT_TOL = 0.01            # 읽은 라벨 중심이 칸 중심에서 1 cm 안
BLOB_TOL = 0.035          # 파란 성분 중심이 칸 중심에서 3.5 cm(버튼 반지름) 안
SIGN_X = -1.0             # 패널 +x = 마주 볼 때 왼쪽 = -e1


def fit_grid(dets, blobs=()):
    """dets: detect 결과(1개 이상), blobs: 파란 성분 중심 3D 목록. 반환 dict 또는 None.
    가설(읽은 라벨 i ↔ 칸 k)마다 평행이동을 정하고, 라벨 잔차가 1 cm 안인 가설 중 파란 성분이 칸에 가장 많이
    떨어지고(동률이면 칸 밖 성분이 적고, 잔차가 작은) 가설을 고른다."""
    if not dets:
        return None
    normal = dets[0]["normal"]
    e1, e2 = plane_axes(normal)
    ab = np.array([[d["center"] @ e1, d["center"] @ e2] for d in dets])
    bb = np.array([[b @ e1, b @ e2] for b in blobs]) if len(blobs) else np.zeros((0, 2))
    depth = float(np.median([d["center"] @ normal for d in dets]))
    slots = list(POSITIONS)
    offs = np.array([[SIGN_X * POSITIONS[k][0], POSITIONS[k][1]] for k in slots])
    best, best_key = None, None
    tie_count = {}                                   # (on, -off)별 가설 수: 최선과 같은 점수의 가설이 둘 이상이면 모호
    seen_t = []
    for i in range(len(dets)):
        for k in range(len(slots)):
            t0 = ab[i] - offs[k]
            dist = np.linalg.norm(ab[:, None, :] - (offs[None, :, :] + t0), axis=-1)
            near = dist.argmin(axis=1)
            if len(set(near.tolist())) < len(dets):
                continue
            t = (ab - offs[near]).mean(axis=0)
            res = float(np.linalg.norm(ab - (offs[near] + t), axis=1).max())
            if res > FIT_TOL or any(np.linalg.norm(t - u) < 1e-3 for u in seen_t):
                continue
            seen_t.append(t)
            if len(bb):
                bd = np.linalg.norm(bb[:, None, :] - (offs[None, :, :] + t), axis=-1).min(axis=1)
                on, off = int((bd <= BLOB_TOL).sum()), int((bd > BLOB_TOL).sum())
            else:
                on = off = 0
            key = (on, -off, -res)
            tie_count[key[:2]] = tie_count.get(key[:2], 0) + 1
            if best_key is None or key > best_key:
                best_key, best = key, (res, t, near)
    if best is None:
        return None
    res, t, near = best
    centers = {k: e1 * (offs[j][0] + t[0]) + e2 * (offs[j][1] + t[1]) + normal * depth
               for j, k in enumerate(slots)}
    seen = {slots[j]: dets[i]["floor"] for i, j in enumerate(near.tolist())}
    return {"centers": centers, "seen": seen, "residual": res, "normal": normal.copy(),
            "panel_center": e1 * t[0] + e2 * t[1] + normal * depth,   # 패널 원점(버튼 배치 기준점)을 라벨 앞면 평면에 놓은 점
            "blobs_on": best_key[0], "blobs_off": -best_key[1], "ambiguous": tie_count[best_key[:2]] > 1}


def empty_slots(grid):
    """라벨을 읽지 못한 칸을 아래 줄부터(낮은 버튼이 가려지기 쉬우므로) 돌려준다: [(slot, center)]."""
    out = [(k, c) for k, c in grid["centers"].items() if k not in grid["seen"]]
    return sorted(out, key=lambda kc: float(kc[1][2]))
