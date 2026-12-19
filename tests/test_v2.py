"""v2 작업 5~9 (팀원 elevbot에서 가져온 보완)."""
import numpy as np

from assist.camera import capture
from assist.motion import APPROACH_DIST, PRESS_DEPTH, TOOL_TIP, Controller
from assist.panel_grid import empty_slots, fit_grid
from assist.perception import blue_blobs, detect, detect_v2, make_templates
from assist.pipeline import SceneCache, run_trial
from assist.protocol import supplementary_trials
from assist.scene import POSITIONS, Scene


def _sv024():
    return {t.trial_id: t for t in supplementary_trials()}["SV024"]


def test_detect_v2_matches_v1_on_clean_scene():
    sc = Scene()
    sc.reset()
    T = make_templates(sc.floors)
    fr = capture(sc.renderer, sc.model, sc.data)
    a, b = detect(fr, T), detect_v2(fr, T)
    sc.close()
    assert [r["floor"] for r in a] == [r["floor"] for r in b] == [1, 2, 3, 4, 5, 6]
    for x, y in zip(a, b):
        assert np.linalg.norm(x["center"] - y["center"]) < 1e-3


def test_grid_recovers_hidden_bottom_row():
    tr = _sv024()
    sc = Scene(layout=tr.layout)
    sc.reset(tr.dpos, tr.yaw_deg, tr.light)
    T = make_templates(sc.floors)
    fr = capture(sc.renderer, sc.model, sc.data)
    dets = detect_v2(fr, T)
    truth = sc.truth()
    g = fit_grid(dets, blue_blobs(fr, dets[0]["normal"], dets[0]["center"]))
    sc.close()
    assert tr.expected_floor not in {d["floor"] for d in dets}          # head는 5층을 못 읽는다
    inv = {pos: f for f, pos in sc.layout.items()}
    for k, c in g["centers"].items():
        assert np.linalg.norm(c - truth[inv[POSITIONS[k]]]["center"]) < 0.003
    assert any(inv[POSITIONS[k]] == tr.expected_floor for k, _ in empty_slots(g))


def test_v1_controller_targets_unchanged():
    sc = Scene()
    ctl = Controller(sc.model, sc.data)
    c, n = np.array([0.4, -0.7, 1.0]), np.array([0.0, 1.0, 0.0])
    app, press = ctl._targets(c, n)
    assert np.allclose(app, c + (APPROACH_DIST + TOOL_TIP) * n)
    assert np.allclose(press, c + (TOOL_TIP - PRESS_DEPTH) * n)
    assert not ctl.integral and ctl.tip == 0.0
    sc.close()


def test_arm_collision_option():
    sc = Scene(arm_collision=True)
    m = sc.model
    for name in ("wrist_collider", "finger_pad_left"):
        g = m.geom(name).id
        assert (m.geom_contype[g], m.geom_conaffinity[g]) == (2, 1)
    sc.close()


def test_v2_presses_button_hidden_from_head():
    cache = SceneCache(version="v2")
    row, rec = run_trial(_sv024(), cache)
    cache.close()
    assert rec["inferred"] and rec["wrist_confirmed"]
    assert row["success"] == "1", row


def test_shuffle_seed_interface():
    """계획서 단계 1 인터페이스: Scene(shuffle_seed=…)는 shuffled_layout과 같은 배치를 만든다."""
    from assist.scene import shuffled_layout
    sc = Scene(shuffle_seed=7)
    assert sc.layout == shuffled_layout(7)
    sc.close()


def test_grid_panel_center_matches_panel_origin():
    sc = Scene()
    sc.reset((0.02, -0.01, -0.03), 5.0, 1.0)
    T = make_templates(sc.floors)
    fr = capture(sc.renderer, sc.model, sc.data)
    dets = detect_v2(fr, T)
    g = fit_grid(dets, blue_blobs(fr, dets[0]["normal"], dets[0]["center"]))
    d = sc.data
    p = d.xpos[sc.panel_id]
    r = d.xmat[sc.panel_id].reshape(3, 3)
    truth = sc.truth()
    # 패널 원점을 라벨 앞면 평면으로 옮긴 점
    plane_pt = p + r[:, 1] * float((truth[1]["center"] - p) @ r[:, 1])
    sc.close()
    assert np.linalg.norm(g["panel_center"] - plane_pt) < 0.003
    assert g["ambiguous"] is False


def test_cylinder_plane_distance_is_exact():
    """원통·캡슐의 평면 거리 해석식이 테두리를 촘촘히 뽑은 값과 0.1 mm 안에서 같다."""
    import mujoco
    from assist.motion import Controller
    from assist.planning import PathChecker
    from assist.perception import plane_axes
    sc = Scene(arm_collision=True)
    ctl = Controller(sc.model, sc.data)
    chk = PathChecker(sc.model, ctl.ik)
    m = sc.model
    n = np.array([0.3, 0.9, 0.2])
    n /= np.linalg.norm(n)
    e1, e2 = plane_axes(n)
    q = np.array([0.3, 1.2, -0.8, 0.4, 0.6, 0.2])
    d = chk._fk(q)
    p0 = d.geom_xpos[m.geom("wrist_collider").id] + 0.3 * n
    for g in chk.arm:
        t = m.geom_type[g]
        if t not in (mujoco.mjtGeom.mjGEOM_CYLINDER, mujoco.mjtGeom.mjGEOM_CAPSULE):
            continue
        got = chk._plane_dist(d, g, p0, n, e1, e2, (10.0, 10.0))
        c, R, (r, h) = d.geom_xpos[g], d.geom_xmat[g].reshape(3, 3), m.geom_size[g][:2]
        ang = np.linspace(0, 2 * np.pi, 3600, endpoint=False)
        ring = np.cos(ang)[:, None] * R[:, 0] + np.sin(ang)[:, None] * R[:, 1]
        if t == mujoco.mjtGeom.mjGEOM_CYLINDER:
            pts = np.concatenate([c + s * h * R[:, 2] + r * ring for s in (-1, 1)])
            ref = ((pts - p0) @ n).min()
        else:
            ref = min(((c + s * h * R[:, 2] - p0) @ n) for s in (-1, 1)) - r
        assert abs(got - ref) < 1e-4, (g, got, ref)
    sc.close()


def test_v2_does_not_press_when_head_and_wrist_disagree(monkeypatch):
    """head가 읽은 목표 버튼을 wrist가 다른 숫자로 읽으면 누르지 않고 관찰 자세로 돌아온다."""
    from assist import pipeline_v2
    from assist.scene import Q_OBSERVE
    tr = {t.trial_id: t for t in supplementary_trials()}["SB001"]
    wrong = 1 if tr.expected_floor != 1 else 2
    monkeypatch.setattr(pipeline_v2.AssistantV2, "_wrist_read", lambda self, n, c: (None, [wrong], 0.0))
    cache = SceneCache(version="v2")
    row, rec = run_trial(tr, cache)
    q_end = cache.scene.arm_q()
    cache.close()
    assert rec["action"] == "REJECT" and rec["reason"] == "mismatch"
    assert max(rec["max_slide"].values()) < 0.001
    assert np.abs(q_end - Q_OBSERVE).max() < 0.05
