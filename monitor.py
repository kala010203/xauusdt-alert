import os
import json
import time
import statistics as st
import urllib.request as u
import urllib.parse as p
from pathlib import Path
from datetime import datetime, timezone, timedelta
import io
import uuid

SYMBOLS = (
    'XAU-USDT-SWAP',
    'BTC-USDT-SWAP',
    'ETH-USDT-SWAP'
)

CAPITAL = 170
LEVERAGE = 10
RISK = 2
FEE = 0.0005

TZ = timezone(timedelta(hours=8))
STATE = Path('.monitor-state/state.json')
TEST = os.getenv(
    'TEST_MODE', 'false'
).lower() == 'true'


def stamp(t):
    return datetime.fromtimestamp(
        t, TZ
    ).strftime('%m/%d %H:%M')


def load():
    if not STATE.exists():
        return {
            'sent': {},
            'paper': {},
            'stats': {
                'win': 0,
                'loss': 0,
                'expired': 0,
                'r': 0
            }
        }
    return json.loads(STATE.read_text())


def save(s):
    STATE.parent.mkdir(exist_ok=True)
    tmp = STATE.with_suffix('.tmp')
    tmp.write_text(json.dumps(s))
    tmp.replace(STATE)


def telegram(text, photo=None):
    token = os.environ['TG_TOKEN']
    chat = os.environ['TG_CHAT_ID']

    method = (
        'sendMessage'
        if photo is None
        else 'sendPhoto'
    )

    fields = {
        'chat_id': chat,
        'text' if photo is None
        else 'caption': text
    }

    if photo is None:
        data = p.urlencode(fields).encode()
        headers = {}

    else:
        boundary = uuid.uuid4().hex
        data = b''

        for k, v in fields.items():
            data += (
                f'--{boundary}\r\n'
                f'Content-Disposition: form-data; '
                f'name="{k}"\r\n\r\n'
                f'{v}\r\n'
            ).encode()

        data += (
            f'--{boundary}\r\n'
            'Content-Disposition: form-data; '
            'name="photo"; filename="chart.png"\r\n'
            'Content-Type: image/png\r\n\r\n'
        ).encode()

        data += photo
        data += f'\r\n--{boundary}--\r\n'.encode()

        headers = {
            'Content-Type':
            f'multipart/form-data; boundary={boundary}'
        }

    try:
        url = (
            f'https://api.telegram.org/'
            f'bot{token}/{method}'
        )

        req = u.Request(
            url,
            data=data,
            headers=headers
        )

        with u.urlopen(req, timeout=20) as r:
            if not json.load(r).get('ok'):
                raise ValueError()

    except Exception:
        raise RuntimeError(
            'Telegram delivery failed'
        ) from None


def candles(symbol, bar):
    interval = {
        '5m': 300,
        '15m': 900,
        '1H': 3600
    }[bar]

    url = (
        'https://www.okx.com/api/v5/market/candles?'
        + p.urlencode({
            'instId': symbol,
            'bar': bar,
            'limit': 200
        })
    )

    for attempt in range(3):
        try:
            req = u.Request(
                url,
                headers={
                    'User-Agent': 'MarketMonitor/2.0'
                }
            )

            with u.urlopen(req, timeout=12) as r:
                j = json.load(r)

            if j.get('code') != '0':
                raise ValueError(
                    'OKX code ' + str(j.get('code'))
                )

            rows = sorted({
                int(x[0]) // 1000: [
                    int(x[0]) // 1000,
                    *map(float, x[1:6])
                ]
                for x in j['data']
                if x[8] == '1'
            }.values())

            if len(rows) < 60:
                raise ValueError('too few candles')

            age = (
                time.time()
                - rows[-1][0]
                - interval
            )

            if not -5 <= age <= interval + 120:
                raise ValueError('stale candles')

            if any(
                b[0] - a[0] != interval
                for a, b in zip(
                    rows[-60:-1],
                    rows[-59:]
                )
            ):
                raise ValueError('candle gaps')

            return rows

        except Exception as e:
            if attempt == 2:
                raise RuntimeError(
                    f'{bar}: '
                    f'{type(e).__name__}: '
                    f'{str(e)[:100]}'
                ) from None

            time.sleep(2 ** attempt)


