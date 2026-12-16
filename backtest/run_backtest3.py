"""株の入門書にある「買い場・売り場」の型を、過去10年で検証する。

条件と合格ライン（結果を見る前に決めたもの。後から変えないこと）
A. 週足GC（本の型）: 13週線が26週線を上に抜け、26週線が横ばい以上（4週前と比べて-1%以上）。60日後
B. 横ばい抜け: 直前120日の終値の値幅が25%以内で、その最高値を終値で初めて上回った日。60日後
C. 横ばい抜け＋出来高: Bのうち、出来高が直前20日平均の2倍以上。60日後
D. 陰の陰はらみ（上昇のきざし）: 25日線より下で大陰線、翌日の陰線の胴が前日の胴の中に収まる。5日後
E. 陽の陽はらみ（下落のサイン）: 25日線より上で大陽線、翌日の陽線の胴が前日の胴の中に収まる。5日後
   Eは「下がれば当たり」なので、値動きの符号を逆にして評価する。
大陰線・大陽線 = 胴の長さが、直前20日の平均の2倍以上。

それぞれ次の3つをすべて満たしたときだけ「有効の可能性あり」とする。
  1. 同じ日の全銘柄平均 + 往復コストを上回る
  2. 同じ日に同じ数だけ無作為に選んだ場合の上位1%に入る（5つ同時に試すので、5%を5で割った）
  3. 前半7年・後半3年の両方でプラス
"""
import json
import os
import sys

import numpy as np
import pandas as pd

import run_backtest as b
from indicators import golden_cross

HORIZONS = [5, 20, 60, 120]
P_LINE = 0.05 / 5
MAIN = {"A. 週足GC（本の型）": 60, "B. 横ばい抜け": 60, "C. 横ばい抜け＋出来高": 60,
        "D. 陰の陰はらみ（上昇）": 5, "E. 陽の陽はらみ（下落）": 5}
REF = ["参考: 週足GC（26週線の向きを見ない）"]
BEAR = {"E. 陽の陽はらみ（下落）"}


def signals(df: pd.DataFrame) -> dict:
    o, c, v = df["Open"], df["Close"], df["Volume"]
    # 週足。サインの日付は、その週の最後の営業日
    week = df.index.to_period("W-FRI")
    last = pd.Series(df.index, index=df.index).groupby(week).last()
    w = pd.Series(c.groupby(week).last().to_numpy(), index=pd.DatetimeIndex(last.to_numpy()))
    ma26 = w.rolling(26).mean()
    gc = golden_cross(w, 13, 26)
    flat = ma26 / ma26.shift(4) - 1 >= -0.01
    daily = lambda s: s.reindex(df.index, fill_value=False).astype(bool)  # noqa: E731

    hi, lo = c.shift(1).rolling(120).max(), c.shift(1).rolling(120).min()
    box = (hi / lo - 1 <= 0.25) & (c > hi)
    surge = v >= 2 * v.shift(1).rolling(20).mean()

    body = (c - o).abs()
    big = (body >= 2 * body.shift(1).rolling(20).mean()).shift(1, fill_value=False)   # 前日が大きな胴
    top, bot = np.maximum(o, c), np.minimum(o, c)
    inside = (top <= top.shift(1)) & (bot >= bot.shift(1))
    ma25 = c.rolling(25).mean()
    down, up = c < o, c > o
    p = lambda s: s.shift(1, fill_value=False)  # noqa: E731
    return {
        "A. 週足GC（本の型）": daily(gc & flat), REF[0]: daily(gc),
        "B. 横ばい抜け": box, "C. 横ばい抜け＋出来高": box & surge,
        "D. 陰の陰はらみ（上昇）": big & p(down) & down & inside & (c < ma25),
        "E. 陽の陽はらみ（下落）": big & p(up) & up & inside & (c > ma25),
    }


