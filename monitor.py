import os
import json
import time
import urllib.request
import urllib.parse
import statistics
from datetime import datetime, timezone, timedelta

SYMBOLS = [
    "XAU-USDT-SWAP",
    "BTC-USDT-SWAP",
    "ETH-USDT-SWAP"
]

CAPITAL = 170
LEVERAGE = 10
RISK = 2
FEE = 0.0005

TOKEN = os.environ["TG_TOKEN"]
CHAT_ID = os.environ["TG_CHAT_ID"]

def telegram(message):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": message
    }).encode()

    try:
        with urllib.request.urlopen(
            url, data=data, timeout=20
        ) as response:
            result = json.load(response)
            if not result.get("ok"):
                raise RuntimeError("Telegram failed")
    except Exception:
        raise RuntimeError("Telegram delivery failed") from None

def candles(symbol, bar):
    params = urllib.parse.urlencode({
        "instId": symbol,
        "bar": bar,
        "limit": 150
    })
    url = (
        "https://www.okx.com/api/v5/market/candles?"
        + params
    )
    request = urllib.request.Request(
        url, headers={"User-Agent": "MarketMonitor/1.0"}
    )
    with urllib.request.urlopen(
        request, timeout=20
    ) as response:
        result = json.load(response)

    if result.get("code") != "0":
        raise RuntimeError("OKX API error")

    rows = [
        x for x in result["data"]
        if x[8] == "1"
    ]
    rows.sort(key=lambda x: int(x[0]))

    if len(rows) < 60:
        raise RuntimeError("Not enough candles")

    interval = {
        "5m": 300,
        "15m": 900,
        "1H": 3600
    }[bar]

    close_time = int(rows[-1][0]) / 1000 + interval

    if time.time() - close_time > interval + 120:
        raise RuntimeError("Stale candles")

    return rows

def ema(values, period):
    result = [values[0]]
    k = 2 / (period + 1)
    for value in values[1:]:
        result.append(
            value * k + result[-1] * (1-k)
        )
    return result

def rsi(values, period):
    changes = [
        b-a for a,b in zip(values, values[1:])
    ]
    gains = [max(x,0) for x in changes]
    losses = [max(-x,0) for x in changes]

    gain = sum(gains[:period]) / period
    loss = sum(losses[:period]) / period

    for g,l in zip(
        gains[period:], losses[period:]
    ):
        gain = (gain*(period-1)+g)/period
        loss = (loss*(period-1)+l)/period

    if loss == 0:
        return 100 if gain > 0 else 50

    return 100 - 100/(1+gain/loss)

def macd(values):
    fast = ema(values,12)
    slow = ema(values,26)
    dif = [a-b for a,b in zip(fast,slow)]
    dea = ema(dif,9)
    return [
        a-b for a,b in zip(dif,dea)
    ]

def analyze(symbol):
    m5 = candles(symbol,"5m")
    m15 = candles(symbol,"15m")
    h1 = candles(symbol,"1H")

    c5 = [float(x[4]) for x in m5]
    c15 = [float(x[4]) for x in m15]
    c1h = [float(x[4]) for x in h1]

    price = c5[-1]
    e5 = ema(c5,5)[-1]
    e10 = ema(c5,10)[-1]
    e20 = ema(c5,20)[-1]

    r6 = rsi(c5,6)
    r12 = rsi(c5,12)
    r24 = rsi(c5,24)

    histogram = macd(c5)

    bull = (
        c1h[-1] > ema(c1h,20)[-1]
        and c15[-1] > ema(c15,20)[-1]
    )
    bear = (
        c1h[-1] < ema(c1h,20)[-1]
        and c15[-1] < ema(c15,20)[-1]
    )

    support = min(
        float(x[3]) for x in m5[-21:-1]
    )
    resistance = max(
        float(x[2]) for x in m5[-21:-1]
    )

    volume = float(m5[-1][5])
    average_volume = statistics.mean(
        float(x[5]) for x in m5[-21:-1]
    )

    volume_ok = volume > average_volume * 1.2

    long_signal = (
        bull
        and price > e5 > e10 > e20
        and 50 < r6 < 75
        and histogram[-1] > 0
        and histogram[-1] > histogram[-2]
        and price > float(m5[-2][2])
        and volume_ok
    )

    short_signal = (
        bear
        and price < e5 < e10 < e20
        and 25 < r6 < 50
        and histogram[-1] < 0
        and histogram[-1] < histogram[-2]
        and price < float(m5[-2][3])
        and volume_ok
    )

    now = datetime.now(
        timezone(timedelta(hours=8))
    ).strftime("%m/%d %H:%M")

    summary = (
        f"{symbol}\n"
        f"時間：{now} 台灣時間\n"
        f"收盤價：{price:.4f}\n"
        f"RSI6：{r6:.1f}\n"
        f"RSI12：{r12:.1f}\n"
        f"RSI24：{r24:.1f}\n"
        f"支撐：{support:.4f}\n"
        f"壓力：{resistance:.4f}\n"
    )

    print(summary)

    if long_signal:
        side = "做多"
        stop = min(
            float(x[3]) for x in m5[-5:]
        )
        target = resistance
        distance = price-stop
        reward = target-price

    elif short_signal:
        side = "做空"
        stop = max(
            float(x[2]) for x in m5[-5:]
        )
        target = support
        distance = stop-price
        reward = price-target

    else:
        return summary

    if distance <= 0 or reward <= 0:
        return summary

    net_risk = distance + (price+stop)*FEE
    net_reward = reward - (price+target)*FEE

    rr = net_reward/net_risk

    if rr < 2:
        return summary

    quantity = RISK/net_risk
    margin = quantity*price/LEVERAGE

    if margin > CAPITAL*0.35:
        return summary

    telegram(
        f"交易觀察訊號：{side}\n\n"
        + summary
        + f"\n參考進場：{price:.4f}\n"
        + f"停損：{stop:.4f}\n"
        + f"目標：{target:.4f}\n"
        + f"報酬風險比：{rr:.2f}\n"
        + f"參考保證金：{margin:.2f} U\n"
        + f"計畫風險：{RISK} U\n"
        + "請確認即時行情後自行判斷。\n"
        + "未計滑價與資金費。"
    )

    return summary

def main():
    test_mode = os.environ.get(
        "TEST_MODE","false"
    ).lower() == "true"

    if test_mode:
        telegram(
            "監控系統連線測試成功！\n"
            "監控標的：黃金、BTC、ETH"
        )

    errors = 0

    for symbol in SYMBOLS:
        try:
            analyze(symbol)
        except Exception as error:
            errors += 1
            print(
                symbol,
                type(error).__name__,
                "monitor failed"
            )

    if errors:
        raise RuntimeError(
            f"{errors} market checks failed"
        )

if __name__ == "__main__":
    main()