def ema(v, n):
    out = [v[0]]
    k = 2 / (n + 1)

    for x in v[1:]:
        out.append(
            k * x + (1-k) * out[-1]
        )

    return out


def rsi(v, n):
    d = [
        b-a
        for a, b in zip(v, v[1:])
    ]

    g = [max(x, 0) for x in d]
    l = [max(-x, 0) for x in d]

    a = st.mean(g[:n])
    b = st.mean(l[:n])

    out = [float('nan')] * n

    def val():
        return (
            100 - 100 / (1+a/b)
            if b
            else (100 if a else 50)
        )

    out.append(val())

    for x, y in zip(g[n:], l[n:]):
        a = (a*(n-1)+x)/n
        b = (b*(n-1)+y)/n
        out.append(val())

    return out


def macd(v):
    d = [
        a-b
        for a, b in zip(
            ema(v, 12),
            ema(v, 26)
        )
    ]

    s = ema(d, 9)

    return (
        d,
        s,
        [a-b for a, b in zip(d, s)]
    )


def analyze(rows, mid, high):

    c = [x[4] for x in rows]
    m = [x[4] for x in mid]
    h = [x[4] for x in high]

    e5, e10, e20 = [
        ema(c, n)
        for n in (5, 10, 20)
    ]

    r6, r12, r24 = [
        rsi(c, n)
        for n in (6, 12, 24)
    ]

    d, s, hist = macd(c)

    t, o, hi, lo, price, vol = rows[-1]
    prev = rows[-2]

    atr = st.mean(
        max(
            x[2]-x[3],
            abs(x[2]-y[4]),
            abs(x[3]-y[4])
        )
        for y, x in zip(
            rows[-15:-1],
            rows[-14:]
        )
    )

    if atr <= 0:
        raise ValueError('zero ATR')

    support = min(
        x[3] for x in rows[-21:-1]
    )

    resistance = max(
        x[2] for x in rows[-21:-1]
    )

    bull = (
        m[-1] > ema(m, 20)[-1]
        and h[-1] > ema(h, 20)[-1]
    )

    bear = (
        m[-1] < ema(m, 20)[-1]
        and h[-1] < ema(h, 20)[-1]
    )

    trend = (
        'UP' if bull
        else 'DOWN' if bear
        else 'MIXED'
    )

    vr = vol / max(
        st.mean(
            x[5] for x in rows[-21:-1]
        ),
        1e-12
    )

    improve = hist[-1] > hist[-2]
    weaken = hist[-1] < hist[-2]

    old_hi = max(
        x[2] for x in rows[-14:-2]
    )

    old_lo = min(
        x[3] for x in rows[-14:-2]
    )

    retest_up = (
        prev[4] > old_hi
        and lo <= old_hi + .4*atr
        and price > old_hi
        and price > o
    )

    retest_dn = (
        prev[4] < old_lo
        and hi >= old_lo - .4*atr
        and price < old_lo
        and price < o
    )

    pull_up = (
        lo <= e20[-1] + .4*atr
        and price > e20[-1]
        and price > o
        and price > prev[2]
    )

    pull_dn = (
        hi >= e20[-1] - .4*atr
        and price < e20[-1]
        and price < o
        and price < prev[3]
    )

    break_up = (
        price > resistance
        and price > o
    )

    break_dn = (
        price < support
        and price < o
    )

    near_level = (
        abs(price-e20[-1]) <= atr
        or abs(price-resistance) <= atr
        or abs(price-support) <= atr
    )

    warn_up = (
        bull
        and near_level
        and improve
        and r6[-1] > r6[-2]
    )

    warn_dn = (
        bear
        and near_level
        and weaken
        and r6[-1] < r6[-2]
    )

    side = None
    kind = None

    if (
        bull
        and 45 < r6[-1] < 80
        and improve
        and vr >= 1.1
        and price > e20[-1]
        and (
            retest_up
            or pull_up
            or break_up
        )
    ):
        side = 1
        kind = (
            '突破回踩' if retest_up
            else '支撐回踩' if pull_up
            else '突破'
        )

    if (
        bear
        and 20 < r6[-1] < 55
        and weaken
        and vr >= 1.1
        and price < e20[-1]
        and (
            retest_dn
            or pull_dn
            or break_dn
        )
    ):
        side = -1
        kind = (
            '跌破回測' if retest_dn
            else '壓力回測' if pull_dn
            else '跌破'
        )

    plan = None

    if side:

        if side == 1:
            stop = (
                min(x[3] for x in rows[-5:])
                - .15*atr
            )
        else:
            stop = (
                max(x[2] for x in rows[-5:])
                + .15*atr
            )

        distance = side * (price-stop)

        nr = (
            distance
            + FEE*(price+stop)
        )

        target = (
            price
            + side*2*nr
            + side*FEE*price
        ) / (1-side*FEE)

        level = (
            resistance
            if side == 1
            else support
        )

        obstacle = (
            0 < side*(level-price)
            < side*(target-price)
        )

        qty = (
            min(
                RISK/nr,
                CAPITAL*.35*LEVERAGE/price
            )
            if nr > 0
            else 0
        )

        if (
            distance > 0
            and stop > 0
            and target > 0
            and qty > 0
            and not obstacle
            and distance < price*.05
        ):
            plan = {
                'side': side,
                'kind': kind,
                'entry': price,
                'stop': stop,
                'target': target,
                'qty': qty,
                'risk': qty*nr,
                't': t,
                'nr': nr,
                'margin': qty*price/LEVERAGE
            }

    return dict(
        rows=rows,
        t=t,
        price=price,
        trend=trend,
        support=support,
        resistance=resistance,
        atr=atr,
        vr=vr,
        e5=e5,
        e10=e10,
        e20=e20,
        r6=r6,
        r12=r12,
        r24=r24,
        d=d,
        s=s,
        hist=hist,
        warn=(
            1 if warn_up
            else -1 if warn_dn
            else 0
        ),
        plan=plan
    )


