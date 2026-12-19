"""v2 파이프라인 (팀원 elevbot에서 가져온 보완 5~9). v1 Assistant는 그대로 두고 run만 바꾼다.

흐름: 관찰 자세 → parse → (PRESS 아니면 멈춤)
      → head 촬영 → detect_v2(RANSAC 평면, 1:1 할당) → 파란 성분으로 패널 격자 맞춤
      → 목표 층 후보: 읽은 라벨이 있으면 그 중심, 없으면 라벨을 못 읽은 칸들(아래 줄부터)
      → 후보마다: IK → 경로 충돌 검사(필요하면 15 cm 후퇴 경유점 1회) → 접근 자세로 이동
        → wrist 촬영으로 목표 숫자 확인·중심 보정
          · 격자로 추정한 칸에서 다른 숫자가 보이면 관찰 자세로 돌아가 다음 칸
          · head가 읽은 버튼인데 wrist가 같은 자리에서 다른 숫자를 읽으면 누르지 않고 돌아온다(mismatch)
          · head가 읽은 버튼을 wrist가 못 읽으면(숫자가 화면에 없음) head 추정으로 누른다
      → 보정한 접근점에서 직선 누름 → 결과 → 대기 자세.
제어: 적분 보상(KI 8/s, motion.KI). IK는 손목 캡슐 끝을 맞춘다. 장면: 팔 전체 충돌(Scene(arm_collision=True)).
판단과 동작에는 시뮬레이터 정답을 쓰지 않는다. 사전 정보: 패널 설계의 버튼 배치(2×3 격자)와 패널에 쓰인 숫자 목록.

설계 선택(발표에서 밝힐 것): head가 목표 층을 못 읽었지만 그 층이 패널에 쓰인 숫자(1~6층)이면, 가려졌다고 보고
가까이 가서 확인한다. 그래서 끝내 못 찾고 '수행 불가'로 답하는 경우에도 팔은 접근했다가 돌아온다.
패널에 없는 층(7층 등)은 움직이지 않고 바로 거절한다.

기록 열의 뜻: seen_floors = head 또는 wrist로 읽은 층(판정용), head_seen_floors = head만 읽은 층,
t_ik_ms = 접근 자세 IK 1회 시간(v1과 같은 뜻, 마지막으로 시도한 후보 기준).
"""
import time

import mujoco
import numpy as np

from . import nlu
from .camera import capture
from .motion import Controller
from .panel_grid import empty_slots, fit_grid
from .perception import blue_blobs, blue_mask, detect_v2
from .pipeline import Assistant
from .planning import PathChecker
from .reasons import explain, message_ko
from .scene import Q_OBSERVE

WRIST_MATCH = 0.04          # wrist에서 읽은 목표 중심이 후보 중심에서 4 cm 안이어야 같은 버튼으로 본다
WRIST_MAX_SHIFT = 0.03      # wrist 보정량 상한 3 cm
RETREAT = 0.15              # 충돌 시 법선 방향 15 cm 후퇴 경유점
MAX_CANDIDATES = 3
LINE_SAMPLES = 6
WRIST_SIZE = (480, 640)


