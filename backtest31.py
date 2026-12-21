"""Pinned 90 days ending at the V3 snapshot. No parameter fitting."""
import csv
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from engine31 import account, local, replay
from strategies import PAIRS, NAMES, WARM
from feed31 import fetch

END = 1797832800
DAY = 288
OUT = Path('results31')


def history(pair):
    begin = END-(90*DAY+WARM)*300
    rows = fetch(pair,begin,END)
    print(pair,len(rows),local(begin),local(END),flush=True)
    (OUT/(pair+'.json')).write_text(json.dumps(rows))
    return rows


def main():
    OUT.mkdir(exist_ok=True)
    with ThreadPoolExecutor(4) as workers:
        data = dict(zip(PAIRS,workers.map(history,PAIRS)))
    summary = {}
    for label,begin,end,slip in [('early60',0,60,.0002),('recent30',60,90,.0002),
                                ('all90',0,90,.0002),('stress90',0,90,.0005)]:
        accounts = {name:account() for name in NAMES}
        log = []
        replay(data,WARM+begin*DAY,WARM+end*DAY,accounts,slip,True,log)
        summary[label] = accounts
        with (OUT/(label+'.csv')).open('w',encoding='utf-8-sig',newline='') as out:
            writer = csv.writer(out)
            writer.writerow('策略,開倉,出場K結束,市場,方向,進場價,出場價,數量,費用,損益,原因,餘額'.split(','))
            writer.writerows(log)
        for name,a in accounts.items():
            total = sum(row[9] for row in log if row[0]==name)
            if abs(a['cash']-170-total)>1e-6:
                raise ValueError('ledger mismatch')
            print(label,name,a['count'],a['wins'],round(total,3),round(a['dd'],5),flush=True)
    (OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