def chart(symbol, a):

    import matplotlib
    matplotlib.use('Agg')

    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    n = 48
    rows = a['rows'][-n:]
    x = list(range(len(rows)))

    fig, axes = plt.subplots(
        4,
        1,
        figsize=(10, 8),
        sharex=True,
        gridspec_kw={
            'height_ratios': [4, 1, 1.4, 1.4]
        }
    )

    ax, vax, maxis, rax = axes

    for i, (_, o, h, l, c, v) in enumerate(rows):

        col = (
            '#15966a'
            if c >= o
            else '#d54b63'
        )

        ax.vlines(i, l, h, color=col)

        ax.add_patch(
            Rectangle(
                (i-.33, min(o, c)),
                .66,
                max(
                    abs(c-o),
                    a['atr']*.015
                ),
                color=col
            )
        )

        vax.bar(i, v, color=col)

    ax.autoscale_view()

    for k, col in [
        ('e5', '#e3a13c'),
        ('e10', '#d9509b'),
        ('e20', '#338fcc')
    ]:
        ax.plot(
            x,
            a[k][-n:],
            label=k.upper(),
            color=col,
            lw=1
        )

    for k, col in [
        ('support', '#15966a'),
        ('resistance', '#d54b63')
    ]:
        ax.axhline(
            a[k],
            ls='--',
            color=col,
            label=k
        )

    if a['plan']:
        for k, col in [
            ('stop', '#d54b63'),
            ('target', '#15966a')
        ]:
            ax.axhline(
                a['plan'][k],
                ls=':',
                color=col,
                label=k
            )

    ax.legend(
        fontsize=7,
        ncol=4
    )

    ax.set_title(
        f'{symbol} | 5m closed candles | '
        f'{stamp(a["t"]+300)} UTC+8'
    )

    maxis.bar(
        x,
        a['hist'][-n:],
        color=[
            '#15966a' if y >= 0
            else '#d54b63'
            for y in a['hist'][-n:]
        ]
    )

    maxis.plot(
        x,
        a['d'][-n:],
        lw=1
    )

    maxis.plot(
        x,
        a['s'][-n:],
        lw=1
    )

    maxis.set_ylabel('MACD')

    for k in ('r6', 'r12', 'r24'):
        rax.plot(
            x,
            a[k][-n:],
            label=k.upper(),
            lw=1
        )

    for y in (30, 50, 70):
        rax.axhline(
            y,
            color='gray',
            ls=':',
            lw=.6
        )

    rax.set_ylim(0, 100)
    rax.legend(fontsize=7, ncol=3)

    vax.set_ylabel('VOL')
    rax.set_ylabel('RSI')

    ticks = list(
        range(0, len(rows), 12)
    )

    rax.set_xticks(
        ticks,
        [stamp(rows[i][0]) for i in ticks],
        fontsize=8
    )

    fig.tight_layout()

    out = io.BytesIO()

    fig.savefig(
        out,
        format='png',
        dpi=125
    )

    plt.close(fig)

    return out.getvalue()


