"""サイン（🔥最強 / GCだけ / MACD買だけ）の有効性を過去10年で検証する。

合格ライン（結果を見る前に決めたもの。後から変えないこと）
  主な指標: 🔥最強の「20日後」の超過リターン
            = 銘柄のリターン - 同じ日の全銘柄平均 - 往復コスト
  1. 平均の超過リターンがプラス
  2. 同じ日に同じ数だけ無作為に選んだ場合の上位5%に入る
  3. 前半7年・後半3年の両方で、平均の超過リターンがプラス
  3つとも満たしたときだけ「有効の可能性あり」とする。

買い方: サインの翌営業日の始値で買い、サインのh営業日後の終値で売る（アプリの過去検証と同じ数え方）
"""
import json
import os
import sys
import time

import numpy as np
import pandas as pd
import yfinance as yf

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from indicators import drop_incomplete_bar, golden_cross, macd_cross  # noqa: E402

HORIZONS = [5, 20, 60]
MAIN_H = 20
COST = 0.2           # 往復コスト(%)
YEARS, LATE_YEARS = 10, 3
N_SIM = 5000
WARMUP = 100         # 指標が安定するまで捨てる本数
MAX_DAILY_MOVE = 0.45  # 値幅制限を超える動きはデータの誤り（分割の未調整など）とみなす
LABELS = ["🔥最強", "GCだけ", "MACD買だけ"]


def load(tickers: list[str]) -> dict[str, pd.DataFrame]:
    out = {}
    for attempt in range(3):
        rest = [t for t in tickers if t not in out]
        for i in range(0, len(rest), 45):
            part = rest[i:i + 45]
            data = yf.download(part, period="11y", group_by="ticker", auto_adjust=True,
                               threads=True, progress=False)
            for t in part:
                if data is not None and t in data.columns.get_level_values(0):
                    df = drop_incomplete_bar(data[t].dropna(subset=["Open", "Close"]), t)
                    df = df[(df["Open"] > 0) & (df["Close"] > 0)]
                    if len(df) > WARMUP + max(HORIZONS):
                        out[t] = df
            time.sleep(2)
        if len(out) == len(tickers):
            break
        time.sleep(20)
    return out


def build(prices: dict[str, pd.DataFrame]):
    """銘柄ごとに計算し、(日付×銘柄) の表にそろえる"""
    sig = {k: {} for k in LABELS}
    ret = {h: {} for h in HORIZONS}
    bad_bars = 0
    for t, df in prices.items():
        close, open_ = df["Close"], df["Open"]
        gc, macd = golden_cross(close), macd_cross(close)
        usable = pd.Series(np.arange(len(df)) >= WARMUP, index=df.index)
        sig["🔥最強"][t] = gc & macd & usable
        sig["GCだけ"][t] = gc & ~macd & usable
        sig["MACD買だけ"][t] = macd & ~gc & usable
        bad = (close.pct_change().abs() > MAX_DAILY_MOVE) | ((open_ / close.shift(1) - 1).abs() > MAX_DAILY_MOVE)
        bad_bars += int(bad.sum())
        nbad = bad.cumsum()
        for h in HORIZONS:
            r = (close.shift(-h) / open_.shift(-1) - 1) * 100
            r[(nbad.shift(-h) - nbad) > 0] = np.nan   # 保有期間中に異常値があれば除く
            r[~usable] = np.nan
            ret[h][t] = r
    sig = {k: pd.DataFrame(v).sort_index() for k, v in sig.items()}
    ret = {h: pd.DataFrame(v).sort_index() for h, v in ret.items()}
    end = ret[MAIN_H].index[-1]
    start = end - pd.DateOffset(years=YEARS)
    sig = {k: (v[v.index >= start] == True) for k, v in sig.items()}  # noqa: E712
    ret = {h: v[v.index >= start] for h, v in ret.items()}
    return sig, ret, start, end, bad_bars


