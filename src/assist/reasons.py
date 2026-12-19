"""행동 사유 코드와 한국어 안내 (v2 작업 4, 팀원 elevbot의 사유 분류를 따름).

판정(nlu.parse, nlu.ground, pipeline)은 바꾸지 않는다. 이미 나온 결과에 사유만 붙인다.
  explain(parsed, action, floor=None, stage="nlu") → 사유 코드
  message_ko(reason, floor=None) → 사용자에게 보일 문장

사유 코드 (팀원 코드와 같은 이름은 같은 뜻):
  ok              누른다
  wait            기다리라는 명령
  forbidden       누르지 말라는 명령(부정된 누르기·금지)
  not_in_scene    해석한 층이 장면에서 보이지 않음 (팀원 코드와 같음. 인식 미검출도 여기에 든다)
  unreachable     IK가 1 mm 안에 수렴하지 않음
  multi_target    층 후보가 둘 이상
  ambiguous       누르라는 뜻은 있으나 층을 정할 수 없음(방향만, 층 없음)
  not_command     지금 누르라는 명령이 아님(과거, 조건, 질문, 다른 행위) — 이 프로젝트에서 추가한 코드
  out_of_scope    층·누르기와 관계없는 문장
  mismatch        (v2) head가 읽은 숫자와 wrist가 가까이서 읽은 숫자가 달라 누르지 않음 — 이 프로젝트에서 추가한 코드
"""

MESSAGES = {
    "ok": "{n}층 버튼을 누릅니다",
    "wait": "대기합니다",
    "forbidden": "누르지 않고 대기합니다",
    "not_in_scene": "{n}층 버튼이 보이지 않아 수행할 수 없습니다",
    "unreachable": "{n}층 버튼에 팔이 닿지 않아 수행할 수 없습니다",
    "multi_target": "누를 층이 여러 개입니다. 한 층만 말씀해 주세요",
    "ambiguous": "몇 층 버튼을 누를까요?",
    "not_command": "지금 누르라는 명령으로 보이지 않아 움직이지 않습니다",
    "out_of_scope": "엘리베이터 버튼 누르기와 관계없는 명령이라 수행하지 않습니다",
    "mismatch": "{n}층 버튼 숫자가 가까이서 다르게 보여 누르지 않습니다",
}

_NEG_KINDS = {"press_neg", "other_neg"}


def explain(parsed, action, floor=None, stage="nlu"):
    """parsed: nlu.parse 결과. action: 최종 행동(PRESS/WAIT/CLARIFY/REJECT).
    stage: 'nlu'(해석 단계에서 멈춤), 'ground'(보이는 층 확인에서 멈춤), 'plan'(IK에서 멈춤)."""
    if action == "PRESS":
        return "ok"
    if stage == "ground":
        return "not_in_scene"
    if stage == "plan":
        return "unreachable"
    kinds = [e[1] for e in parsed.get("events", [])]
    if action == "WAIT":
        return "forbidden" if any(k in _NEG_KINDS for k in kinds) else "wait"
    if action == "CLARIFY":
        return "multi_target" if len(parsed.get("candidates", [])) > 1 else "ambiguous"
    # REJECT
    if action == "REJECT" and parsed.get("intent") == "PRESS":
        return "not_in_scene"                       # 해석은 PRESS인데 보이는 층이 아님
    # 층도 '누르기' 낱말도 없으면 버튼과 관계없는 문장('휠체어 앞으로 이동해'도 여기)
    has_floor = bool(parsed.get("floors"))
    if not has_floor and "press" not in kinds:
        return "out_of_scope"
    return "not_command"


def message_ko(reason, floor=None):
    return MESSAGES[reason].format(n=floor if floor is not None else "?")