def emit(s, key, text, cooldown=0, photo=None):

    now = time.time()

    if (
        key in s['sent']
        and now-s['sent'][key] < cooldown
    ):
        return False

    telegram(text, photo)

    s['sent'][key] = now

    save(s)

    return True


def asset(symbol):
    code = symbol.split('-')[0]
    return '黃金 XAU' if code == 'XAU' else code


def ticket(symbol, plan):
    return symbol.split('-')[0] + '-' + datetime.fromtimestamp(
        plan['t'] + 300, TZ
    ).strftime('%y%m%d-%H%M')


def direction(side):
    return '多' if side == 1 else '空'


def confirmation(symbol, a):
    plan = a['plan']
    side = direction(plan['side'])
    icon = '🟢' if side == '多' else '🔴'
    return (
        f'{icon} {asset(symbol)}｜模擬做{side}確認｜只用模擬金\n'
        f'#{ticket(symbol, plan)}｜OKX {symbol} 永續\n'
        f'台灣 {stamp(plan["t"]+300)} 5分收盤\n'
        f'模擬進場 {plan["entry"]:.4f} USDT\n'
        f'停損 {plan["stop"]:.4f}｜止盈 {plan["target"]:.4f}\n'
        f'原因：15分與1小時偏{side}，5分{plan["kind"]}，'
        f'成交量為前20根平均的 {a["vr"]:.2f} 倍。\n'
        f'V2 模擬本金 {CAPITAL} U｜{LEVERAGE} 倍估計保證金 {plan["margin"]:.2f} U\n'
        f'按停損價成交估虧 {plan["risk"]:.2f} U，未計滑價及資金費。\n'
        '已按收盤價記錄。錯過價格就跳過，其他平台報價可能不同。'
    )


