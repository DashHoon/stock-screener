"""Fixed, causally registered swing boundaries for triangles and wedges.

Candidates use 20–200 inclusive daily bars. Once recognized, a boundary is
never refitted to rescue a broken structure. Replay keeps terminated candidates
internally so later overlapping windows cannot resurrect them.
"""

import numpy as np
import pandas as pd

from batch import config
from batch.patterns.shape import SHAPE_CUTS, SHAPE_MIN, score_shape
from batch.patterns.swing import Swing, SwingCtx, build_ctx, fit_swing_trendline, zigzag
from batch.patterns.util import Line, PatternHit, slope_pct

FLAT_EPS = 0.10
TREND_EPS = 0.12
RISE_EPS = 0.08
CONVERGE_RATIO = 0.75
CONVERGE_RATIO_LOOSE = 0.85
DIVERGE_RATIO = 1.35
BWEDGE_DIVERGE_RATIO = 1.50
BWEDGE_SLOPE_K = 0.60
BWEDGE_TRAVEL_MAX_PCT = 35.0
BWEDGE_WIDTH_MAX_PCT = 35.0
BREAK_WINDOW = 25
BREAK_WINDOW_LOOSE = 40
BWEDGES = ("pat_bwedge_rise", "pat_bwedge_fall")
FAVORED = ("pat_tri_asc", "pat_tri_sym")
WINDOW_SIZES = (4, 5, 6, 7, 8, 9, 10, 12)
SPAN_LIMITS = {"minor": (20, 200), "major": (20, 200)}  # inclusive bar counts
CHAIN_OVERLAP = 0.50
# Before both boundaries have a contact, one of them is only an extension.
# A textbook four-contact triangle opens with one of three legs (1/3); beyond
# this the line reaches back over a leg it never touched, e.g. a crash peak
# joined to a later rebound.
HEAD_MAX_FRAC = 0.40
# Converging boundaries must end well before they meet; near the apex the lines
# are within noise of each other and no longer describe a structure.
APEX_MAX_FRAC = 0.80
ORDER_AGAINST_MAX = 0.50
FIRST_LEG_MAX = 2.0
# An ascending-triangle ceiling may be pierced by rejected breakout wicks: a
# swing high above the ceiling whose candle body stayed under it (only the upper
# shadow pierced). A human draws the ceiling through the repeated highs and reads
# the spike as a failed breakout (053800 2026-11: three highs at ~119.6k, upper
# shadows to 137.3k and 128.9k with bodies below).
# The wick may reach this many ATR, and there must be fewer probes than contacts.
PROBE_MAX_ATR = 2.0


def _tolerance(ctx: SwingCtx) -> np.ndarray:
    # Yesterday's volatility: today's spike cannot enlarge its own tolerance.
    return ctx.line_atr


def _body_top(ctx: SwingCtx, i: int) -> float:
    close = float(ctx.closes[i])
    return close if ctx.opens is None else max(close, float(ctx.opens[i]))


def _ascending_ceiling(hs: list[Swing], ctx: SwingCtx, atr: np.ndarray, ref: float,
                       x_first: int, x_last: int) -> tuple[float, list[Swing]] | None:
    """Highest flat ceiling with enough spread contacts: (level, probes above it).

    Levels are tried from the highest swing high down, so a ceiling at the
    maximum (no probes) always wins when it qualifies. A lower level is used
    only when every swing high above it is a rejected wick (see PROBE_MAX_ATR).
    """
    span_w = x_last - x_first
    band = min(0.03 * ref, 0.75 * float(np.median(atr[x_first:x_last + 1])))
    min_spread = max(config.PATTERN_TOUCH_GAP, span_w * 0.5)
    for level in sorted({s.price for s in hs}, reverse=True):
        above = [s for s in hs if s.price > level]
        contacts = [s for s in hs if s.price <= level
                    and level - s.price <= min(band, config.SWING_TOUCH_ATR * atr[s.idx])]
        if len(contacts) < 2 or contacts[-1].idx - contacts[0].idx < min_spread:
            continue
        if len(above) < len(contacts) and all(s.price <= level + PROBE_MAX_ATR * atr[s.idx]
               and _body_top(ctx, s.idx) <= level + config.PATTERN_CLOSE_TOL_ATR * atr[s.idx]
               for s in above):
            return level, above
    return None


