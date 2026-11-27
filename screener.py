"""
NSE Intraday Screener
---------------------
    python screener.py              -> aaj ki top 10 list (console + public/data/*.json)
    python screener.py --backtest   -> pichle 60 din me is logic ka asli hit-rate

GitHub Action ise roz subah chalata hai aur website (public/) is JSON ko padhti hai.
Ye ek SCREENER hai, guarantee nahi.
"""
import argparse
import datetime as dt
import json
import math
import os
import sys
import warnings

import pandas as pd
import yfinance as yf

warnings.filterwarnings("ignore")

# Liquid F&O stocks (NSE). Isme add/remove kar sakte ho.
UNIVERSE = """
RELIANCE TCS HDFCBANK ICICIBANK INFY SBIN BHARTIARTL ITC LT KOTAKBANK AXISBANK
HINDUNILVR BAJFINANCE MARUTI SUNPHARMA TITAN ULTRACEMCO NTPC ONGC POWERGRID
TATASTEEL JSWSTEEL M&M ADANIENT ADANIPORTS COALINDIA BAJAJFINSV HCLTECH WIPRO
TECHM ASIANPAINT NESTLEIND GRASIM HINDALCO DRREDDY CIPLA EICHERMOT HEROMOTOCO
BPCL BRITANNIA APOLLOHOSP DIVISLAB INDUSINDBK SBILIFE HDFCLIFE TATACONSUM
SHRIRAMFIN TRENT BEL HAL BHEL IRFC RVNL IRCTC PFC RECLTD NHPC SAIL NMDC VEDL
NATIONALUM HINDCOPPER TATAPOWER ADANIGREEN ADANIPOWER JINDALSTEL DLF GODREJPROP
LODHA OBEROIRLTY PRESTIGE BANKBARODA PNB CANBK UNIONBANK IDFCFIRSTB FEDERALBNK
AUBANK BANDHANBNK YESBANK IDEA SUZLON ETERNAL PAYTM POLICYBZR NYKAA DIXON
KAYNES PERSISTENT COFORGE MPHASIS OFSS KPITTECH TATAELXSI CDSL BSE
ANGELONE MCX IEX HDFCAMC CHOLAFIN MUTHOOTFIN MANAPPURAM LICHSGFIN BAJAJ-AUTO
TVSMOTOR ASHOKLEY TMPV BHARATFORG MOTHERSON EXIDEIND ARE&M BOSCHLTD
CUMMINSIND SIEMENS ABB POLYCAB HAVELLS VOLTAS CROMPTON BLUESTARCO PIIND UPL
DEEPAKNTR AARTIIND SRF TATACHEM CHAMBLFERT GNFC COROMANDEL LUPIN AUROPHARMA
ZYDUSLIFE BIOCON GLENMARK ALKEM TORNTPHARM LAURUSLABS GRANULES MAXHEALTH
FORTIS INDIGO CONCOR GMRAIRPORT JSWENERGY TORNTPOWER CESC OIL PETRONET GAIL
IGL MGL HINDPETRO IOC DABUR MARICO GODREJCP COLPAL TATACOMM INDUSTOWER
PIDILITIND BERGEPAINT SHREECEM AMBUJACEM ACC DALBHARAT RAMCOCEM JUBLFOOD
DMART PAGEIND MFSL ICICIGI ICICIPRULI SBICARD LICI JIOFIN CGPOWER
""".split()

LOOKBACK_HIT = 60       # kitne din me 5% move ki frequency dekhni hai
MIN_TURNOVER_CR = 50    # min avg daily turnover (crore) - liquidity filter
TARGET = 0.05           # 5%
T1 = 0.025              # 2.5%
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
DATA_DIR = os.path.join("public", "data")


def download(period="2y"):
    tickers = [t + ".NS" for t in UNIVERSE]
    print(f"Downloading {len(tickers)} stocks from Yahoo Finance...", flush=True)
    raw = yf.download(tickers, period=period, interval="1d", group_by="ticker",
                      auto_adjust=False, progress=False, threads=True)
    data = {}
    for t in tickers:
        try:
            df = raw[t].dropna(subset=["Open", "High", "Low", "Close"])
        except KeyError:
            continue
        if len(df) >= 80:
            data[t.replace(".NS", "")] = df
    print(f"Got data for {len(data)} stocks.\n")
    return data


