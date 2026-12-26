from datetime import datetime, timedelta, timezone
from strategies import NAMES, PAIRS, FEE, WARM, signals, replay_pairs

TZ = timezone(timedelta(hours=8))


def local(t):
    return datetime.fromtimestamp(t,TZ).strftime('%Y-%m-%d %H:%M')


def account():
    return dict(cash=170., equity=170., peak=170., dd=0., day=None,
                count=0, wins=0, position=None, fees=0., blocked=False)


def step(a, name, bars, candidates, slip=.0002, final=False):
    t = bars[PAIRS[0]][0]
    day = (t+28800)//86400
    if day != a['day']:
        a.update(day=day, base=a['equity'], blocked=False)
    if not a['position'] and not a['blocked'] and a['cash'] > 0:
        for key in PAIRS:
            if name not in candidates[key]:
                continue
            d, atr = candidates[key][name]
            entry = bars[key][1]*(1+d*slip)
            stop = entry-d*1.5*atr
            target = entry+d*3*atr
            if min(stop,target)<=0:
                continue
            adverse = stop*(1-d*slip)
            unit = d*(entry-adverse)+FEE*(entry+adverse)
            q = min(a['cash']*.005/unit,a['cash']/entry)
            a['position'] = dict(pair=key, side=d, entry=entry, qty=q,
                                 stop=stop,target=target,opened=t)
            break
    p = a['position']
    log = None
    if p:
        _,o,h,l,c,_ = bars[p['pair']]
        d,s,g = p['side'], p['stop'],p['target']
        reason = None
        price = c
        if (l<=s if d==1 else h>=s):
            price = min(o,s) if d==1 else max(o,s)
            reason = '停損'
        elif (h>=g if d==1 else l<=g):
            price,reason = g,'目標'
        elif t+300-p['opened']>=86400:
            reason = '24h'
        elif final:
            reason = '期末'
        price *= 1-d*slip
        fee = p['qty']*FEE*(p['entry']+price)
        pnl = p['qty']*d*(price-p['entry'])-fee
        a['equity'] = a['cash']+pnl
        if reason:
            a['cash'] = a['equity']
            a['fees'] += fee
            a['count'] += 1
            a['wins'] += int(pnl>0)
            log = [name,local(p['opened']),local(t+300),p['pair'],d,
                   p['entry'],price,p['qty'],fee,pnl,reason,a['cash']]
            a['position'] = None
    a['peak'] = max(a['peak'],a['equity'])
    a['dd'] = max(a['dd'],1-a['equity']/a['peak'])
    a['blocked'] |= a['equity'] <= .98*a['base']
    return log


def replay(data, start, end, accounts, slip=.0002, close=False, log=None):
    if start<WARM or end>min(map(len,data.values())):
        raise ValueError('incorrect replay window')
    pairs = replay_pairs(accounts)
    for i in range(start,end):
        bars = {k:data[k][i] for k in pairs}
        if len({b[0] for b in bars.values()})!=1:
            raise ValueError('timestamp mismatch')
        candidates = {k:signals(data[k],i) for k in PAIRS}
        for name,a in accounts.items():
            trade = step(a,name,bars,candidates,slip,close and i==end-1)
            if trade and log is not None:
                log.append(trade)
