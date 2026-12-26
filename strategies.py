"""4U Quant 3.1: fixed hypotheses using only completed 5m, 15m and 1h bars."""
from statistics import fmean

NAMES = ('趨勢突破', '趨勢回踩', '超跌反彈', '假突破反轉', '成交量異常')
PAIRS = ('BTC', 'ETH', 'XAU')
EXIT_ONLY = ('RIVER',)


def replay_pairs(accounts):
    """Keep quotes for retired markets only until their last paper exit."""
    held = {a['position']['pair'] for a in accounts.values() if a['position']}
    return PAIRS + tuple(k for k in EXIT_ONLY if k in held)

WARM = 600
FEE = .0005


def ema(values, n=20):
    m = values[0]
    for v in values[1:]:
        m += 2 * (v - m) / (n + 1)
    return m


def signals(rows, i):
    # i is the next execution bar. Never read its OHLC for signal generation.
    if i < WARM:
        return {}
    t, o, h, l, c, vol = rows[i-1]
    if o == c:
        return {}
    recent = rows[i-61:i]
    closes = [r[4] for r in recent]
    prev = recent[-2]
    high = max(x[2] for x in recent[-21:-1])
    low = min(x[3] for x in recent[-21:-1])
    atr = fmean(max(x[2], y[4])-min(x[3], y[4])
                for y,x in zip(recent[-15:-1], recent[-14:]))
    if atr <= 0 or c <= 0 or atr/c > .025:
        return {}
    avg = fmean(r[5] for r in recent[-21:-1])
    if avg <= 0:
        return {}
    vr = vol/avg
    trends = []
    for n in (3, 12):
        end = i - ((t//300+1) % n)
        series = [rows[j][4] for j in range(end-49*n-1, end, n)]
        trends.append(series[-1]-ema(series))
    d = 1 if c > o else -1
    trend = all(d*x > 0 for x in trends)
    ma = ema(closes)
    changes = [b-a for a,b in zip(closes[-16:-2], closes[-15:-1])]
    total = sum(map(abs,changes))
    rsi = 100*sum(max(x,0) for x in changes)/total if total else 50
    breakout = c > high if d==1 else c < low
    pull = l <= ma < c and c > prev[2] if d==1 else h >= ma > c and c < prev[3]
    failed = l < low < c if d==1 else h > high > c
    tests = (trend and breakout and vr >= 1.2,
             trend and pull and vr >= 1,
             d==1 and rsi < 30 and c > prev[2],
             failed and vr >= 1.2,
             vr >= 3 and abs(c-o) >= atr and d*(c-prev[4]) > 0)
    return {name: (d, atr) for name, ok in zip(NAMES,tests) if ok}
