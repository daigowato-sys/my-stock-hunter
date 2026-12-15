"""逆張り条件と安全スコアの有効性を検証する。

合格ライン（結果を見る前に決めたもの。後から変えないこと）
A. 逆張り（RSI35以下、またはボリンジャーバンド-2σ以下に入った最初の日）: 20日後、過去10年
   1. 同じ日の全銘柄平均 + 往復コストを上回る
   2. 同じ日に同じ数だけ無作為に選んだ場合の上位5%に入る
   3. 前半7年・後半3年の両方でプラス
B. 安全スコア75点以上: 毎月最初の営業日に判定し60日後、財務データが取れる期間だけ
   1. 同じ日の全銘柄平均 + 往復コストを上回る
   2. 銘柄とスコアの組み合わせを無作為に入れ替えた場合の上位5%に入る
   3. 期間の前半・後半の両方でプラス
それぞれ3つとも満たしたときだけ「有効の可能性あり」とする。

安全スコアの近似: 決算期末から90日後に財務データが使えるとみなす。時価総額は
(分割調整後の株価 × 現在の株数)。配当利回りは過去1年の配当の実績。
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import yfinance as yf

import run_backtest as b
from indicators import bb_lower_touch, drop_incomplete_bar, rsi_wilder

HORIZONS = [5, 20, 60]
LAG_DAYS, MAX_AGE_DAYS = 90, 90 + 400
SAFE_H = 60
HIGH = 75


def load(tickers):
    out = {}
    for _ in range(3):
        rest = [t for t in tickers if t not in out]
        for i in range(0, len(rest), 45):
            part = rest[i:i + 45]
            data = yf.download(part, period="11y", group_by="ticker", auto_adjust=False,
                               actions=True, threads=True, progress=False)
            for t in part:
                if data is not None and t in data.columns.get_level_values(0):
                    df = drop_incomplete_bar(data[t].dropna(subset=["Open", "Close", "Adj Close"]), t)
                    df = df[(df["Open"] > 0) & (df["Close"] > 0)]
                    if len(df) > b.WARMUP + max(HORIZONS):
                        k = df["Adj Close"] / df["Close"]
                        out[t] = pd.DataFrame({"Open": df["Open"] * k, "Close": df["Adj Close"],
                                               "Raw": df["Close"], "Div": df["Dividends"].fillna(0)})
            time.sleep(2)
        if len(out) == len(tickers):
            break
        time.sleep(20)
    return out


def pick(df, names):
    for n in names:
        if n in df.index:
            return df.loc[n]
    return None


def fetch_fund(t):
    for attempt in range(3):
        try:
            tk = yf.Ticker(t)
            inc, bal, shares = tk.income_stmt, tk.balance_sheet, tk.fast_info.get("shares")
            ni = pick(inc, ["Net Income Common Stockholders", "Net Income"])
            eq = pick(bal, ["Stockholders Equity", "Common Stock Equity"])
            ta = pick(bal, ["Total Assets"])
            if ni is not None and eq is not None and ta is not None and shares:
                f = pd.DataFrame({"ni": ni, "eq": eq, "ta": ta}).astype(float).dropna()
                f.index = pd.to_datetime(f.index)
                if len(f):
                    return t, f.sort_index(), float(shares)
        except Exception as e:
            print(f"  {t}: {type(e).__name__}")
        time.sleep(5 * (attempt + 1))
    return t, None, None


def returns_table(prices):
    ret = {h: {} for h in HORIZONS}
    sig = {"逆張り条件": {}, "RSI35以下": {}, "-2σ以下": {}}
    for t, df in prices.items():
        close, open_ = df["Close"], df["Open"]
        usable = pd.Series(np.arange(len(df)) >= b.WARMUP, index=df.index)
        rsi, bb = rsi_wilder(close) <= 35, bb_lower_touch(close)
        for k, s in {"逆張り条件": rsi | bb, "RSI35以下": rsi, "-2σ以下": bb}.items():
            sig[k][t] = s & ~s.shift(1, fill_value=False) & usable   # 条件に入った最初の日だけ
        bad = (close.pct_change().abs() > b.MAX_DAILY_MOVE) | ((open_ / close.shift(1) - 1).abs() > b.MAX_DAILY_MOVE)
        nbad = bad.cumsum()
        for h in HORIZONS:
            r = (close.shift(-h) / open_.shift(-1) - 1) * 100
            r[(nbad.shift(-h) - nbad) > 0] = np.nan
            r[~usable] = np.nan
            ret[h][t] = r
    sig = {k: pd.DataFrame(v).sort_index() == True for k, v in sig.items()}  # noqa: E712
    return sig, {h: pd.DataFrame(v).sort_index() for h, v in ret.items()}


def score_table(prices, funds, index):
    """毎月最初の営業日の安全スコア（日付×銘柄）。計算できないところは NaN"""
    s = pd.Series(index, index=index)
    days = s.groupby(index.strftime("%Y-%m")).first()
    out = pd.DataFrame(np.nan, index=pd.DatetimeIndex(days.values), columns=list(prices))
    for t, (f, shares) in funds.items():
        df = prices[t]
        div12 = df["Div"].rolling("365D").sum()
        for d in out.index:
            if d not in df.index:
                continue
            avail = f[f.index + pd.Timedelta(days=LAG_DAYS) <= d]
            if avail.empty or (d - avail.index[-1]).days > MAX_AGE_DAYS:
                continue
            x, price = avail.iloc[-1], df.at[d, "Raw"]
            cap = price * shares
            per = cap / x["ni"] if x["ni"] > 0 else np.inf
            pbr = cap / x["eq"] if x["eq"] > 0 else np.inf
            out.at[d, t] = 25 * sum([per < 15, pbr < 1.2, x["eq"] / x["ta"] > 0.4, div12.at[d] / price > 0.03])
    return out[out.notna().sum(axis=1) >= 100]


def evaluate_safety(score, ret, rng, n_sim):
    S = score.to_numpy()
    R = ret.reindex(index=score.index, columns=score.columns).to_numpy()
    R = np.where(np.isnan(S), np.nan, R)
    ok = (~np.isnan(R)).sum(axis=1) >= 100
    S, R, idx = S[ok], R[ok], score.index[ok]
    ex = R - np.nanmean(R, axis=1, keepdims=True) - b.COST
    valid = ~np.isnan(ex)
    hi = (S >= HIGH) & valid
    mean = ex[hi].mean()
    mid = idx[len(idx) // 2]
    early = np.broadcast_to((idx < mid)[:, None], hi.shape)
    ex0 = np.where(valid, ex, 0.0)
    H = (S >= HIGH)
    sim = np.empty(n_sim)
    for i in range(n_sim):   # スコアの履歴ごと銘柄を入れ替える（同じ銘柄が続けて選ばれる影響を残す）
        h = H[:, rng.permutation(H.shape[1])] & valid
        sim[i] = ex0[h].sum() / max(h.sum(), 1)
    vals = lambda m: float(ex[m].mean()) if m.any() else None  # noqa: E731
    groups = {str(g): {"n": int(((S == g) & valid).sum()), "mean_excess": vals((S == g) & valid),
                       "big_loss": float((R[(S == g) & valid] <= -10).mean() * 100) if ((S == g) & valid).any() else None}
              for g in (0, 25, 50, 75, 100)}
    return {"start": str(idx[0].date()), "end": str(idx[-1].date()), "months": len(idx), "n": int(hi.sum()),
            "stocks_high": int(hi.any(axis=0).sum()), "stocks": int(valid.any(axis=0).sum()),
            "win_rate": float((R[hi] - b.COST > 0).mean() * 100), "bench_win_rate": float((R[valid] - b.COST > 0).mean() * 100),
            "mean_excess": float(mean), "random_top5": float(np.percentile(sim, 95)),
            "p_random": float((np.sum(sim >= mean) + 1) / (n_sim + 1)),
            "early": {"mean_excess": vals(hi & early)}, "late": {"mean_excess": vals(hi & ~early)},
            "big_loss_high": float((R[hi] <= -10).mean() * 100), "big_loss_all": float((R[valid] <= -10).mean() * 100),
            "groups": groups}


def analyse(prices, funds, n_sim=b.N_SIM, seed=20261215):
    rng = np.random.default_rng(seed)
    sig, ret = returns_table(prices)
    end = ret[20].index[-1]
    start, split = end - pd.DateOffset(years=b.YEARS), end - pd.DateOffset(years=b.LATE_YEARS)
    cut = lambda x: x[x.index >= start]  # noqa: E731
    A = {k: {str(h): b.evaluate(cut(v), cut(ret[h]), split, rng, n_sim) for h in HORIZONS} for k, v in sig.items()}
    out = {"start": str(start.date()), "end": str(end.date()), "stocks": len(prices), "cost": b.COST,
           "contrarian": A, "contrarian_verdict": b.verdict(A["逆張り条件"]["20"])}
    if funds:
        score = score_table(prices, funds, ret[20].index)
        out["funds"] = len(funds)
        out["safety"] = {str(h): evaluate_safety(score, ret[h], rng, n_sim) for h in (20, 60)}
        out["safety_verdict"] = b.verdict(out["safety"][str(SAFE_H)])
    return out


def to_markdown(o):
    f = lambda x: "—" if x is None else f"{x:+.2f}%"  # noqa: E731
    word = lambda v: "有効の可能性あり" if v["pass"] else "有効とは言えない"  # noqa: E731
    L = ["# 逆張りと安全スコアの検証結果", "", f"## A. 逆張り（{o['start']}〜{o['end']} / {o['stocks']}銘柄）", "",
         f"**判定（逆張り条件・20日後）: {word(o['contrarian_verdict'])}**", ""]
    L += [f"- {'○' if v else '×'} {k}" for k, v in o["contrarian_verdict"]["checks"].items()]
    L += ["", "| 条件 | 保有 | 件数 | 日数 | 勝率 | 全銘柄の勝率 | 平均との差 | 95%区間 | 無作為で同じ以上の確率 | 前半 | 後半 |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for k, hs in o["contrarian"].items():
        for h, r in hs.items():
            L.append(f"| {k} | {h}日 | {r['n']} | {r['days']} | {r['win_rate']:.1f}% | {r['bench_win_rate']:.1f}% | {f(r['mean_excess'])} | "
                     f"{f(r['ci95'][0])}〜{f(r['ci95'][1])} | {r['p_random']*100:.1f}% | {f(r['early']['mean_excess'])} | {f(r['late']['mean_excess'])} |")
    if "safety" in o:
        s = o["safety"][str(SAFE_H)]
        L += ["", f"## B. 安全スコア（{s['start']}〜{s['end']} / {s['months']}か月 / {s['stocks']}銘柄）", "",
              f"**判定（{HIGH}点以上・{SAFE_H}日後）: {word(o['safety_verdict'])}**", ""]
        L += [f"- {'○' if v else '×'} {k}" for k, v in o["safety_verdict"]["checks"].items()]
        for h, r in o["safety"].items():
            L += ["", f"### {h}日後", "", f"{HIGH}点以上: {r['n']}件（{r['stocks_high']}銘柄） / 勝率 {r['win_rate']:.1f}%（全体 {r['bench_win_rate']:.1f}%） / "
                  f"平均との差 {f(r['mean_excess'])} / 無作為で同じ以上の確率 {r['p_random']*100:.1f}% / 前半 {f(r['early']['mean_excess'])}・後半 {f(r['late']['mean_excess'])} / "
                  f"10%以上の下落 {r['big_loss_high']:.1f}%（全体 {r['big_loss_all']:.1f}%）", "",
                  "| 点数 | 件数 | 平均との差 | 10%以上下がった割合 |", "|---|---|---|---|"]
            L += [f"| {g} | {x['n']} | {f(x['mean_excess'])} | {'—' if x['big_loss'] is None else format(x['big_loss'], '.1f') + '%'} |" for g, x in r["groups"].items()]
    else:
        L += ["", "## B. 安全スコア", "", "財務データが足りず、検証できなかった。"]
    L += ["", "「平均との差」は同じ日の全銘柄平均と往復コストを引いた値。現在の225銘柄で調べており、除外された会社は含まない。"]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(os.path.dirname(here), "tickers.txt")) as fh:
        tickers = [x.strip() for x in fh if x.strip()]
    prices = load(tickers)
    print(f"株価 {len(prices)}/{len(tickers)} 銘柄")
    if len(prices) < len(tickers) * 0.9:
        sys.exit("取得できた銘柄が9割未満のため中止")
    with ThreadPoolExecutor(max_workers=3) as ex:
        funds = {t: (f, s) for t, f, s in ex.map(fetch_fund, prices) if f is not None}
    print(f"財務 {len(funds)}/{len(prices)} 銘柄 / 決算期の数 {pd.Series([len(v[0]) for v in funds.values()]).value_counts().to_dict()}")
    if len(funds) < len(prices) * 0.8:
        funds = {}
    out = analyse(prices, funds)
    with open(os.path.join(here, "result2.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    md = to_markdown(out)
    with open(os.path.join(here, "result2.md"), "w", encoding="utf-8") as fh:
        fh.write(md)
    print(md)