def paper_update(s, symbol, rows):

    pos = s['paper'].get(symbol)

    if not pos:
        return

    later = [
        x for x in rows
        if x[0] > pos['last']
    ]

    for t, o, h, l, c, v in later:

        if t-pos['last'] != 300:
            s['stats']['expired'] += 1
            del s['paper'][symbol]
            save(s)
            return (
                f'⚠️ {asset(symbol)}｜模擬追蹤中斷，請核對模擬倉\n'
                f'#{ticket(symbol, pos)} 缺少5分K，無法判定出場，未計勝負。'
            )

        side = pos['side']
        stop = pos['stop']
        target = pos['target']

        hit_stop = (
            l <= stop
            if side == 1
            else h >= stop
        )

        hit_target = (
            h >= target
            if side == 1
            else l <= target
        )

        if (
            hit_stop
            or hit_target
            or t-pos['t'] >= 86400
        ):

            if hit_stop:
                exitp = (
                    min(o, stop)
                    if side == 1
                    else max(o, stop)
                )

            elif hit_target:
                exitp = target

            else:
                exitp = c

            rr = (
                side*(exitp-pos['entry'])
                - FEE*(exitp+pos['entry'])
            ) / pos['nr']

            s['stats']['r'] += rr

            result = (
                'win' if rr > 0
                else 'loss'
            )

            s['stats'][result] += 1

            del s['paper'][symbol]

            save(s)
            reason = '停損' if hit_stop else '止盈' if hit_target else '滿24小時'
            if hit_stop and hit_target:
                reason = '同根觸及兩價，模擬按停損計'
            return (
                f'🟠 {asset(symbol)}｜模擬{direction(side)}單出場｜{reason}\n'
                f'#{ticket(symbol, pos)}｜台灣 {stamp(t+300)} 收盤確認\n'
                f'進場 {pos["entry"]:.4f} → 模擬出場 {exitp:.4f}\n'
                f'估計損益 {rr*pos["nr"]*pos.get("qty", pos["risk"]/pos["nr"]):+.2f} U（未計滑價與資金費）\n'
                '本筆模擬已結束，沒有自動操作你的帳戶。'
            )

        pos['last'] = t

    save(s)