def evaluate(sig: pd.DataFrame, ret: pd.DataFrame, split, rng, n_sim=N_SIM) -> dict:
    R = ret.to_numpy()
    with np.errstate(all="ignore"):
        n_ok = (~np.isnan(R)).sum(axis=1)
        bench = np.where(n_ok >= 50, np.nansum(R, axis=1) / np.maximum(n_ok, 1), np.nan)
    ex = R - bench[:, None] - COST
    hit = sig.to_numpy() & ~np.isnan(ex)
    n = int(hit.sum())
    if n == 0:
        return {"n": 0}
    rows, _ = np.nonzero(hit)
    vals, raw = ex[hit], R[hit] - COST
    dates = ret.index[rows]
    late = dates >= split

    # 同じ日に同じ数だけ無作為に選んだ場合
    total = np.zeros(n_sim)
    for d, k in zip(*np.unique(rows, return_counts=True)):
        pool = ex[d][~np.isnan(ex[d])]
        total += pool[rng.integers(0, len(pool), (n_sim, k))].sum(axis=1)
    sim = total / n

    # 月ごとにまとめて抽出し直した95%区間（同じ時期に固まる影響を反映）
    g = pd.DataFrame({"m": dates.strftime("%Y-%m"), "v": vals}).groupby("m")["v"].agg(["sum", "count"]).to_numpy()
    pick = rng.integers(0, len(g), (n_sim, len(g)))
    boot = g[pick, 0].sum(axis=1) / g[pick, 1].sum(axis=1)

    mean = lambda a: float(a.mean()) if len(a) else None  # noqa: E731
    return {
        "n": n, "days": int(len(np.unique(rows))),
        "win_rate": float((raw > 0).mean() * 100), "mean_return": mean(raw),
        "mean_excess": mean(vals), "median_excess": float(np.median(vals)),
        "beat_rate": float((vals > 0).mean() * 100),
        "ci95": [float(x) for x in np.percentile(boot, [2.5, 97.5])],
        "random_mean": float(sim.mean()), "random_top5": float(np.percentile(sim, 95)),
        "p_random": float((np.sum(sim >= vals.mean()) + 1) / (n_sim + 1)),
        "early": {"n": int((~late).sum()), "mean_excess": mean(vals[~late])},
        "late": {"n": int(late.sum()), "mean_excess": mean(vals[late])},
        "bench_win_rate": float(np.mean((R[~np.isnan(ex)] - COST) > 0) * 100),
        "bench_mean_return": float(np.mean(R[~np.isnan(ex)] - COST)),
    }


def verdict(r: dict) -> dict:
    c = {
        "1. 平均との差がプラス": r["n"] > 0 and r["mean_excess"] > 0,
        "2. 無作為の上位5%に入る": r["n"] > 0 and r["p_random"] <= 0.05,
        "3. 前半・後半ともプラス": r["n"] > 0 and (r["early"]["mean_excess"] or -1) > 0
                                   and (r["late"]["mean_excess"] or -1) > 0,
    }
    return {"checks": {k: bool(v) for k, v in c.items()}, "pass": bool(all(c.values()))}


def analyse(prices, n_sim=N_SIM, seed=20261215):
    rng = np.random.default_rng(seed)
    sig, ret, start, end, bad = build(prices)
    split = end - pd.DateOffset(years=LATE_YEARS)
    res = {k: {str(h): evaluate(sig[k], ret[h], split, rng, n_sim) for h in HORIZONS} for k in LABELS}
    return {"start": str(start.date()), "end": str(end.date()), "split": str(split.date()),
            "stocks": len(prices), "bad_bars": bad, "cost": COST, "n_sim": n_sim,
            "results": res, "verdict": verdict(res["🔥最強"][str(MAIN_H)])}


def to_markdown(o: dict) -> str:
    L = ["# サインの検証結果", "",
         f"期間 {o['start']}〜{o['end']} / {o['stocks']}銘柄 / 往復コスト{o['cost']}% / 無作為{o['n_sim']}回", "",
         f"**判定（🔥最強・20日後）: {'有効の可能性あり' if o['verdict']['pass'] else '有効とは言えない'}**", ""]
    L += [f"- {'○' if v else '×'} {k}" for k, v in o["verdict"]["checks"].items()]
    L += ["", "| サイン | 保有 | 件数 | 日数 | 勝率 | 全銘柄の勝率 | 平均との差 | 95%区間 | 無作為で同じ以上になる確率 | 前半 | 後半 |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    f = lambda x: "—" if x is None else f"{x:+.2f}%"  # noqa: E731
    for k, hs in o["results"].items():
        for h, r in hs.items():
            if r["n"]:
                L.append(f"| {k} | {h}日 | {r['n']} | {r['days']} | {r['win_rate']:.1f}% | {r['bench_win_rate']:.1f}% | "
                         f"{f(r['mean_excess'])} | {f(r['ci95'][0])}〜{f(r['ci95'][1])} | {r['p_random'] * 100:.1f}% | "
                         f"{f(r['early']['mean_excess'])} | {f(r['late']['mean_excess'])} |")
    L += ["", "「平均との差」は、同じ日の全銘柄平均と往復コストを引いた値。",
          "現在の225銘柄で過去を調べているため、途中で除外された会社は含まれない。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(os.path.dirname(here), "tickers.txt")) as fh:
        tickers = [x.strip() for x in fh if x.strip()]
    prices = load(tickers)
    print(f"取得 {len(prices)}/{len(tickers)} 銘柄。不足: {[t for t in tickers if t not in prices]}")
    if len(prices) < len(tickers) * 0.9:
        sys.exit("取得できた銘柄が9割未満のため中止")
    out = analyse(prices)
    with open(os.path.join(here, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    md = to_markdown(out)
    with open(os.path.join(here, "result.md"), "w", encoding="utf-8") as fh:
        fh.write(md)
    print(md)