def features(df):
    """Har din ke features — sirf us din tak ki info use hoti hai (no look-ahead)."""
    f = pd.DataFrame(index=df.index)
    o, h, l, c, v = df["Open"], df["High"], df["Low"], df["Close"], df["Volume"]
    prev_c = c.shift(1)
    tr = pd.concat([h - l, (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)
    f["atr_pct"] = (tr.rolling(14).mean() / c) * 100

    up_move = (h - o) / o >= TARGET
    dn_move = (o - l) / o >= TARGET
    f["hit_any"] = (up_move | dn_move).rolling(LOOKBACK_HIT).mean() * 100

    f["rvol"] = v / v.rolling(20).mean()
    f["turnover_cr"] = (c * v).rolling(20).mean() / 1e7
    f["chg_pct"] = c.pct_change() * 100
    f["ema20"] = c.ewm(span=20).mean()
    f["ema50"] = c.ewm(span=50).mean()
    delta = c.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14).mean()
    f["rsi"] = 100 - 100 / (1 + gain / loss)
    f["hi20"] = h.rolling(20).max()
    f["lo20"] = l.rolling(20).min()
    f["close"], f["high"], f["low"] = c, h, l

    bull = (c > f["ema20"]) & (f["ema20"] > f["ema50"]) & (f["rsi"] > 55)
    bear = (c < f["ema20"]) & (f["ema20"] < f["ema50"]) & (f["rsi"] < 45)
    f["bias"] = "BOTH"
    f.loc[bull, "bias"] = "LONG"
    f.loc[bear, "bias"] = "SHORT"

    near_breakout = ((c >= f["hi20"] * 0.98) | (c <= f["lo20"] * 1.02)).astype(float)
    f["breakout"] = near_breakout
    f["score"] = (
        f["hit_any"] * 1.0
        + f["atr_pct"].clip(upper=8) * 4
        + f["rvol"].clip(upper=4) * 5
        + f["chg_pct"].abs().clip(upper=8) * 1.5
        + near_breakout * 5
    )
    return f


def rank_on(feats, date, n=10):
    rows = []
    for sym, f in feats.items():
        if date not in f.index:
            continue
        r = f.loc[date]
        if pd.isna(r["score"]) or r["turnover_cr"] < MIN_TURNOVER_CR or r["atr_pct"] < 2.5:
            continue
        rows.append({"symbol": sym, **r.to_dict()})
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).sort_values("score", ascending=False).head(n)


def trade_levels(r):
    """Returns side, entry, stop, target1, target2."""
    atr = r["atr_pct"] / 100 * r["close"]
    if r["bias"] == "SHORT":
        e = r["low"]
        return "SELL", e, e + 0.5 * atr, e * (1 - T1), e * (1 - TARGET)
    e = r["high"]
    return "BUY", e, e - 0.5 * atr, e * (1 + T1), e * (1 + TARGET)


def rnd(x, k=2):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), k)


# ---------------------------------------------------------------- outcome check
def evaluate(pick, candle):
    """Kal ki pick ko aaj ke daily candle pe check karo."""
    o, h, l, c = (float(candle[k]) for k in ("Open", "High", "Low", "Close"))
    e, sl, t1, t2 = pick["entry"], pick["stop"], pick["target1"], pick["target2"]
    if pick["side"] == "BUY":
        triggered = h >= e
        hit1, hit2, slhit = h >= t1, h >= t2, l <= sl
    else:
        triggered = l <= e
        hit1, hit2, slhit = l <= t1, l <= t2, h >= sl
    if not triggered:
        status = "NOT TRIGGERED"
    elif hit2 and not slhit:
        status = "TARGET 2"
    elif hit1 and not slhit:
        status = "TARGET 1"
    elif slhit and hit1:
        status = "SL + T1 (order unclear)"
    elif slhit:
        status = "STOP LOSS"
    else:
        status = "OPEN / NO HIT"
    return {**pick, "open": rnd(o), "high": rnd(h), "low": rnd(l), "close": rnd(c),
            "max_up_pct": rnd((h - o) / o * 100), "max_dn_pct": rnd((o - l) / o * 100),
            "status": status}


def evaluate_previous(data, today_date):
    """History me se pichli list dhundo (data_date < today) aur uska result nikalo."""
    hist_dir = os.path.join(DATA_DIR, "history")
    if not os.path.isdir(hist_dir):
        return None
    files = sorted(f for f in os.listdir(hist_dir) if f.endswith(".json") and f[0].isdigit() and f[:10] < str(today_date))
    if not files:
        return None
    with open(os.path.join(hist_dir, files[-1]), encoding="utf-8") as fh:
        prev = json.load(fh)
    ts = pd.Timestamp(today_date)
    out = []
    for p in prev["picks"]:
        df = data.get(p["symbol"])
        if df is None or ts not in df.index:
            continue
        out.append(evaluate(p, df.loc[ts]))
    return {"list_date": prev["data_date"], "session_date": str(today_date), "picks": out}


