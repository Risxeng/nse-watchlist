# NSE Intraday Watchlist

Har trading din subah ~8:30 IST par ek GitHub Action `screener.py` chalata hai:
177 liquid NSE F&O stocks scan karta hai, top 10 intraday picks (entry, stop, T1 2.5%, T2 5%)
`public/data/` me JSON ke roop me save karta hai, aur commit kar deta hai.
Vercel har commit par website ko apne aap deploy kar deta hai.

Website par:
- Aaj ke 10 picks, saath me trend, volatility, volume aur 60 din ka 5%-move record
- Stocks tick karke "My trades" me daalo — capital aur risk % ke hisaab se quantity nikal aati hai
- Pichhli list ka result (target / stop / trigger hua ya nahi)
- Backtest hit-rate aur purani lists (date dropdown)

## Setup (ek baar)

1. GitHub par ek naya repo banao (jaise `nse-watchlist`) aur ye folder push karo:
   ```
   git remote add origin https://github.com/<username>/nse-watchlist.git
   git push -u origin main
   ```
2. Repo → **Settings → Actions → General → Workflow permissions** → **Read and write permissions** → Save.
3. Repo → **Actions → Daily watchlist → Run workflow** — ek baar manually chala ke check karo.
4. [vercel.com](https://vercel.com) → **Add New → Project** → ye repo import karo → Framework: **Other** → Deploy.
   `vercel.json` already batata hai ki site `public/` folder se serve ho.

Ab roz subah apni Vercel URL kholo.

## Local run

```
pip install -r requirements.txt
python screener.py
python -m http.server 8000 -d public   # phir http://localhost:8000
```

## Dhyan rakho

Ye ek screener hai, investment advice nahi. Data Yahoo Finance se aata hai (delayed, unofficial).
Backtest me sirf ~5% picks ne 5% move kiya aur ~33% ne 2.5% — isliye T1 hi realistic target hai.
Trade karne se pehle broker app me price check karo, aur hamesha stop-loss lagao.