def main():

    s = load()
    now = time.time()

    s['sent'] = {
        k: v
        for k, v in s['sent'].items()
        if now-v < 172800
    }

    save(s)

    report = []
    errors = []
    count = 0
    latest = None

    if TEST:
        telegram(
            'V2.0 Telegram 連線測試成功；'
            '接著檢查三種行情。'
        )

    for symbol in SYMBOLS:

        try:

            rows = candles(symbol, '5m')
            mid = candles(symbol, '15m')
            high = candles(symbol, '1H')

            a = analyze(rows, mid, high)
            latest = (symbol, a)

            outbox = s.setdefault('exit_notices', {})
            if not TEST and symbol in outbox:
                emit(s, *outbox[symbol], 172800)
                del outbox[symbol]
                save(s)
            previous = s['paper'].get(symbol)
            closed = paper_update(s, symbol, rows)
            if closed and not TEST:
                outbox[symbol] = [f'{symbol}:close:{ticket(symbol, previous)}', closed]
                save(s)
                emit(s, *outbox[symbol], 172800)
                del outbox[symbol]
                save(s)

            label = {
                'UP': '偏多',
                'DOWN': '偏空',
                'MIXED': '分歧'
            }[a['trend']]

            pos = s['paper'].get(symbol)
            status = '無模擬倉'
            if pos:
                status = f'模擬{direction(pos["side"])}單追蹤中 #{ticket(symbol, pos)}'
            line = (
                f'{asset(symbol)} {a["price"]:.4f}｜{label}｜{status}'
                f'（{stamp(a["t"]+300)}）'
            )
            report.append(line)
            print(line)

            if TEST:
                continue

            if time.time()-(a['t']+300) > 420:
                continue

            plan = a['plan']

            if pos:
                continue

            # Track only warnings actually sent. A warning is never a position.
            pending = s.setdefault('pending', {})
            old = pending.get(symbol)
            current = plan['side'] if plan else a['warn']
            if old and old['side'] != current:
                emit(s, f'{symbol}:cancel:{old["t"]}',
                     f'⚪ {asset(symbol)}｜{direction(old["side"])}方預警取消，先等\n'
                     f'台灣 {stamp(old["t"]+300)} 的條件已消失，未建立這筆模擬單。',
                     172800)
                pending.pop(symbol)
                save(s)

            if plan:

                side = (
                    '多' if plan['side'] == 1
                    else '空'
                )

                key = (
                    f'{symbol}:signal:'
                    f'{side}:{a["t"]}'
                )

                if (
                    key not in s['sent']
                    and symbol not in s['paper']
                ):

                    msg = confirmation(symbol, a)

                    if emit(
                        s,
                        key,
                        msg,
                        172800,
                        chart(symbol, a)
                    ):

                        pending.pop(symbol, None)
                        s['paper'][symbol] = {
                            **plan,
                            'last': plan['t']
                        }

                        save(s)
                        report[-1] = line.replace(
                            '無模擬倉', f'模擬{side}單追蹤中 #{ticket(symbol, plan)}'
                        )
                        count += 1

            elif a['warn']:

                side = (
                    '多' if a['warn'] == 1
                    else '空'
                )

                key = (
                    f'{symbol}:warning:{side}'
                )

                if now-s['sent'].get(key, 0) >= 3600:

                    if emit(
                        s, key,
                        f'🟡 {asset(symbol)}｜{side}方提前預警，先等，不進場\n'
                        f'台灣 {stamp(a["t"]+300)}｜5分收盤 {a["price"]:.4f}\n'
                        f'支撐 {a["support"]:.4f}｜壓力 {a["resistance"]:.4f}\n'
                        f'接近均線或區間邊界。等「模擬做{side}確認」才記單。',
                        3600, chart(symbol, a)
                    ):
                        pending[symbol] = dict(side=a['warn'], t=a['t'])
                        save(s)

        except Exception as e:

            error = (
                f'{symbol}: '
                f'{type(e).__name__}: '
                f'{str(e)[:140]}'
            )

            errors.append(error)
            print(error)

    stats = s['stats']

    n = stats['win'] + stats['loss']

    rate = (
        f'{stats["win"]/n:.1%}'
        if n
        else '尚無結案'
    )

    title = (
        '部分檢查失敗，請核對模擬倉' if errors else
        '手動測試'
        if TEST
        else '狀態回報，無需操作'
    )

    msg = (
        f'📋 4U｜{title}｜台灣 {stamp(now)}\n'
        '偏多偏空只代表方向。只有「模擬做多／做空確認」才是新單。\n'
        + '\n'.join(report+errors)
        + f'\nV2 模擬結案 {n}'
        + f'｜獲利筆數占比 {rate}'
        + f'｜累計 {stats["r"]:.2f} 倍單筆風險'
        + f'｜資料缺失 {stats["expired"]}'
        + f'\n本次新模擬單 {count}；'
        + '未列標的不代表沒有風險。'
    )

    if TEST:

        telegram(
            msg,
            chart(*latest) if latest else None
        )

    else:

        # Append one paper-only summary to the existing hourly notification.
        today = datetime.fromtimestamp(now, TZ)
        daily = today.strftime('v31-%Y%m%d')
        include = False
        if today.hour >= 8 and daily not in s['sent'] and now-s['sent'].get('heartbeat',0)>=3600:
            try:
                import forward31
                if forward31.STATE.exists():
                    snapshot = json.loads(forward31.STATE.read_text())
                    if 0 <= now-snapshot['end'] <= 7200:
                        msg += '\n\n以下是獨立測試成績，無需跟單。\n'+forward31.digest(snapshot)
                        include = True
                    else:
                        msg += '\nV3.1 行情待補，暫停報表'
            except Exception as exc:
                print('V3.1 report unavailable',type(exc).__name__)

        if emit(s,'heartbeat',msg,3600) and include:
            s['sent'][daily] = now
            save(s)

        if errors:
            emit(
                s,
                'errors',
                '⚠️ 行情/程式異常\n'
                + '\n'.join(errors),
                1800
            )

    if errors:
        raise RuntimeError(
            'One or more market checks failed'
        )


if __name__ == '__main__':
    main()