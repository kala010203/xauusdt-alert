"""Rolling paper replay. No credentials or orders. All timestamps in seconds."""
import json
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from feed31 import fetch, validate
from engine31 import account, local, replay
from strategies import NAMES, PAIRS, WARM

STATE = Path('.monitor-state/quant31.json')


def advance(path=STATE, now=None):
    now = int(time.time()) if now is None else now
    end = now//300*300-300
    if path.exists():
        state = json.loads(path.read_text())
        if state['version'] != '3.1' or set(state['accounts']) != set(NAMES):
            raise ValueError('incompatible paper snapshot')
        start = state['end']
        if start>end:
            raise ValueError('clock moved backwards')
        if end-start<3600:
            return state
    else:
        start = end
        state = dict(version='3.1', origin=start, end=start,
                     accounts={name:account() for name in NAMES}, history={}, trades=[])
    # Limit recovery work per run, without skipping candles.
    end = min(end,start+3*86400)
    def update(pair):
        if pair in state['history']:
            rows = state['history'][pair]+fetch(pair,start,end)
        else:
            rows = fetch(pair,start-WARM*300,end)
        validate(rows,start-WARM*300,end)
        return rows
    with ThreadPoolExecutor(4) as executor:
        data = dict(zip(PAIRS,executor.map(update,PAIRS)))
    log = state['trades']
    replay(data,WARM,len(data[PAIRS[0]]),state['accounts'],log=log)
    state.update(history={k:v[-WARM:] for k,v in data.items()},end=end)
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(state,ensure_ascii=False,allow_nan=False))
    tmp.replace(path)
    print('Quant 3.1 paper',local(start),local(end),len(log))
    return state


def digest(state):
    lines = [f"4U V3.1 模擬｜{local(state['origin'])} 起",
             f"資料至 {local(state['end'])} 台灣",
             '各自 170 U｜結案 勝率 淨值 最大回撤']
    for name in NAMES:
        a = state['accounts'][name]
        n = a['count']
        win = f"{a['wins']/n:.0%}" if n else '—'
        lines.append(f"{name} {n} {win} {a['equity']:.2f} {a['dd']:.1%}")
    lines.append('含假設費用與滑價，未計資金費。僅模擬。')
    return '\n'.join(lines)


if __name__ == '__main__':
    print(digest(advance()))