def _touches(line: Line, swings: list[Swing], atr: np.ndarray) -> list[int]:
    result = []
    for s in swings:
        if abs(s.price - line.at(s.idx)) <= config.SWING_TOUCH_ATR * atr[s.idx]:
            if not result or s.idx - result[-1] >= config.PATTERN_TOUCH_GAP:
                result.append(s.idx)
    return result


def _scan_structure(ctx, upper, lower, start, end, recognized, break_up, wait, *, allow_internal_swings=False):
    """Replay fixed lines, retaining termination even when no hit is published."""
    n = len(ctx.closes)
    atr = _tolerance(ctx)
    deadline = min(recognized + wait, start + config.PATTERN_MAX_BARS - 1)
    if recognized > deadline:
        return "expired", deadline, None, "max_age"
    run_up = run_down = 0
    pending = False
    # New confirmed swings must keep supporting these same boundaries.
    confirmations = {}
    for swing in ctx.minor:
        if swing.idx > end and swing.confirmed_at is not None:
            confirmations.setdefault(swing.confirmed_at, []).append(swing)
    misses = {True: 0, False: 0}
    for j in range(end + 1, min(deadline, n - 1) + 1):
        u, l, a = upper.at(j), lower.at(j), atr[j]
        if u - l < config.PATTERN_BREAK_ATR * a:
            return "expired", j, None, "apex_cross"
        up_wick = ctx.highs[j] > u + config.PATTERN_WICK_VIOL_ATR * a
        dn_wick = ctx.lows[j] < l - config.PATTERN_WICK_VIOL_ATR * a
        if up_wick and dn_wick:
            return "invalidated", j, None, "both_boundaries"
        du, dd = (ctx.closes[j] - u) / a, (l - ctx.closes[j]) / a
        run_up = run_up + 1 if du > config.PATTERN_BREAK_ATR else 0
        run_down = run_down + 1 if dd > config.PATTERN_BREAK_ATR else 0
        direction = (True if du > config.PATTERN_STRONG_BREAK_ATR or run_up >= 2
                     else False if dd > config.PATTERN_STRONG_BREAK_ATR or run_down >= 2
                     else None)
        if direction is not None:
            if j < recognized:
                return "invalidated", j, None, "break_before_recognition"
            if break_up is None or direction == break_up:
                return "completed", j, direction, None
            return "invalidated", j, None, "opposite_break"
        pending = run_up > 0 or run_down > 0
        # A moderate first close outside is pending; a large rejected wick is damage.
        # In the expected break direction a long wick with a close beyond the
        # line is a breakout attempt, not damage (a strong breakout bar often
        # closes well below its high).
        up_try = break_up is not False and ctx.closes[j] > u
        dn_try = break_up is not True and ctx.closes[j] < l
        if (up_wick and not run_up and not up_try) or (dn_wick and not run_down and not dn_try):
            return "invalidated", j, None, "extreme_violation"
        for swing in confirmations.get(j, []):
            line = upper if swing.is_high else lower
            touches = abs(swing.price - line.at(swing.idx)) <= config.SWING_TOUCH_ATR * atr[swing.idx]
            misses[swing.is_high] = 0 if touches else misses[swing.is_high] + 1
            if not allow_internal_swings and misses[swing.is_high] >= 2:
                return "invalidated", j, None, "lost_support"
    if n - 1 > deadline:
        return "expired", deadline + 1, None, "max_age"
    return ("pending" if pending else "forming"), n - 1, None, None


