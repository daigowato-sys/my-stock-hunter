import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from concurrent.futures import ThreadPoolExecutor
import pandas as pd, yfinance as yf, value_map as v, time
T = [x.strip() for x in open("tickers.txt") if x.strip()]
def f(t):
    for k in range(4):
        try:
            i = yf.Ticker(t).info
            if i.get("shortName"): return t, i["shortName"], i.get("sector") or "未分類", i.get("trailingPE"), i.get("priceToBook")
        except Exception: pass
        time.sleep(4 * (k + 1))
    return t, t, "失敗", None, None
d = pd.DataFrame(ThreadPoolExecutor(4).map(f, T), columns=["コード", "企業", "業種", "PER", "PBR"])
print("CHK", d["業種"].value_counts().to_dict())
for s, g in d.groupby("業種"):
    m, sk = v.prepare(g)
    print("CHK", s, s in v.SECTORS, len(m), "PER中央", round(m.PER.median(), 1) if len(m) else None, "ROE", m.ROE.describe()[["min", "50%", "max"]].round(1).tolist() if len(m) else None, "PBR", m.PBR.agg(["min", "max"]).round(2).tolist(), "計算不可", sk)
print("CHK", d[(d.PBR > 12) | (d.PBR < .3) | (d.PER > 150) | (d.PER < 4)].to_dict("records"))
