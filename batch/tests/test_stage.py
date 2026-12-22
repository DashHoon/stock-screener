"""latest.json의 '지금 볼 상승 패턴' 선택 규칙."""

import pandas as pd

from batch.output import writer
from batch.patterns.stage import UP_DONE, UP_FORMING, pick_up_pattern
from batch.patterns.util import PatternHit
from batch.patterns import PATTERN_KINDS
from batch.patterns.double import DoublePattern


def hit(kind, level, done=None, **kw):
    return PatternHit(kind=kind, completed_at=done, forming=done is None,
                      neckline=level, points=[(0, level), (5, level)], **kw)


def test_kinds_exist():
    assert UP_DONE <= set(PATTERN_KINDS)
    assert UP_FORMING - {"pat_tri_sym"} <= UP_DONE


def test_done_on_last_bar_wins_over_forming():
    done = hit("pat_tri_asc", 90, done=9)
    assert pick_up_pattern([hit("pat_wedge_fall", 100), done], 10, 100) is done


def test_older_completion_and_bearish_are_ignored():
    pats = [hit("pat_tri_asc", 90, done=8), hit("pat_double_top", 100),
            hit("pat_tri_sym_down", 100, done=9)]
    assert pick_up_pattern(pats, 10, 100) is None


def test_nearest_breakout_line_is_picked():
    near = hit("pat_tri_sym", 102)
    assert pick_up_pattern([hit("pat_tri_asc", 110), near], 10, 100) is near


def test_pattern_already_closing_below_is_skipped():
    assert pick_up_pattern([hit("pat_tri_sym", 101, pending="down")], 10, 100) is None
    assert pick_up_pattern([hit("pat_tri_asc", 101, pending="down", pending_against=True)], 10, 100) is None


def test_double_pattern_type_has_no_pending_field():
    fields = {f: 0 for f in DoublePattern.__dataclass_fields__}
    fields.update(kind="pat_double_bottom", neckline=103.0, completed_at=None, forming=True)
    p = DoublePattern(**fields)
    assert pick_up_pattern([p], 10, 100) is p


def test_output_fields():
    n = 30
    ind = pd.DataFrame({c: [100.0] * n for c in ("open", "high", "low", "close", "volume", "rsi")})
    up, other = hit("pat_tri_asc", 102.345), hit("pat_wedge_fall", 120)
    row = writer.stock_entry("000001", "가", ind, {}, up=up)
    assert row["up"] == {"k": "pat_tri_asc", "lv": 102.34} or row["up"]["lv"] == 102.35
    assert "up" not in writer.stock_entry("000001", "가", ind, {})
    assert writer.stock_entry("1", "가", ind, {}, up=hit("pat_tri_asc", 9, done=29))["up"]["done"] == 1
    pats = writer.mini_payload(ind, [other, up], up=up)["pats"]
    assert [p.get("a") for p in pats] == [None, 1]
