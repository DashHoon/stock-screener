"""지지선·저항선 탐지."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from batch import config
from batch.output import writer
from batch.patterns.levels import Level, chart_levels, detect_levels, level_signals


def _path(*knots: tuple[int, float]) -> list[float]:
    """(봉, 종가) 꼭짓점을 직선으로 이은 종가 경로."""
    xs, ys = zip(*knots)
    return list(np.interp(np.arange(xs[-1] + 1), xs, ys))


def frame(closes: list[float]) -> pd.DataFrame:
    c = np.asarray(closes, dtype=float)
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({
        "date": pd.bdate_range("2026-01-01", periods=len(c)).strftime("%Y-%m-%d"),
        "open": o, "high": np.maximum(o, c) + 0.5, "low": np.minimum(o, c) - 0.5,
        "close": c, "volume": 1000.0,
    })


# 100 부근에서 두 번(20봉, 50봉) 막히고 80~82로 밀렸다가 다시 올라온다
BASE = [(0, 80), (20, 100), (35, 82), (50, 100), (65, 82)]


def mirror(df: pd.DataFrame) -> pd.DataFrame:
    """가격을 뒤집는다 (저항 ↔ 지지)."""
    return df.assign(open=180 - df.open, close=180 - df.close,
                     high=180 - df.low, low=180 - df.high)


SIDES = pytest.mark.parametrize("side,flip", [("res", lambda d: d), ("sup", mirror)])


@SIDES
def test_near_then_break_then_gone(side, flip):
    df = flip(frame(_path(*BASE, (82, 99.5), (84, 100), (87, 106), (92, 107))))
    now = lambda n: level_signals(detect_levels(df.iloc[:n].reset_index(drop=True)), n)  # noqa: E731

    assert not any(k.startswith(f"sr_{side}") for k in now(75))   # 아직 멀다
    assert now(83)[f"sr_{side}_near"] == 0
    assert f"sr_{side}_break" not in now(83)

    lv, = [x for x in detect_levels(df) if x.side == side and x.broken_at is not None]
    assert lv.touches == (20, 50)
    day = lv.broken_at
    assert 85 <= day <= 87
    assert now(day + 1)[f"sr_{side}_break"] == 0
    assert f"sr_{side}_near" not in now(day + 1)       # 뚫은 선은 더 이상 '근접'이 아니다
    assert now(len(df))[f"sr_{side}_break"] == len(df) - 1 - day


@SIDES
def test_single_touch_is_not_a_level(side, flip):
    df = flip(frame(_path((0, 80), (20, 100), (40, 82), (58, 99.5))))
    assert not [x for x in detect_levels(df) if x.side == side]


@SIDES
def test_wick_through_the_line_is_not_a_break(side, flip):
    df = frame(_path(*BASE, (82, 99)))
    df.loc[82, "high"] = 102.5
    df = flip(df)
    mine = [x for x in detect_levels(df) if x.side == side]
    assert mine and all(x.broken_at is None for x in mine)


def test_touches_too_close_count_once():
    # 고점 둘이 SR_TOUCH_GAP보다 붙어 있으면 한 번 막힌 것이다
    df = frame(_path((0, 80), (20, 100), (24, 88), (28, 100), (45, 82), (60, 99)))
    assert config.SR_TOUCH_GAP > 8
    assert not [x for x in detect_levels(df) if x.side == "res"]


@SIDES
def test_closing_beyond_the_line_too_often_is_not_a_level(side, flip):
    # 두 번째 고점 뒤 100.6 근처(돌파 폭 미만)에서 한참 머문다
    df = flip(frame(_path(*BASE, (82, 99.5))))
    assert [x for x in detect_levels(df) if x.side == side]
    stay = flip(frame(_path(*BASE, (82, 99.5), (84, 100.9), (100, 100.9))))
    assert not [x for x in detect_levels(stay) if x.side == side and x.near]


def test_different_prices_do_not_merge_when_atr_is_large():
    # ATR이 커져도 접점 허용 폭은 SR_TOUCH_MAX_PCT를 넘지 않는다
    df = frame(_path((0, 80), (20, 100), (35, 60), (50, 95), (65, 60), (75, 80)))
    df["high"] += 6
    df["low"] -= 6
    assert not [x for x in detect_levels(df) if x.side == "res"]


def test_ahnlab_real_levels_replay_the_same_without_later_bars():
    df = pd.read_csv(Path(__file__).parent / "fixtures/053800_patterns.csv")
    events = [x for x in detect_levels(df) if x.broken_at is not None]
    assert events
    for x in events:
        cut = df.iloc[: x.broken_at + 1].reset_index(drop=True)
        assert x in detect_levels(cut)
        assert not any(y.side == x.side and y.touches == x.touches and y.broken_at is not None
                       for y in detect_levels(cut.iloc[:-1].reset_index(drop=True)))


def test_first_touch_of_a_recent_break_stays_inside_the_published_chart():
    # 검색에는 걸리는데 차트에 선이 없는 일이 없어야 한다 (145020, 2026-12-22: 하루 차이로 빠졌다)
    assert config.SR_LOOKBACK + config.RECENT_MAX_BARS <= config.CHART_DAILY_BARS
    rise = config.SR_LOOKBACK - 1          # 첫 접점(20봉)에서 돌파까지의 봉 수
    for gap, found in ((rise, True), (rise + 1, False)):
        df = frame(_path((0, 80), (20, 100), (35, 82), (50, 100), (65, 82), (19 + gap, 99), (20 + gap, 106)))
        hit = [x for x in detect_levels(df) if x.side == "res" and x.broken_at == 20 + gap]
        assert bool(hit and hit[0].touches[0] == 20) == found


def test_short_history_returns_nothing():
    assert detect_levels(frame([100.0] * 10)) == []


def test_signals_keep_latest_break_and_drop_old_ones():
    n = 200
    lvs = [Level("res", 100, (1, 20), broken_at=n - 11), Level("res", 110, (30, 60), broken_at=n - 4),
           Level("sup", 90, (1, 20), broken_at=n - 2 - config.RECENT_MAX_BARS)]
    assert level_signals(lvs, n) == {"sr_res_break": 3}


def test_chart_gets_nearest_live_line_and_latest_break_per_side():
    n = 200
    near, far = Level("res", 105, (1, 20)), Level("res", 130, (1, 20))
    old, new = (Level("res", p, (30, 60), broken_at=b) for p, b in ((90, n - 20), (95, n - 5)))
    assert chart_levels([far, near, old, new], n, 100) == [near, new]
    assert chart_levels([near, Level("sup", 60, (1, 20))], n, 100) == [near]   # 40% 아래는 너무 멀다


def test_chart_payload_uses_dates_and_skips_lines_outside_the_window():
    df = frame([100.0] * 40)
    for c in ("rsi", "macd", "macd_signal", "macd_hist", "bb_upper", "bb_mid", "bb_lower"):
        df[c] = 1.0
    lvs = [Level("res", 105.0, (12, 30), near=True), Level("sup", 95.0, (15, 28), broken_at=35),
           Level("sup", 90.0, (2, 28))]
    out = writer.timeframe_payload(df, [], 30, levels=lvs)["levels"]
    d = df["date"]
    assert out == [
        {"side": "res", "price": 105.0, "touches": [d[12], d[30]], "near": True},
        {"side": "sup", "price": 95.0, "touches": [d[15], d[28]], "broken_date": d[35]},
    ]
    json.dumps(out)
    assert "levels" not in writer.timeframe_payload(df, [], 30)
