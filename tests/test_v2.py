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
