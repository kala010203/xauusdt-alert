"""Offline or public GET only. Independent of monitor state and notifications."""
import argparse
import csv
import hashlib
import json
import math
import statistics
import time
from pathlib import Path

from engine31 import account, local, step
from feed31 import fetch, validate
from strategies import PAIRS, NAMES, WARM, signals, FEE

DAY = 288
GRID = [(n, w) for n in NAMES for w in (0, 12, 48)]
NORMAL, STRESS = .0002, .0005


def candidates(rows, i):
    # Direction must agree with the previous 1h or 4h close-to-close move.
    out = {}
    for name, (side, atr) in signals(rows, i).items():
        for w in (0, 12, 48):
            if not w or side * (rows[i-1][4] - rows[i-1-w][4]) > 0:
                out[name, w] = (side, atr)
    return out


def evaluate(data, start, days, rules, ledger, phase):
    states = {(r, s): account() for r in rules for s in (NORMAL, STRESS)}
    returns = {k: [] for k in states}
    last = {k: a['cash'] for k, a in states.items()}
    stop = start + days * DAY
    for i in range(start, stop):
        bars = {p: data[p][i] for p in PAIRS}
        picks = {p: candidates(data[p], i) for p in PAIRS}
        for k, a in states.items():
            r, slip = k
            trade = step(a, r, bars, picks, slip, i == stop-1)
            if trade:
                ledger.writerow([phase, *r, slip, *trade[1:]])
            if (i-start+1) % DAY == 0:
                returns[k].append(a['equity']/last[k]-1)
                last[k] = a['equity']
    result = []
    for r in rules:
        a, b = (states[r, s] for s in (NORMAL, STRESS))
        daily = returns[r, NORMAL]
        sd = statistics.stdev(daily)
        t = statistics.mean(daily)*math.sqrt(days)/sd if sd else None
        row = dict(strategy=r[0], hours=r[1]//12, closed=a['count'],
                   wins=a['wins'], net=a['cash']-170, drawdown=a['dd'],
                   fees=a['fees'], daily_t=t, stress_net=b['cash']-170,
                   stress_closed=b['count'], stress_dd=b['dd'])
        row['reject'] = reasons(row)
        result.append(row)
    return result


def reasons(row):
    fails = []
    if row['closed'] < 100:
        fails.append('平倉不足100筆')
    if row['daily_t'] is None or row['daily_t'] <= 3:
        fails.append('日報酬t值未超過3或無法估算')
    if row['net'] <= 0 or row['stress_net'] <= 0:
        fails.append('一般或高滑價損益未轉正')
    return fails


def select(rows):
    eligible = [r for r in rows if not r['reject']]
    if not eligible:
        return []
    best = max(eligible, key=lambda r: r['stress_net'])
    return [(best['strategy'], best['hours']*12)]


def run(end, out, source=None):
    begin = end - (90*DAY+WARM)*300
    if end % 300 or end > time.time():
        raise ValueError('expected a closed 5m boundary')
    out.mkdir(parents=True, exist_ok=False)
    data, hashes = {}, {}
    for p in PAIRS:
        rows = (json.loads((source/(p+'.json')).read_text()) if source
                else fetch(p, begin, end))
        validate(rows, begin, end)
        data[p] = rows
        blob = json.dumps(rows, separators=(',', ':')).encode()
        hashes[p] = hashlib.sha256(blob).hexdigest()
        (out/(p+'.json')).write_bytes(blob)
    cut = WARM + 60*DAY
    report = dict(start=local(begin+WARM*300), split=local(end-30*86400),
                  end=local(end), end_epoch=end, sha256=hashes, fee=FEE,
                  slip=[NORMAL, STRESS], source='local' if source else 'OKX',
                  funding_included=False)
    with (out/'ledger.csv').open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow('階段,策略,回看根數,滑價率,開倉,出場K結束,市場,方向,進場價,出場價,數量,費用,損益,原因,餘額'.split(','))
        train = evaluate(data, WARM, 60, GRID, w, 'train')
        winner = select(train)
        test = evaluate(data, cut, 30, winner, w, 'test') if winner else []
    status = ('全數淘汰，保留期未測' if not test else
              '保留期淘汰' if test[0]['reject'] else '僅列入模擬觀察')
    report.update(train=train, test=test, status=status)
    (out/'report.json').write_text(json.dumps(report, ensure_ascii=False,
                                              allow_nan=False, indent=2))
    lines = [f"## 4U V3.2 · {status}", '',
             f"台灣時間 {report['start']} 至 {report['end']}，分界 {report['split']}",
             '各組起始 170 USDT，已扣手續費及滑價，未含資金費。重複期間僅供探索。','',
             '|階段|策略|順勢時數|平倉|淨損益 U|高滑價 U|回撤|每日 t|結果|',
             '|---|---|---:|---:|---:|---:|---:|---:|---|']
    for phase, rows in [('前60天', train), ('後30天', test)]:
        for r in rows:
            t = '—' if r['daily_t'] is None else f"{r['daily_t']:.2f}"
            lines.append(f"|{phase}|{r['strategy']}|{r['hours']}|{r['closed']}|"
                         f"{r['net']:.2f}|{r['stress_net']:.2f}|{r['drawdown']:.2%}|"
                         f"{t}|{'、'.join(r['reject']) or '達門檻'}|")
    md = '\n'.join(lines)+'\n'
    (out/'summary.md').write_text(md)
    print(md)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, help='directory with four candle JSON files')
    parser.add_argument('--end', type=int, default=int(time.time()//86400)*86400)
    parser.add_argument('--out', type=Path, default=Path('results32'))
    args = parser.parse_args()
    run(args.end, args.out, args.source)