def _eval_window(win: list[Swing], ctx: SwingCtx, n: int,
                 span_lim: tuple[int, int], *, ascending_only: bool = False) -> dict | None:
    # The initial ZigZag seed has no preceding reversal; it is not a proven touch.
    if win[0].idx == 0 or any(s.confirmed_at is None for s in win):
        return None
    hs = [s for s in win if s.is_high]
    ls = [s for s in win if not s.is_high]
    if len(hs) < 2 or len(ls) < 2:
        return None
    # The opening leg may be the move INTO the structure (a crash or a rally
    # that ends at the first contact), not a swing inside it. If it dwarfs the
    # swings that follow, the structure starts after it, not at its extreme.
    legs = np.abs(np.diff([s.price for s in win]))
    if len(legs) >= 3 and legs[0] > FIRST_LEG_MAX * float(np.median(legs[1:])):
        return None
    # Keep every anchor inside the declared structure; never hide early violations
    # by trimming while continuing to count the discarded points as support.
    x_first, x_last = win[0].idx, win[-1].idx
    span_w = x_last - x_first
    if not config.PATTERN_MIN_BARS <= span_w + 1 <= config.PATTERN_MAX_BARS:
        return None
    recognized = max(int(s.confirmed_at) for s in win)
    if recognized >= n or recognized - x_first + 1 > config.PATTERN_MAX_BARS:
        return None
    atr = _tolerance(ctx)
    closes = ctx.closes
    ref = float(closes[x_last])
    if not np.isfinite(ref) or ref <= 0:
        return None
    probes: list[Swing] = []
    if ascending_only:
        # Test the observed resistance band, not a two-point slope extrapolated
        # back to the first low. Interior highs need not reach the ceiling.
        # Reject absent bands BEFORE fitting every possible pair of boundaries.
        found = _ascending_ceiling(hs, ctx, atr, ref, x_first, x_last)
        if found is None:
            return None
        ceiling, probes = found
    up_fit = fit_swing_trendline([s.idx for s in hs], [s.price for s in hs], atr, True)
    lo_fit = fit_swing_trendline([s.idx for s in ls], [s.price for s in ls], atr, False)
    # A flat ceiling replaces the fitted upper line, so its fit is not required.
    if (up_fit is None and not ascending_only) or lo_fit is None:
        return None
    upper = up_fit[0] if up_fit is not None else Line(0.0, ceiling, 0.0)
    lower = lo_fit[0]
    su, sl = slope_pct(upper, ref), slope_pct(lower, ref)
    # A nearly flat daily slope must also be flat across the complete structure.
    flat_limit = min(0.02 * ref, 1.5 * float(np.median(atr[x_first:x_last + 1])))
    if abs(su) <= FLAT_EPS and abs(upper.slope * span_w) <= flat_limit:
        upper = Line(0.0, max(s.price for s in hs), upper.r2)
    if abs(sl) <= FLAT_EPS and abs(lower.slope * span_w) <= flat_limit:
        lower = Line(0.0, min(s.price for s in ls), lower.r2)
    if ascending_only:
        upper = Line(0.0, ceiling, upper.r2)
    su, sl = slope_pct(upper, ref), slope_pct(lower, ref)
    w_start = upper.at(x_first) - lower.at(x_first)
    w_end = upper.at(x_last) - lower.at(x_last)
    if w_start <= 0 or w_end <= 0:
        return None
    converging = w_end <= w_start * CONVERGE_RATIO
    converging_loose = w_end <= w_start * CONVERGE_RATIO_LOOSE
    diverging = w_end >= w_start * DIVERGE_RATIO
    bw_diverging = w_end >= w_start * BWEDGE_DIVERGE_RATIO
    bw_angled = min(abs(su), abs(sl)) <= max(abs(su), abs(sl)) * BWEDGE_SLOPE_K
    kind = None
    break_up: bool | None = None  # True=위 돌파가 완성, False=아래 이탈, None=양방향(수렴)
    # Measure meaningful support rise over the structure, not per-day speed.
    # Compare it with the structure's own daily range: ATR still carries the
    # volatility of the move that preceded a calm consolidation.
    support_rise = lower.slope * span_w
    move_min = max(0.01 * ref, float(np.median(ctx.true_range[x_first + 1:x_last + 1])))
    asc_rising = lower.slope > 0 and support_rise >= move_min
    desc_falling = upper.slope < 0 and -upper.slope * span_w >= move_min
    if upper.slope == 0 and asc_rising and converging_loose:
        kind, break_up = "pat_tri_asc", True
    elif lower.slope == 0 and desc_falling and converging_loose:
        kind, break_up = "pat_tri_desc", False
    elif desc_falling and asc_rising and converging_loose:
        kind, break_up = "pat_tri_sym", None
    elif su >= TREND_EPS and sl >= TREND_EPS and converging and sl > su:
        kind, break_up = "pat_wedge_rise", False
    elif su <= -TREND_EPS and sl <= -TREND_EPS and converging and su < sl:
        kind, break_up = "pat_wedge_fall", True
    elif (su >= TREND_EPS and sl >= TREND_EPS and bw_diverging
          and su > sl and bw_angled):
        # 상승 확대 쐐기: 둘 다 상승, 위가 더 가파름 → 하단(상승 지지선) 이탈
        kind, break_up = "pat_bwedge_rise", False
    elif (su <= -TREND_EPS and sl <= -TREND_EPS and bw_diverging
          and su > sl and bw_angled):
        # 하락 확대 쐐기: 둘 다 하락, 아래가 더 가파름 → 상단(하락 저항선) 돌파
        kind, break_up = "pat_bwedge_fall", True
    elif su >= TREND_EPS and sl <= -TREND_EPS and diverging:
        kind, break_up = "pat_broadening", False
    if kind is None:
        return None
    if ascending_only and kind != "pat_tri_asc":
        return None

    # Swings on a sloped boundary must mostly step the same way as the line;
    # a falling wedge cannot be built from a run of rising lows.
    move_floor = float(np.median(atr[x_first:x_last + 1]))
    for side, line in ((hs, upper), (ls, lower)):
        if abs(line.slope * span_w) <= move_floor:
            continue
        sign = 1 if line.slope > 0 else -1
        against = sum((b.price - a.price) * sign < -config.SWING_TOUCH_ATR * atr[b.idx]
                      for a, b in zip(side, side[1:]))
        if against > (len(side) - 1) * ORDER_AGAINST_MAX:
            return None

    is_bwedge = kind in BWEDGES
    is_triangle = kind in ("pat_tri_asc", "pat_tri_desc", "pat_tri_sym")
    if len(win) == 4 and not is_triangle:
        return None
    if not (is_bwedge or is_triangle) and not span_lim[0] <= span_w + 1 <= span_lim[1]:
        return None

    # 추세 잠식 게이트 (모듈 상수 BWEDGE_TRAVEL_MAX_PCT 주석 참고)
    if kind in ("pat_bwedge_rise", "pat_bwedge_fall"):
        mid_travel = abs(
            (upper.at(x_last) + lower.at(x_last))
            - (upper.at(x_first) + lower.at(x_first))
        ) / 2
        if mid_travel / ref * 100 > BWEDGE_TRAVEL_MAX_PCT:
            return None
        if w_end / ref * 100 > BWEDGE_WIDTH_MAX_PCT:
            return None

    # Revalidate final horizontal/diagonal lines, not the discarded original fit.
    touch_u, touch_l = _touches(upper, hs, atr), _touches(lower, ls, atr)
    if min(len(touch_u), len(touch_l)) < 2 or len(touch_u) + len(touch_l) < (4 if is_triangle else 5):
        return None
    # Each boundary starts at its side's first swing; an earlier swing far
    # inside the line means the line was extended back over a different move.
    if touch_u[0] != hs[0].idx or touch_l[0] != ls[0].idx:
        return None
    if max(touch_u[0], touch_l[0]) - x_first > HEAD_MAX_FRAC * span_w:
        return None
    if upper.slope < lower.slope:
        apex = x_first + w_start / (lower.slope - upper.slope)
        if span_w > APEX_MAX_FRAC * (apex - x_first):
            return None
    # Independent contacts establish the lines; their spread ranks quality.
    # Internal swings are valid and need not touch the envelope every time.
    coverage = min((touch_u[-1] - touch_u[0]), (touch_l[-1] - touch_l[0])) / span_w
    grid = np.arange(x_first, x_last + 1)
    hi_line, lo_line = upper.slope * grid + upper.intercept, lower.slope * grid + lower.intercept
    a = atr[grid]
    seg = closes[grid]
    if not np.isfinite(ctx.highs[grid]).all() or not np.isfinite(ctx.lows[grid]).all() or not np.isfinite(seg).all():
        return None
    up_wick = np.full(len(grid), config.PATTERN_WICK_VIOL_ATR)
    if probes:
        # The rejected breakout wicks the ceiling admitted (see _ascending_ceiling).
        body = seg if ctx.opens is None else np.maximum(seg, ctx.opens[grid])
        up_wick[body <= hi_line + config.PATTERN_CLOSE_TOL_ATR * a] = PROBE_MAX_ATR
    if ((hi_line <= lo_line) | (ctx.highs[grid] > hi_line + up_wick * a)
            | (ctx.lows[grid] < lo_line - config.PATTERN_WICK_VIOL_ATR * a)).any():
        return None
    inside = ((seg >= lo_line - config.PATTERN_CLOSE_TOL_ATR * a)
              & (seg <= hi_line + config.PATTERN_CLOSE_TOL_ATR * a)).mean()
    if inside < config.PATTERN_CONTAIN_MIN:
        return None
    for outside in (seg > hi_line + config.PATTERN_BREAK_ATR * a,
                    seg < lo_line - config.PATTERN_BREAK_ATR * a):
        if (outside[:-1] & outside[1:]).any():
            return None
    # Admission is based only on evidence known at recognition, never eventual success.
    points = [(x_first, upper.at(x_first)), (x_last, upper.at(x_last))]
    points2 = [(x_first, lower.at(x_first)), (x_last, lower.at(x_last))]
    neckline = upper.at(x_last) if break_up in (True, None) else lower.at(x_last)
    shape = score_shape(closes, points, neckline, points2, kind, (x_first, x_last))
    if shape < SHAPE_CUTS.get(kind, SHAPE_MIN):
        return None
    residual = float(np.mean([abs(s.price - (upper if s.is_high else lower).at(s.idx)) / atr[s.idx] for s in win]))
    quality = len(touch_u) + len(touch_l) + inside - residual
    quality += coverage
    status, terminal, direction, reason = _scan_structure(
        ctx, upper, lower, x_first, x_last, recognized, break_up,
        BREAK_WINDOW_LOOSE if kind in FAVORED else BREAK_WINDOW, allow_internal_swings=True)
    if terminal < recognized:
        return None  # Never admitted: cannot act as a tombstone for a valid structure.
    # A first close outside a boundary is unconfirmed either way: the structure
    # stays on the chart, marked with the side it is testing. The screener only
    # advertises the expected direction (see batch.run).
    pending = None
    if status == "pending":
        pending = "up" if closes[terminal] > upper.at(terminal) else "down"
        status = "forming"
    completed = terminal if status == "completed" else None
    out_kind = kind + ("_up" if direction else "_down") if kind == "pat_tri_sym" and completed is not None else kind
    return dict(kind=kind, out_kind=out_kind, completed_at=completed,
                forming=status == "forming", pending=pending, against=pending is not None and (
                    break_up is not None and (pending == "up") != break_up),
                status=status, terminal=terminal, reason=reason,
                neckline=float((upper if direction is True or (direction is None and break_up in (True, None)) else lower).at(terminal)),
                points=[(x_first, float(upper.at(x_first))), (terminal, float(upper.at(terminal)))],
                points2=[(x_first, float(lower.at(x_first))), (terminal, float(lower.at(terminal)))],
                confirmed_at=recognized, touches=len(touch_u) + len(touch_l),
                span=(x_first, x_last), anchors=frozenset(s.idx for s in win),
                boundary_touches=(tuple(touch_u), tuple(touch_l)),
                touch_points=[(i, float(upper.at(i))) for i in touch_u] + [(i, float(lower.at(i))) for i in touch_l],
                quality=quality, shape=shape)


