"""4U 500U forward experiment v1. No credentials, messaging or order routing.

P0: A 15m/1h trend + volume breakout, B volume breakout without trend,
C Wesley prior UTC day breakout + strong body, volume and continuation.
P0: paired isolated stress scenarios. P1: monthly/yearly levels, charts
and matched history after longer data is available. Never pool balances.
"""
from copy import deepcopy
from statistics import fmean

from engine31 import account, local, step
from strategies import PAIRS, NAMES, WARM, FEE, signals

MODELS = ('A 紀律', 'B 積極', 'C Wesley')
LEV = (3, 5, 10, 20, 50, 100)
SLIP = .0002
MAINT = .005  # stress assumption only, not an exchange liquidation formula


def fresh(t):
    accounts = {}
    for name in MODELS:
        a = account()
        a.update(cash=500., equity=500., peak=500., stress={
            str(x): dict(cash=500., peak=500., dd=0., forced=0, trades=0, pos=None)
            for x in LEV})
        accounts[name] = a
    return dict(version=1, origin=t, end=t, accounts=accounts, trades=[])


def candidates(rows, i):
    # Orders execute at i's open. Last known candle is i-1.
    found = {}
    base = signals(rows, i)
    if NAMES[0] in base:
        found[MODELS[0]] = base[NAMES[0]]
    t,o,h,l,c,v = rows[i-1]
    atr = fmean(max(b[2],a[4])-min(b[3],a[4])
                for a,b in zip(rows[i-15:i-1],rows[i-14:i]))
    if not 0 < atr <= .025*c:
        return found
    prior = rows[i-21:i-1]
    avg = fmean(x[5] for x in prior)
    d = 1 if c > o else -1
    if (o != c and avg > 0 and v >= 1.2*avg and
            (c > max(x[2] for x in prior) if d==1 else c < min(x[3] for x in prior))):
        found[MODELS[1]] = (d,atr)

    pt,po,ph,pl,pc,pv = rows[i-2]
    avg = fmean(x[5] for x in rows[i-22:i-2])
    if (avg > 0 and pv >= 1.2*avg and ph > pl and
            d*(pc-po) >= .65*(ph-pl) and d*(c-pc) > 0 and c != o):
        end = i-2-(pt//300 % 288)
        day = rows[end-288:end]
        if len(day) == 288:
            level = max(x[2] for x in day) if d==1 else min(x[3] for x in day)
            if d*(po-level) <= 0 < d*(pc-level):
                found[MODELS[2]] = (d,atr)
    return found


def stress(a, entry, bars, trade):
    # Same trade dates as control. Each virtual account allocates 5% cash
    # per entry. Stops closer than the stress boundary execute first unless
    # the open gaps through it. No funding, tier schedule or mark-price feed.
    for key, b in a['stress'].items():
        leverage = int(key)
        if entry and b['cash'] > 0:
            margin = .05*b['cash']
            b['pos'] = dict(margin=margin, qty=margin*leverage/entry['entry'],
                            pair=entry['pair'], side=entry['side'], price=entry['entry'])
        p = b['pos']
        if not p:
            continue
        d, price, q = p['side'], p['price'], p['qty']
        _,o,h,l,c,_ = bars[p['pair']]
        boundary = price*(1-d*(1/leverage-MAINT-FEE))
        adverse = l if d==1 else h
        forced = d*(adverse-boundary) <= 0
        if trade and trade[10]=='停損' and d*(trade[6]-boundary)>0:
            forced = False
        exitp = trade[6] if trade else c*(1-d*SLIP)
        pnl = q*(d*(exitp-price)-FEE*(exitp+price))
        equity = b['cash'] + (-p['margin'] if forced else max(-p['margin'],pnl))
        if forced or trade:
            b.update(cash=equity, pos=None, forced=b['forced']+int(forced),
                     trades=b['trades']+1)
        b['equity'] = equity
        b['peak'] = max(b['peak'],equity)
        b['dd'] = max(b['dd'],1-equity/b['peak'])


def advance(previous, data, start, end):
    if previous is None:
        return fresh(end)  # never count pre-deployment history as forward trades
    if (previous['version'] != 1 or previous['end'] != start or
            set(previous['accounts']) != set(MODELS)):
        raise ValueError('500U snapshot mismatch')
    state = deepcopy(previous)
    for i,t in enumerate(range(start,end,300),WARM):
        bars = {k:data[k][i] for k in PAIRS}
        if any(x[0]!=t for x in bars.values()):
            raise ValueError('500U timestamp mismatch')
        choices = {k:candidates(data[k],i) for k in PAIRS}
        for name,a in state['accounts'].items():
            flat = not a['position']
            trade = step(a,name,bars,choices,slip=SLIP)
            entry = a['position'] if flat else None
            if trade:
                state['trades'].append(trade)
                if flat:
                    entry = dict(pair=trade[3],side=trade[4],entry=trade[5])
            stress(a,entry,bars,trade)
    state['end'] = end
    return state


def report(state):
    print('4U-PAPER-500 v1',local(state['origin']),'至',local(state['end']),
          '台灣｜獨立模擬，非交易訊號。含假設費用及滑價，不含資金費。')
    for name,a in state['accounts'].items():
        n = a['count']
        rate = f"{a['wins']/n:.1%}" if n else '—'
        print(name,'結案',n,'勝率',rate,'淨值',round(a['equity'],2),'最大回撤',f"{a['dd']:.2%}")
        print('壓測 各500U 每單5%保證金｜倍數:估算淨值/回撤/模擬強平次數',
              ' '.join(f"{k}x:{b.get('equity',b['cash']):.2f}/{b['dd']:.1%}/{b['forced']}"
                       for k,b in a['stress'].items()))
