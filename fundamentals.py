"""
Long-term fundamental screener (Nifty Midcap 150 + Smallcap 250)
----------------------------------------------------------------
    python fundamentals.py          -> public/data/longterm.json

Multibagger companies me aksar dikhne wale lakshan check karta hai:
growth, ROCE/ROE, kam debt, promoter holding aur sahi valuation.
Ye research ke liye SHORTLIST hai, khareedne ki list nahi.
Data Yahoo Finance se — Indian companies ke liye kabhi-kabhi adhoora hota hai.
"""
import datetime as dt
import json
import math
import os
import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import yfinance as yf

warnings.filterwarnings("ignore")

UNIVERSE_FILE = os.path.join("data", "universe_longterm.csv")
OUT = os.path.join("public", "data", "longterm.json")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
FINANCIALS = {"Financial Services"}   # banks/NBFC: D/E aur ROCE ka matlab alag hota hai

CRITERIA = [
    # key, label, test
    ("sales_cagr", "Sales growth ≥ 15%/yr (3y)", lambda v: v >= 15),
    ("profit_cagr", "Profit growth ≥ 20%/yr (3y)", lambda v: v >= 20),
    ("roe", "ROE ≥ 15%", lambda v: v >= 15),
    ("roce", "ROCE ≥ 15%", lambda v: v >= 15),
    ("de", "Debt/Equity ≤ 0.5", lambda v: v <= 0.5),
    ("promoter", "Promoter/insider holding ≥ 40%", lambda v: v >= 40),
    ("peg", "PEG ≤ 1.5", lambda v: 0 < v <= 1.5),
]


def num(x):
    try:
        x = float(x)
        return None if math.isnan(x) or math.isinf(x) else x
    except (TypeError, ValueError):
        return None


def cagr(new, old, years):
    if new is None or old is None or old <= 0 or new <= 0:
        return None
    return ((new / old) ** (1 / years) - 1) * 100


def row_val(df, name, col):
    if df is None or df.empty or name not in df.index or col >= len(df.columns):
        return None
    return num(df.loc[name].iloc[col])


def fetch(sym, tries=3):
    """Yahoo sometimes rate-limits and returns empty data, so retry with a pause."""
    for attempt in range(tries):
        try:
            t = yf.Ticker(sym + ".NS")
            info = t.info or {}
            inc = t.income_stmt
            bal = t.balance_sheet
            if info.get("marketCap") and inc is not None and not inc.empty:
                break
        except Exception:
            pass
        if attempt == tries - 1:
            return None
        time.sleep(5 * (attempt + 1))

    # last 4 annual reports -> 3-year CAGR (use the oldest available non-empty column)
    rev = [row_val(inc, "Total Revenue", i) for i in range(5)]
    ni = [row_val(inc, "Net Income", i) for i in range(5)]
    span = max((i for i in range(1, 5) if rev[i] is not None and ni[i] is not None), default=None)
    sales_cagr = cagr(rev[0], rev[span], span) if span else None
    profit_cagr = cagr(ni[0], ni[span], span) if span else None

    ebit = row_val(inc, "EBIT", 0)
    ta, cl = row_val(bal, "Total Assets", 0), row_val(bal, "Current Liabilities", 0)
    roce = ebit / (ta - cl) * 100 if ebit is not None and ta and cl is not None and ta > cl else None

    pe = num(info.get("trailingPE"))
    peg = pe / profit_cagr if pe and profit_cagr and profit_cagr > 0 else None
    de = num(info.get("debtToEquity"))
    price, hi52 = num(info.get("currentPrice")), num(info.get("fiftyTwoWeekHigh"))
    return {
        "mcap_cr": (num(info.get("marketCap")) or 0) / 1e7 or None,
        "price": price,
        "pe": pe,
        "pb": num(info.get("priceToBook")),
        "sales_cagr": sales_cagr,
        "profit_cagr": profit_cagr,
        "roe": (num(info.get("returnOnEquity")) or 0) * 100 if info.get("returnOnEquity") is not None else None,
        "roce": roce,
        "de": de / 100 if de is not None else None,
        "promoter": num(info.get("heldPercentInsiders")) * 100 if num(info.get("heldPercentInsiders")) is not None else None,
        "peg": peg,
        "rev_growth_q": num(info.get("revenueGrowth")) * 100 if num(info.get("revenueGrowth")) is not None else None,
        "from_52w_high": (price / hi52 - 1) * 100 if price and hi52 else None,
        "years": span,
    }


def evaluate(row):
    checks, passed, applicable = {}, 0, 0
    for key, _, test in CRITERIA:
        if row["Industry"] in FINANCIALS and key in ("roce", "de"):
            checks[key] = None          # not applicable
            continue
        v = row.get(key)
        if v is None:
            checks[key] = None          # data missing
            continue
        ok = bool(test(v))
        checks[key] = ok
        applicable += 1
        passed += ok
    return checks, passed, applicable


def score(r):
    """Quality + growth score used to sort stocks that pass the same number of checks."""
    s = 0
    s += min(r.get("profit_cagr") or 0, 60) * 0.6
    s += min(r.get("sales_cagr") or 0, 50) * 0.6
    s += min(r.get("roce") or r.get("roe") or 0, 50) * 0.8
    s -= min(r.get("de") or 0, 2) * 10
    if r.get("peg"):
        s -= min(r["peg"], 5) * 4
    return s


def rnd(x, k=1):
    return None if x is None else round(x, k)


def main():
    uni = pd.read_csv(UNIVERSE_FILE)
    syms = uni["Symbol"].tolist()
    print(f"Fetching fundamentals for {len(syms)} companies (takes a few minutes)...", flush=True)
    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(fetch, syms))

    rows = []
    for (_, u), f in zip(uni.iterrows(), results):
        if not f:
            continue
        r = {"symbol": u["Symbol"], "company": u["Company"], "industry": u["Industry"],
             "index": u["Index"], **f, "Industry": u["Industry"]}
        checks, passed, applicable = evaluate(r)
        possible = len(CRITERIA) - (2 if u["Industry"] in FINANCIALS else 0)
        if applicable < possible - 1:
            continue                    # more than one check has missing data
        r.pop("Industry")
        rows.append({**{k: (rnd(v, 2 if k in ("peg", "de") else 1) if isinstance(v, float) else v)
                        for k, v in r.items()},
                     "checks": checks, "passed": passed, "applicable": applicable,
                     "score": rnd(score(r))})

    rows.sort(key=lambda r: (r["passed"] / r["applicable"], r["passed"], r["score"]), reverse=True)
    shortlist = [r for r in rows if r["applicable"] - r["passed"] <= 1][:50]
    for i, r in enumerate(shortlist, 1):
        r["rank"] = i

    out = {
        "generated_at": dt.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST"),
        "universe": len(syms),
        "with_data": len(rows),
        "criteria": [{"key": k, "label": l} for k, l, _ in CRITERIA],
        "shortlist": shortlist,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)

    print(f"{len(rows)} companies had enough data; {len(shortlist)} in shortlist.\n")
    cols = ["rank", "symbol", "passed", "applicable", "sales_cagr", "profit_cagr", "roe", "roce", "de",
            "promoter", "pe", "peg", "mcap_cr"]
    print(pd.DataFrame(shortlist)[cols].head(30).to_string(index=False))
    print(f"\nSaved {OUT}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