def _register_candidates(cands: list[dict]) -> list[dict]:
    """Deterministic causal admission, including tombstones for broken structures."""
    order = sorted(cands, key=lambda c: (c["confirmed_at"], -c["quality"], c["span"], c["kind"]))
    registered = []
    for c in order:
        s1, e1 = c["span"]
        duplicate = False
        for previous in reversed(registered):
            if previous["kind"] != c["kind"]:
                continue
            # Distinct broadening hypotheses may coexist; never move an old boundary.
            if c["kind"] in BWEDGES and c["anchors"] != previous["anchors"]:
                continue
            if (c["kind"] == "pat_tri_asc"
                    and previous["status"] in ("invalidated", "expired")
                    and c["confirmed_at"] > previous["terminal"]):
                # A failed early, steep triangle must not suppress a newly
                # established one forever. Require a NEW confirmed contact on
                # BOTH boundaries at/after that failure; old anchors alone may
                # never rescue a broken line. This does not rewrite the old hit.
                sides = c.get("boundary_touches", ())
                if len(sides) == 2 and all(any(
                        i >= previous["terminal"] and i not in previous["anchors"]
                        for i in side) for side in sides):
                    continue
            s2, structure_end = previous["span"]
            # Existing fixed boundaries remain active beyond their last anchor.
            # Only their life up to this admission date may influence selection.
            e2 = max(structure_end, min(previous["terminal"], c["confirmed_at"]))
            if e2 < s1:
                continue
            overlap = min(e1, e2) - max(s1, s2) + 1
            shared = len(c["anchors"] & previous["anchors"])
            if (shared >= 2 and overlap / min(e1 - s1 + 1, e2 - s2 + 1) >= CHAIN_OVERLAP):
                duplicate = True
                break
        if not duplicate:
            registered.append(c)
    return registered


