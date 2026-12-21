"""AhnLab 053800: published daily OHLCV through 2026-12-16 (public-API prices).

Two patterns a reader saw on the chart and the screener missed:

- Double bottom 06-26 (51,000) / 07-29 (50,800), neckline 56,600 (the 07-13
  high), breakout close 08-06. It was detected but fell under the shape cut:
  the swing polyline runs through intraday lows/highs while the old fit compared
  it with closes, so the long-wick vertices and the one-wick neckline sank it.
- Ascending triangle 10-23 -> 11-20 under a ~119.6k ceiling (10-28, 11-18,
  11-20) with rising lows 78.2k / 89.1k / 98.2k, breakout close 11-25. Two
  rejected breakout wicks (11-03 to 137.3k, 11-11 to 128.9k, both bodies under
  the ceiling) made the highest swing the ceiling, with a single contact.
"""
from pathlib import Path

import pandas as pd

from batch.patterns import detect_all_patterns
from batch.patterns.shape import SHAPE_CUTS, score_shape
from batch.patterns.swing import build_ctx


def candles(until=None):
    df = pd.read_csv(Path(__file__).parent / 'fixtures/053800_patterns.csv')
    return df if until is None else df[df.date <= until].reset_index(drop=True)


def hits(df, kind, since):
    return [p for p in detect_all_patterns(df)
            if p.kind == kind and df.date.iloc[p.points[0][0]] >= since]


def test_double_bottom_with_wick_vertices_passes_the_shape_cut():
    df = candles()
    hit, = hits(df, 'pat_double_bottom', '2026-06-01')
    assert [df.date.iloc[i] for i, _ in hit.points] == ['2026-06-26', '2026-07-13', '2026-07-29']
    assert hit.neckline == 56600
    assert df.date.iloc[hit.completed_at] == '2026-08-06'
    # Causal: forming the day before, completed on the breakout day itself.
    waiting, = hits(candles('2026-08-05'), 'pat_double_bottom', '2026-06-01')
    assert waiting.forming and waiting.completed_at is None
    done, = hits(candles('2026-08-06'), 'pat_double_bottom', '2026-06-01')
    assert done.completed_at == hit.completed_at


def test_swing_polyline_fit_is_measured_against_the_bar_range():
    df = candles()
    ctx = build_ctx(df)
    points = [(274, 51000.0), (285, 56600.0), (296, 50800.0)]
    by_close = score_shape(ctx.closes, points, 56600, None, 'pat_double_bottom')
    by_range = score_shape(ctx.closes, points, 56600, None, 'pat_double_bottom',
                           bars=(ctx.highs, ctx.lows))
    assert by_close < 67 and by_range >= SHAPE_CUTS['pat_double_bottom']


def test_ascending_triangle_ceiling_ignores_rejected_wicks():
    df = candles()
    hit, = hits(df, 'pat_tri_asc', '2026-10-01')
    s, e = hit.structure_span
    assert (df.date.iloc[s], df.date.iloc[e]) == ('2026-10-23', '2026-11-20')
    assert hit.neckline == 119600
    assert df.date.iloc[hit.completed_at] == '2026-11-25'
    lows = sorted(p for i, p in hit.touch_points if p < hit.neckline)
    assert len(lows) >= 3
    # Recognized when the 11-20 high is confirmed (11-23), completed on 11-25.
    assert not hits(candles('2026-11-20'), 'pat_tri_asc', '2026-10-01')
    forming, = hits(candles('2026-11-24'), 'pat_tri_asc', '2026-10-01')
    assert forming.forming and forming.neckline == hit.neckline
    done, = hits(candles('2026-11-25'), 'pat_tri_asc', '2026-10-01')
    assert done.completed_at == hit.completed_at


def test_probe_whose_body_stood_above_the_ceiling_is_not_a_wick():
    df = candles()
    i = int(df.index[df.date == '2026-11-03'][0])
    # Same high and close, but the candle opened at 135k: the body itself traded
    # above the ceiling, so this is a failed breakout day, not a rejected wick.
    df.loc[i, 'open'] = 135000
    assert not hits(df, 'pat_tri_asc', '2026-10-01')
