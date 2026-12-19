"""움직이기 전 경로 충돌 검사 (v2 작업 9, 팀원 elevbot의 PlanningWorld를 단순화해 가져옴).

계획 모델에 쓰는 것: 로봇 기구학(IK의 FK 전용 data), 고정 물체 geom(휠체어·바닥·옆 탁자, 위치가 설계로 정해진 것),
인식한 패널 평면. 시뮬레이터의 패널·버튼 위치(정답)는 쓰지 않는다. 패널은 '인식한 라벨 앞면 평면'으로만 본다.
움직이는 물체(큐브)는 계획 모델에 없다.

규칙
- 팔 geom(손목 캡슐 제외)은 라벨 앞면 평면보다 MARGIN 앞에 있어야 한다(패널 범위 안에서).
- 손목 캡슐은 누름 직선 구간에서만 평면을 지나갈 수 있다(그 구간은 검사하지 않는다).
- 팔 geom은 고정 물체와 MARGIN 이상 떨어져 있어야 한다(base_link·link1은 받침대에 붙어 있어 뺀다).

패널 범위: 격자 맞춤이 준 패널 중심이 있으면 그 둘레(설계 치수 + 2 cm), 없으면 목표 버튼 둘레를 넉넉히
(목표가 어느 칸이든 패널 전체를 덮는 크기) 본다.
평면까지 거리: 캡슐·원통은 축 양끝과 반지름으로 정확히 계산하고, 상자는 꼭짓점으로 계산한다.
"""
import mujoco
import numpy as np

from .perception import plane_axes

MARGIN = 0.005
PANEL_HALF = (0.145 + 0.02, 0.20 + 0.02)      # 패널 앞면 반폭(가로, 세로) [m]: 설계 치수 0.145 × 0.20 + 2 cm
PANEL_HALF_FALLBACK = (0.22, 0.35)            # 패널 중심을 모를 때 목표 버튼 둘레(어느 칸이 목표여도 패널 전체를 덮음)
N_JOINT_SAMPLES = 25
FIXED_BODIES = ("world", "wheelchair_base", "side_table")


class PathChecker:
    def __init__(self, model, ik):
        self.m = model
        self.ik = ik                    # ik.data를 FK에 쓴다
        base = model.body("base_link").id

        def under(b):
            while b != 0:
                if b == base:
                    return True
                b = model.body_parentid[b]
            return False

        names = {b: mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_BODY, b) for b in range(model.nbody)}
        self.arm = [g for g in range(model.ngeom) if under(model.geom_bodyid[g])]
        self.wrist = model.geom("wrist_collider").id
        fixed = {model.body(b).id for b in FIXED_BODIES}
        self.env = [g for g in range(model.ngeom) if model.geom_bodyid[g] in fixed
                    and (model.geom_contype[g] or model.geom_conaffinity[g])]
        self.arm_for_env = [g for g in self.arm if names[model.geom_bodyid[g]] not in ("base_link", "link1")]
        self._ft = np.zeros(6)

    def _fk(self, q):
        d = self.ik.data
        d.qpos[self.ik.qadr] = q
        mujoco.mj_kinematics(self.m, d)
        return d

    def _plane_dist(self, d, g, p0, normal, e1, e2, half):
        """geom의 평면(p0, normal)까지 부호 있는 최소 거리. geom이 패널 범위 밖이면 inf."""
        m = self.m
        c = d.geom_xpos[g]
        R = d.geom_xmat[g].reshape(3, 3)
        sz = m.geom_size[g]
        t = m.geom_type[g]
        if t in (mujoco.mjtGeom.mjGEOM_CAPSULE, mujoco.mjtGeom.mjGEOM_CYLINDER):
            r, h, a = sz[0], sz[1], R[:, 2]
            ends = np.array([c + a * h, c - a * h])
            if t == mujoco.mjtGeom.mjGEOM_CAPSULE:
                reach = r                                            # 구 끝
            else:
                reach = r * np.sqrt(max(0.0, 1.0 - float(a @ normal) ** 2))   # 원판 가장자리
            pts, lateral = ends, r
            dist = float(((ends - p0) @ normal).min() - reach)
        elif t == mujoco.mjtGeom.mjGEOM_BOX:
            s = np.array([[i, j, k] for i in (-1, 1) for j in (-1, 1) for k in (-1, 1)]) * sz
            pts, lateral = c + s @ R.T, 0.0
            dist = float(((pts - p0) @ normal).min())
        else:
            pts, lateral = c[None, :], float(sz[0])
            dist = float(((pts - p0) @ normal).min() - sz[0])
        rel = pts - p0
        inside = (np.abs(rel @ e1) <= half[0] + lateral) & (np.abs(rel @ e2) <= half[1] + lateral)
        return dist if inside.any() else np.inf

    def panel_clearance(self, q, center, normal, skip_wrist, panel_center=None):
        """팔 geom의 라벨 앞면 평면까지 최소 거리(패널 범위 안의 geom만). 음수면 평면 뒤."""
        d = self._fk(q)
        e1, e2 = plane_axes(normal)
        if panel_center is not None:
            p0, half = panel_center, PANEL_HALF
        else:
            p0, half = center, PANEL_HALF_FALLBACK
        worst = np.inf
        for g in self.arm:
            if skip_wrist and g == self.wrist:
                continue
            worst = min(worst, self._plane_dist(d, g, p0, normal, e1, e2, half))
        return worst

    def env_clearance(self, q):
        d = self._fk(q)
        worst = np.inf
        for a in self.arm_for_env:
            for e in self.env:
                worst = min(worst, mujoco.mj_geomDistance(self.m, d, a, e, 0.05, self._ft))
        return worst

    def check(self, q_start, plan, center, normal, line_qs=(), panel_center=None):
        """관절 보간(q_start → q_app)과 직선 구간 해들을 검사. 반환: (ok, 가장 나쁜 여유[m], 어디)."""
        worst, where = np.inf, ""
        for k in range(N_JOINT_SAMPLES + 1):
            q = q_start + (plan["q_app"] - q_start) * k / N_JOINT_SAMPLES
            pc = self.panel_clearance(q, center, normal, skip_wrist=False, panel_center=panel_center)
            ec = self.env_clearance(q)
            if min(pc, ec) < worst:
                worst, where = min(pc, ec), ("panel" if pc < ec else "env") + f"@joint{k}"
        for k, q in enumerate(line_qs):
            pc = self.panel_clearance(q, center, normal, skip_wrist=True, panel_center=panel_center)
            ec = self.env_clearance(q)
            if min(pc, ec) < worst:
                worst, where = min(pc, ec), ("panel" if pc < ec else "env") + f"@line{k}"
        return worst >= MARGIN, float(worst), where