def detect_trendline_patterns(ind: pd.DataFrame, ctx: SwingCtx | None = None) -> list[PatternHit]:
    if ctx is None:
        ctx = build_ctx(ind)
    cands = []
    for scale, span_lim in SPAN_LIMITS.items():
        swings = ctx.swings(scale)
        for e, swing in enumerate(swings):
            if swing.confirmed_at is None:
                continue
            for m in WINDOW_SIZES:
                if e + 1 < m:
                    continue
                candidate = _eval_window(swings[e - m + 1:e + 1], ctx, len(ind), span_lim)
                if candidate is not None:
                    cands.append(candidate)
    # Tight late-stage triangles can reverse by only one ATR. Keep this extra
    # causal scale local to ascending triangles; other pattern families retain
    # their existing pivots and admission rules.
    fine = zigzag(ctx.highs, ctx.lows, ctx.closes, ctx.atr, 1.0, 3.0)
    for swings in (ctx.minor, fine):
        for e, swing in enumerate(swings):
            if swing.confirmed_at is None:
                continue
            for m in WINDOW_SIZES:
                if e + 1 < m:
                    continue
                candidate = _eval_window(swings[e - m + 1:e + 1], ctx, len(ind),
                                         (20, 200), ascending_only=True)
                if candidate is not None:
                    cands.append(candidate)
    return [PatternHit(
        kind=c["out_kind"], completed_at=c["completed_at"], forming=c["forming"],
        neckline=c["neckline"], points=c["points"], points2=c["points2"],
        confirmed_at=c["confirmed_at"], score_span=c["span"], structure_span=c["span"],
        touch_points=c["touch_points"], quality=c["quality"], shape=c["shape"], shape_locked=True,
        pending=c["pending"], pending_against=c["against"],
    ) for c in _register_candidates(cands) if c["status"] in ("forming", "completed")]
