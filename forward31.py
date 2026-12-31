"""Rolling paper replay. No credentials or orders. All timestamps in seconds."""
import json
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from feed31 import fetch, validate
from engine31 import account, local, replay
from strategies import NAMES, PAIRS, WARM, replay_pairs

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
            if 'paper500' in state:
                return state
            # Seed from the existing checkpoint without replaying or editing V3.1.
            import paper500
            state['paper500'] = paper500.fresh(start)
            persist(path,state)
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
    pairs = replay_pairs(state['accounts'])
    with ThreadPoolExecutor(4) as executor:
        data = dict(zip(pairs,executor.map(update,pairs)))
    log = state['trades']
    replay(data,WARM,len(data[PAIRS[0]]),state['accounts'],log=log)
    # Isolate the experiment from the original five accounts and trade log.
    try:
        import paper500
        trial = paper500.advance(state.get('paper500'),data,start,end)
        json.dumps(trial, allow_nan=False)
        state['paper500'] = trial
    except Exception as exc:
        # Leave the last consistent checkpoint in place for automatic replay.
        raise RuntimeError('500U replay failed: '+type(exc).__name__) from None
    keep = replay_pairs(state['accounts'])
    state.update(history={k:data[k][-WARM:] for k in keep},end=end)
    persist(path,state)
    print('Quant 3.1 paper',local(start),local(end),len(log))
    return state


def persist(path,state):
    path.parent.mkdir(exist_ok=True,parents=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(state,ensure_ascii=False,allow_nan=False))
    tmp.replace(path)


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


def desk_summary(state):
    """Only the figures already printed in digest(), for the read-only 4U desk.
    Keep runner files, market history, credentials and individual trades out.
    """
    rows = []
    for name in NAMES:
        a = state['accounts'][name]
        n = a['count']
        rate = int(f"{a['wins']/n:.0%}"[:-1]) if n else None
        rows.append([n, rate, float(f"{a['equity']:.2f}"), float(f"{100*a['dd']:.1f}")])
    return [state['origin'], state['end'], rows]


if __name__ == '__main__':
    snapshot = advance()
    print(digest(snapshot))
    # Machine-readable copy of the public summary, no extra network requests.
    print('::notice title=4U Quant 4.0::4U-PAPER-31 ' +
          json.dumps(desk_summary(snapshot), separators=(',', ':'), allow_nan=False))

    if 'paper500' in snapshot:
        import paper500
        paper500.report(snapshot['paper500'])
    else:
        print('500U waiting for first eligible refresh')