# ---------------------------------------------------------------- backtest
def backtest(data, feats, days=60, n=10):
    dates = sorted(set().union(*[f.index for f in feats.values()]))[-(days + 1):]
    res = []
    for prev, today in zip(dates[:-1], dates[1:]):
        for _, r in rank_on(feats, prev, n).iterrows():
            df = data[r["symbol"]]
            if today not in df.index:
                continue
            d = df.loc[today]
            up = (d["High"] - d["Open"]) / d["Open"]
            dn = (d["Open"] - d["Low"]) / d["Open"]
            fav = up if r["bias"] == "LONG" else dn if r["bias"] == "SHORT" else max(up, dn)
            res.append({"date": today, "fav": fav})
    res = pd.DataFrame(res)
    res["hit5"], res["hit25"] = res["fav"] >= TARGET, res["fav"] >= T1
    per_day = res.groupby("date")["hit5"].sum()
    return {
        "days": days, "picks": int(len(res)),
        "hit5": int(res["hit5"].sum()), "hit5_rate": rnd(res["hit5"].mean() * 100, 1),
        "hit25_rate": rnd(res["hit25"].mean() * 100, 1),
        "avg_5pct_per_day": rnd(per_day.mean(), 1),
        "avg_fav_move": rnd(res["fav"].mean() * 100, 2),
    }


# ---------------------------------------------------------------- main run
def run(n=10, do_backtest=True, asof=None):
    data = download("2y")
    feats = {s: features(df) for s, df in data.items()}
    last = pd.Timestamp(asof) if asof else max(f.index[-1] for f in feats.values())
    picks_df = rank_on(feats, last, n)

    ctx = yf.download(["^NSEI", "^INDIAVIX"], period="10d", progress=False, auto_adjust=False)["Close"]
    nifty = ctx["^NSEI"].dropna()
    vix = float(ctx["^INDIAVIX"].dropna().iloc[-1])

    picks = []
    for i, (_, r) in enumerate(picks_df.iterrows(), 1):
        side, e, sl, t1, t2 = trade_levels(r)
        picks.append({
            "rank": i, "symbol": r["symbol"], "bias": r["bias"], "side": side,
            "entry": rnd(e), "stop": rnd(sl), "target1": rnd(t1), "target2": rnd(t2),
            "risk_pct": rnd(abs(e - sl) / e * 100), "prev_close": rnd(r["close"]),
            "atr_pct": rnd(r["atr_pct"], 1), "hit5_60d": rnd(r["hit_any"], 0),
            "rvol": rnd(r["rvol"], 1), "rsi": rnd(r["rsi"], 0), "chg_pct": rnd(r["chg_pct"], 1),
            "turnover_cr": rnd(r["turnover_cr"], 0), "breakout": bool(r["breakout"]),
            "score": rnd(r["score"], 0),
        })

    report = {
        "generated_at": dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"),
        "data_date": str(last.date()),
        "market": {"nifty_close": rnd(nifty.iloc[-1]), "nifty_chg": rnd(nifty.pct_change().iloc[-1] * 100),
                   "vix": rnd(vix)},
        "universe": len(data),
        "picks": picks,
        "previous": evaluate_previous(data, last.date()),
        "backtest": backtest(data, feats) if do_backtest else None,
    }

    os.makedirs(os.path.join(DATA_DIR, "history"), exist_ok=True)
    with open(os.path.join(DATA_DIR, "latest.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)
    with open(os.path.join(DATA_DIR, "history", f"{last.date()}.json"), "w", encoding="utf-8") as fh:
        json.dump(report | {"previous": None, "backtest": None}, fh, indent=1)
    dates = sorted(f[:10] for f in os.listdir(os.path.join(DATA_DIR, "history"))
                   if f.endswith(".json") and f[0].isdigit())
    with open(os.path.join(DATA_DIR, "history", "index.json"), "w", encoding="utf-8") as fh:
        json.dump(dates, fh)

    # console summary
    m = report["market"]
    print(f"WATCHLIST for session after {last.date()} | Nifty {m['nifty_chg']:+.2f}% | VIX {vix:.1f}")
    print(pd.DataFrame(picks)[["rank", "symbol", "side", "entry", "stop", "target1", "target2",
                               "atr_pct", "hit5_60d", "rvol"]].to_string(index=False))
    if report["backtest"]:
        b = report["backtest"]
        print(f"\nBacktest {b['days']}d: 5% hit {b['hit5_rate']}% | 2.5% hit {b['hit25_rate']}% "
              f"| avg 5%-movers/day {b['avg_5pct_per_day']}")
    print(f"\nSaved {DATA_DIR}/latest.json")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", type=int, default=10)
    ap.add_argument("--no-backtest", action="store_true")
    ap.add_argument("--asof", help="purani date ki list banane ke liye (YYYY-MM-DD), testing ke liye")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    run(a.n, not a.no_backtest, a.asof)
