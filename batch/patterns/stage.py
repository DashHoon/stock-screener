"""종목별 '지금 볼 상승 패턴' 하나 고르기 — 앱 시작 화면(발견)의 원본.

앱은 돌파선까지의 거리로 만드는 중 / 돌파선 근처 / 새로 돌파를 나눈다. 패턴의
돌파 기준 가격은 종목별 차트 파일에만 있어서, 이 값을 latest.json에 싣지 않으면
앱이 2,500개 파일을 다 받아야 한다. 단계의 경계(몇 % 이내)는 앱이 정한다.
"""

# 완성되면 상승으로 보는 종류. 대칭삼각형은 위로 뚫어야 상승이라 완성은 _up만.
UP_DONE = frozenset({
    "pat_double_bottom", "pat_triple_bottom", "pat_hs_inv", "pat_cup_handle",
    "pat_round_bottom", "pat_wedge_fall", "pat_bwedge_fall", "pat_tri_asc",
    "pat_tri_sym_up", "pat_flag_bull",
})
UP_FORMING = (UP_DONE - {"pat_tri_sym_up"}) | {"pat_tri_sym"}


def pick_up_pattern(patterns: list, n_bars: int, close: float):
    """마지막 봉에서 완성된 상승 패턴, 없으면 돌파선이 가장 가까운 형성 중 패턴.

    아래로 먼저 닫힌(이탈 대기) 형성 중 패턴은 뺀다 — 검색 플래그와 같은 규칙이다.
    """
    done = [p for p in patterns if p.kind in UP_DONE and p.completed_at == n_bars - 1]
    if done:
        return max(done, key=lambda p: p.shape)
    forming = [
        p for p in patterns
        if p.forming and p.completed_at is None and p.kind in UP_FORMING
        # 쌍바닥·컵앤핸들은 별도 타입이라 pending 필드가 없다
        and getattr(p, "pending", None) != "down"
        and not getattr(p, "pending_against", False) and p.neckline > 0
    ]
    if not forming or close <= 0:
        return None
    return min(forming, key=lambda p: abs(p.neckline / close - 1))