def build(prices):
    sig, ret = {k: {} for k in [*MAIN, *REF]}, {h: {} for h in HORIZONS}
    for t, df in prices.items():
        c, o = df["Close"], df["Open"]
        usable = pd.Series(np.arange(len(df)) >= b.WARMUP, index=df.index)
        for k, s in signals(df).items():
            sig[k][t] = s & usable
        bad = (c.pct_change().abs() > b.MAX_DAILY_MOVE) | ((o / c.shift(1) - 1).abs() > b.MAX_DAILY_MOVE)
        nbad = bad.cumsum()
        for h in HORIZONS:
            r = (c.shift(-h) / o.shift(-1) - 1) * 100
            r[((nbad.shift(-h) - nbad) > 0) | ~usable] = np.nan
            ret[h][t] = r
    sig = {k: pd.DataFrame(v).sort_index() == True for k, v in sig.items()}  # noqa: E712
    ret = {h: pd.DataFrame(v).sort_index() for h, v in ret.items()}
    start = ret[5].index[-1] - pd.DateOffset(years=b.YEARS)
    return {k: v[v.index >= start] for k, v in sig.items()}, {h: v[v.index >= start] for h, v in ret.items()}


def verdict(r):
    c = {"1. 平均との差がプラス": r["n"] > 0 and r["mean_excess"] > 0,
         "2. 無作為の上位1%": r["n"] > 0 and r["p_random"] <= P_LINE,
         "3. 前半・後半ともプラス": r["n"] > 0 and (r["early"]["mean_excess"] or -1) > 0 and (r["late"]["mean_excess"] or -1) > 0}
    return {"checks": {k: bool(x) for k, x in c.items()}, "pass": bool(all(c.values()))}


def analyse(prices, n_sim=b.N_SIM, seed=20261217):
    rng = np.random.default_rng(seed)
    sig, ret = build(prices)
    idx = ret[5].index
    split = idx[-1] - pd.DateOffset(years=b.LATE_YEARS)
    res = {k: {str(h): b.evaluate(s, -ret[h] if k in BEAR else ret[h], split, rng, n_sim) for h in HORIZONS}
           for k, s in sig.items()}
    return {"start": str(idx[0].date()), "end": str(idx[-1].date()), "stocks": len(prices), "cost": b.COST, "n_sim": n_sim,
            "results": res, "verdict": {k: verdict(res[k][str(h)]) for k, h in MAIN.items()}}


def to_markdown(o):
    f = lambda x: "—" if x is None else f"{x:+.2f}%"  # noqa: E731
    L = ["# 入門書の型の検証結果", "", f"期間 {o['start']}〜{o['end']} / {o['stocks']}銘柄 / 往復コスト{o['cost']}% / 無作為{o['n_sim']}回", "",
         "| 型 | 判定に使う日数 | 判定 | 1. 平均超え | 2. 無作為の上位1% | 3. 前半・後半とも |", "|---|---|---|---|---|---|"]
    for k, v in o["verdict"].items():
        L.append(f"| {k} | {MAIN[k]}日 | {'有効の可能性あり' if v['pass'] else '有効とは言えない'} | "
                 + " | ".join("○" if x else "×" for x in v["checks"].values()) + " |")
    L += ["", "| 型 | 保有 | 件数 | 日数 | 当たり | 全銘柄なら | 平均との差 | 95%区間 | 無作為で同じ以上の確率 | 前半 | 後半 |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for k, hs in o["results"].items():
        for h, r in hs.items():
            if r["n"]:
                L.append(f"| {k} | {h}日 | {r['n']} | {r['days']} | {r['win_rate']:.1f}% | {r['bench_win_rate']:.1f}% | {f(r['mean_excess'])} | "
                         f"{f(r['ci95'][0])}〜{f(r['ci95'][1])} | {r['p_random'] * 100:.1f}% | {f(r['early']['mean_excess'])} | {f(r['late']['mean_excess'])} |")
    L += ["", "「平均との差」は、同じ日の全銘柄平均と往復コストを引いた値。Eは下がれば当たりとして符号を逆にした。",
          "現在の225銘柄で過去を調べているため、途中で除外された会社は含まれない。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(os.path.dirname(here), "tickers.txt")) as fh:
        tickers = [x.strip() for x in fh if x.strip()]
    prices = b.load(tickers)
    print(f"取得 {len(prices)}/{len(tickers)} 銘柄")
    if len(prices) < len(tickers) * 0.9:
        sys.exit("取得できた銘柄が9割未満のため中止")
    out = analyse(prices)
    with open(os.path.join(here, "result3.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    md = to_markdown(out)
    with open(os.path.join(here, "result3.md"), "w", encoding="utf-8") as fh:
        fh.write(md)
    print(md)
