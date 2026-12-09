"""움직이기 전 경로 충돌 검사 (v2 작업 9, 팀원 elevbot의 PlanningWorld를 단순화해 가져옴).

계획 모델에 쓰는 것: 로봇 기구학(IK의 FK 전용 data), 휠체어·바닥 geom(로봇에 붙은 고정 물체), 인식한 패널 평면.
시뮬레이터의 패널·버튼 위치(정답)는 쓰지 않는다. 패널은 '인식한 라벨 앞면 평면'으로만 본다.

규칙
- 팔 geom(손목 캡슐 제외)은 라벨 앞면 평면보다 MARGIN 앞에 있어야 한다(패널 범위 안에서).
- 손목 캡슐은 누름 직선 구간에서만 평면을 지나갈 수 있다(그 구간은 검사하지 않는다).
- 팔 geom은 휠체어·바닥과 MARGIN 이상 떨어져 있어야 한다(base_link·link1은 받침대에 붙어 있어 뺀다).
"""
import mujoco
import numpy as np

from .perception import plane_axes

MARGIN = 0.005
PANEL_HALF = (0.20, 0.25)          # 패널 앞면 반폭(가로, 세로) [m]: 설계 치수보다 넉넉히
N_JOINT_SAMPLES = 25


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
        fixed_env_bodies = {model.body("wheelchair_base").id, 0}
        self.env = [g for g in range(model.ngeom) if model.geom_bodyid[g] in fixed_env_bodies
                    and (model.geom_contype[g] or model.geom_conaffinity[g])]
        self.arm_for_env = [g for g in self.arm if names[model.geom_bodyid[g]] not in ("base_link", "link1")]
        self._ft = np.zeros(6)

    def _fk(self, q):
        d = self.ik.data
        d.qpos[self.ik.qadr] = q
        mujoco.mj_kinematics(self.m, d)
        return d

    def _geom_points(self, d, g):
        """geom 표면 쪽 대표점들(캡슐·원통은 축 양끝 ± 반지름 방향 4개, 상자는 꼭짓점)."""
        m = self.m
        c = d.geom_xpos[g]
        R = d.geom_xmat[g].reshape(3, 3)
        sz = m.geom_size[g]
        t = m.geom_type[g]
        if t in (mujoco.mjtGeom.mjGEOM_CAPSULE, mujoco.mjtGeom.mjGEOM_CYLINDER):
            r, h = sz[0], sz[1]
            ends = [c + R[:, 2] * h, c - R[:, 2] * h]
            pts = []
            for e in ends:
                for v in (R[:, 0], -R[:, 0], R[:, 1], -R[:, 1]):
                    pts.append(e + v * r)
                if t == mujoco.mjtGeom.mjGEOM_CAPSULE:
                    pts.append(e)
            return np.array(pts), (r if t == mujoco.mjtGeom.mjGEOM_CAPSULE else 0.0)
        if t == mujoco.mjtGeom.mjGEOM_BOX:
            s = np.array([[i, j, k] for i in (-1, 1) for j in (-1, 1) for k in (-1, 1)]) * sz
            return c + s @ R.T, 0.0
        return c[None, :], float(sz[0])

    def panel_clearance(self, q, center, normal, skip_wrist):
        """팔 geom의 라벨 앞면 평면까지 최소 거리(패널 범위 안 점만). 음수면 평면 뒤."""
        d = self._fk(q)
        e1, e2 = plane_axes(normal)
        worst = np.inf
        for g in self.arm:
            if skip_wrist and g == self.wrist:
                continue
            pts, r = self._geom_points(d, g)
            rel = pts - center
            inside = (np.abs(rel @ e1) <= PANEL_HALF[0]) & (np.abs(rel @ e2) <= PANEL_HALF[1])
            if inside.any():
                worst = min(worst, float((rel[inside] @ normal).min() - r))
        return worst

    def env_clearance(self, q):
        d = self._fk(q)
        worst = np.inf
        for a in self.arm_for_env:
            for e in self.env:
                worst = min(worst, mujoco.mj_geomDistance(self.m, d, a, e, 0.05, self._ft))
        return worst

    def check(self, q_start, plan, center, normal, line_qs=()):
        """관절 보간(q_start → q_app)과 직선 구간 해들을 검사. 반환: (ok, 가장 나쁜 여유[m], 어디)."""
        worst, where = np.inf, ""
        for k in range(N_JOINT_SAMPLES + 1):
            q = q_start + (plan["q_app"] - q_start) * k / N_JOINT_SAMPLES
            pc = self.panel_clearance(q, center, normal, skip_wrist=False)
            ec = self.env_clearance(q)
            if min(pc, ec) < worst:
                worst, where = min(pc, ec), ("panel" if pc < ec else "env") + f"@joint{k}"
        for k, q in enumerate(line_qs):
            pc = self.panel_clearance(q, center, normal, skip_wrist=True)
            ec = self.env_clearance(q)
            if min(pc, ec) < worst:
                worst, where = min(pc, ec), ("panel" if pc < ec else "env") + f"@line{k}"
        return worst >= MARGIN, float(worst), where