class AssistantV2(Assistant):
    def __init__(self, scene, mode="full", say=print):
        super().__init__(scene, mode=mode, say=say)
        self.ctl = Controller(scene.model, scene.data, integral=True, tip_ik=True)
        self.checker = PathChecker(scene.model, self.ctl.ik)
        self._wrist = None

    @property
    def wrist_renderer(self):
        if self._wrist is None:
            self._wrist = mujoco.Renderer(self.scene.model, height=WRIST_SIZE[0], width=WRIST_SIZE[1])
        return self._wrist

    def close(self):
        if self._wrist is not None:
            self._wrist.close()
            self._wrist = None

    def _line_qs(self, plan):
        qs, q = [], plan["q_app"]
        for k in range(1, LINE_SAMPLES + 1):
            p = plan["p_app"] + (plan["p_press"] - plan["p_app"]) * k / LINE_SAMPLES
            q, _, _ = self.ctl.ik.solve(p, plan["z_des"], q, max_nfev=20, tip=self.ctl.tip)
            qs.append(q)
        return qs

    def _safe_route(self, plan, center, normal, panel_center=None):
        """반환: (경유 자세 목록 또는 None, 최소 여유 m, 위치)."""
        q0 = self.ctl.q_cmd.copy()
        line = self._line_qs(plan)
        ok, worst, where = self.checker.check(q0, plan, center, normal, line, panel_center)
        if ok:
            return [plan["q_app"]], worst, where
        # 법선 방향 15 cm 후퇴 경유점 1회
        p_ret = center + RETREAT * normal
        q_ret, e, _ = self.ctl.ik.solve(p_ret, -normal, plan["q_app"], tip=self.ctl.tip)
        if e > 0.002:
            return None, worst, where
        ok1, w1, wh1 = self.checker.check(q0, {"q_app": q_ret}, center, normal, (), panel_center)
        ok2, w2, wh2 = self.checker.check(q_ret, plan, center, normal, line, panel_center)
        if ok1 and ok2:
            return [q_ret, plan["q_app"]], min(w1, w2), "waypoint"
        return None, min(w1, w2), wh1 if w1 < w2 else wh2

    def _wrist_read(self, n, center):
        sc = self.scene
        t = time.perf_counter()
        fr = capture(self.wrist_renderer, sc.model, sc.data, camera="wrist_rgb")
        dets = detect_v2(fr, self.templates)
        ms = (time.perf_counter() - t) * 1000
        near = [r for r in dets if np.linalg.norm(r["center"] - center) <= WRIST_MATCH]
        hit = [r for r in near if r["floor"] == n]
        return (hit[0] if hit else None), [r["floor"] for r in near], ms

    def run(self, text):
        sc, d = self.scene, self.scene.data
        self.ctl.sync()
        rec, on_step, t0 = self._monitor()
        self.ctl.step_hooks = [on_step]
        out = rec
        out.update(text=text, mode="v2", messages=[], action=None, floor=None, parsed_intent=None,
                   parsed_floor=None, seen_floors=[], plan_ok=None, tilt_deg=None, t_parse_ms=None,
                   t_perception_ms=None, t_ik_ms=None, t_task=None, detections=[], reason=None,
                   inferred=False, candidates_tried=0, wrist_confirmed=None, wrist_shift_mm=None,
                   wrist_read=[], t_wrist_ms=None, route=None, clearance_mm=None, grid_ok=None,
                   grid_ambiguous=None)

        # 1) 명령 해석 (v1과 같음)
        t = time.perf_counter()
        parsed = nlu.parse(text)
        out["t_parse_ms"] = (time.perf_counter() - t) * 1000
        out["parsed_intent"], out["parsed_floor"] = parsed["intent"], parsed["floor"]
        out["parsed"] = {k: parsed[k] for k in ("scores", "events", "candidates")}
        if parsed["intent"] != "PRESS":
            out["action"] = parsed["intent"]
            out["reason"] = explain(parsed, parsed["intent"])
            return self._finish_still(out, message_ko(out["reason"]))
        n = parsed["floor"]

        # 2) head 인식 + 격자
        t = time.perf_counter()
        frame = capture(sc.renderer, sc.model, d)
        blue = blue_mask(frame)                              # 파란 마스크는 한 번만 계산
        dets = detect_v2(frame, self.templates, blue=blue)
        grid = None
        if dets:
            grid = fit_grid(dets, blue_blobs(frame, dets[0]["normal"], dets[0]["center"], blue=blue))
        out["t_perception_ms"] = (time.perf_counter() - t) * 1000
        out["grid_ok"] = grid is not None
        targets = {r["floor"]: (r["center"], r["normal"]) for r in dets}
        out["detections"] = [{"floor": r["floor"], "score": r["score"], "margin": r["margin"],
                              "center": r["center"].tolist()} for r in dets]
        out["seen_floors"] = sorted(targets)
        out["head_seen_floors"] = sorted(targets)

        # 3) 후보
        if n in targets:
            cands = [(targets[n][0], targets[n][1], "head")]
        elif n in self.templates and grid is not None:
            cands = [(c, grid["normal"], f"grid_slot{k}") for k, c in empty_slots(grid)][:MAX_CANDIDATES]
            out["inferred"] = True
        else:
            cands = []
        if not cands:
            g = nlu.ground(parsed, out["seen_floors"])
            out["action"], out["floor"] = g["action"], g["floor"]
            out["reason"] = explain(parsed, g["action"], g["floor"], stage="ground")
            return self._finish_still(out, message_ko(out["reason"], n))

        # 4) 후보마다 접근 → wrist 확인
        chosen, mismatch = None, False
        panel_center = grid["panel_center"] if grid is not None else None
        out["grid_ambiguous"] = grid["ambiguous"] if grid is not None else None
        for center, normal, src in cands:
            out["candidates_tried"] += 1
            plan = self.ctl.plan_press(center, normal)
            out["t_ik_ms"] = plan["t_ik_ms"]
            out["plan_ok"], out["tilt_deg"] = plan["ok"], plan["tilt_deg"]
            if not plan["ok"]:
                continue
            route, clear, where = self._safe_route(plan, center, normal, panel_center)
            out["clearance_mm"] = clear * 1000
            if route is None:
                out["route"] = f"blocked:{where}"
                continue
            out["route"] = "direct" if len(route) == 1 else "waypoint"
            if out["candidates_tried"] == 1:
                msg = f"{n}층 버튼으로 다가갑니다" + (" (가려져 있어 가까이서 확인합니다)" if src != "head" else "")
                self.say(msg)
                out["messages"].append(msg)
            for q in route:
                self.ctl.move_joint(q, 2.0 if q is route[-1] else 1.5)
            self.ctl.hold(0.2)
            hit, read, ms = self._wrist_read(n, center)
            out["t_wrist_ms"], out["wrist_read"] = ms, read
            if hit is not None and np.linalg.norm(hit["center"] - center) <= WRIST_MAX_SHIFT:
                out["wrist_confirmed"] = True
                if n not in out["seen_floors"]:              # head는 못 봤지만 wrist로 읽었다
                    out["seen_floors"] = sorted(out["seen_floors"] + [n])
                out["wrist_shift_mm"] = float(np.linalg.norm(hit["center"] - center) * 1000)
                chosen = (hit["center"], hit["normal"], plan)
                break
            if src == "head":
                out["wrist_confirmed"] = False
                if read and n not in read:            # 같은 자리에서 다른 숫자를 읽었다: 누르지 않고 돌아온다
                    mismatch = True
                    self.ctl.move_joint(Q_OBSERVE, 2.0)
                    break
                chosen = (center, normal, plan)       # wrist 화면에 숫자가 없다: head 추정으로 누른다
                break
            self.ctl.move_joint(Q_OBSERVE, 2.0)       # 다른 숫자였다: 돌아가서 다음 칸

        if chosen is None:
            out["action"], out["floor"] = "REJECT", n
            if mismatch:
                out["reason"] = "mismatch"
            elif out["route"] and out["route"].startswith("blocked"):
                out["reason"] = "unreachable"
            elif out["plan_ok"] is False and out["route"] is None:
                out["reason"] = "unreachable"
            else:
                out["reason"] = "not_in_scene"
            return self._finish_still(out, message_ko(out["reason"], n))

        # 5) 보정한 중심으로 다시 풀고 누르기
        center, normal, plan0 = chosen
        plan = self.ctl.plan_from_current(center, normal)
        if not plan["ok"]:
            plan = plan0
        out["action"], out["floor"], out["reason"] = "PRESS", n, "ok"
        msg = f"{n}층 버튼을 누릅니다"
        self.say(msg)
        out["messages"].append(msg)
        self.ctl.press_from_approach(plan, plan0["p_app"], Q_OBSERVE)
        out["t_task"] = d.time - t0
        peak = out["max_slide"][n] * 1000 if n in out["max_slide"] else 0.0
        msg = (f"{n}층 버튼 눌림 확인 ({peak:.1f} mm)" if peak >= 10.0
               else f"{n}층 버튼이 눌리지 않았습니다 ({peak:.1f} mm)")
        self.say(msg)
        out["messages"].append(msg)
        return out

