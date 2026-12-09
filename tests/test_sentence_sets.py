"""문장 집합 누수 검사 (v2 작업 2).

기존 집합 사이 겹침은 이미 생긴 일이라 고칠 수 없다. 대신 지금 목록을 고정해 두고,
새 겹침이 생기면(문장을 추가하거나 바꿔서) 실패하게 한다. 새 평가 집합(team 등)은 겹침 0이어야 한다.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments" / "v2"))
import overlap  # noqa: E402

# 2026-12-09 기준 기존 집합 사이 겹침(유사도 >= 0.8). results/v2/sentence_overlap.md에 공개.
KNOWN = {
    ("dev", "holdout"): 3,
    ("dev", "checks"): 7,
    ("dev", "adv_dev"): 3,
    ("checks", "adv_dev"): 2,
}


def _count(rows):
    c = {}
    for r in rows:
        key = tuple(sorted((r["set_a"], r["set_b"]), key=["dev", "holdout", "checks", "adv_dev"].index))
        c[key] = c.get(key, 0) + 1
    return c


def test_no_exact_duplicate_inside_each_set():
    for name, s in overlap.known_sets().items():
        normed = [overlap.norm(x) for x in s]
        assert len(normed) == len(set(normed)), name


def test_known_overlaps_do_not_grow():
    got = _count(overlap.all_overlaps(overlap.known_sets()))
    assert got == KNOWN, got


def test_holdout_has_no_exact_copy_of_dev():
    rows = overlap.pairs("dev", overlap.known_sets()["dev"], "holdout", overlap.known_sets()["holdout"])
    assert not any(r["exact"] for r in rows)


def test_team_set_is_independent_if_present():
    p = ROOT / "data" / "commands_team.tsv"
    if not p.exists():
        return
    new = overlap.load_tsv(p)
    hits = []
    for name, s in overlap.known_sets().items():
        hits += overlap.pairs("team", new, name, s)
    assert not hits, hits[:5]
