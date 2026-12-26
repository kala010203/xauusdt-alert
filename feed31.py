"""Public GET only. Fail closed if a single completed candle is missing."""
import json
import math
import time
from urllib.parse import urlencode
from urllib.request import urlopen, Request
from strategies import PAIRS, EXIT_ONLY


def validate(rows, start, end):
    if len(rows)*300 != end-start:
        raise ValueError('missing data')
    for i,(t,o,h,l,c,v) in enumerate(rows):
        if (t != start+i*300 or t%300 or
            not all(map(math.isfinite,(o,h,l,c,v))) or
            not (0<l<=min(o,c)<=max(o,c)<=h and v>=0)):
            raise ValueError(f'invalid bar {t}')


def fetch(pair, start, end):
    if pair not in PAIRS + EXIT_ONLY or start>=end:
        raise ValueError('invalid request')
    pool = {}
    cursor = end
    while cursor>start:
        query = urlencode(dict(instId=pair+'-USDT-SWAP',bar='5m',limit=300,after=cursor*1000))
        req = Request('https://www.okx.com/api/v5/market/history-candles?'+query,
                      headers={'User-Agent':'Mozilla/5.0 QuantMonitor/3.1'})
        for attempt in range(3):
            try:
                with urlopen(req, timeout=12) as response:
                    payload = json.load(response)
                if payload['code'] != '0':
                    raise ValueError('OKX data unavailable')
                page = [[int(x[0])//1000,*map(float,x[1:6])] for x in payload['data']
                        if x[8]=='1' and start*1000<=int(x[0])<cursor*1000]
                if not page:
                    raise ValueError('missing page')
                break
            except Exception:
                if attempt==2:
                    raise
                time.sleep(2**attempt)
        pool.update({x[0]:x for x in page})
        cursor = min(pool)
        time.sleep(.15)
    rows = sorted(pool.values())
    validate(rows,start,end)
    return rows
