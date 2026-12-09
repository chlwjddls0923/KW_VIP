"""사유 코드 (v2 작업 4). 판정은 바뀌지 않고 사유만 붙는다."""
from assist import nlu
from assist.reasons import MESSAGES, explain, message_ko

SEEN = [1, 2, 3, 4, 5, 6]


def _reason(text, seen=SEEN):
    p = nlu.parse(text)
    g = nlu.ground(p, seen)
    stage = "ground" if (p["intent"] == "PRESS" and g["action"] != "PRESS") else "nlu"
    return g["action"], explain(p, g["action"], g["floor"], stage=stage)


def test_examples():
    assert _reason("3층 버튼을 눌러줘") == ("PRESS", "ok")
    assert _reason("잠깐 기다려") == ("WAIT", "wait")
    assert _reason("3층 누르지 마") == ("WAIT", "forbidden")
    assert _reason("7층 버튼을 눌러줘") == ("REJECT", "not_in_scene")
    assert _reason("3층 버튼을 눌러줘", seen=[1, 2]) == ("REJECT", "not_in_scene")
    assert _reason("3층이나 4층 눌러줘") == ("CLARIFY", "multi_target")
    assert _reason("버튼 눌러줘") == ("CLARIFY", "ambiguous")
    assert _reason("3층 눌렀어?") == ("REJECT", "not_command")
    assert _reason("오늘 날씨 어때?") == ("REJECT", "out_of_scope")


def test_every_reason_has_message():
    for k in MESSAGES:
        assert message_ko(k, 3)
