import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

from indicators import calc_signals, drop_incomplete_bar, golden_cross, signal_label
from manual import show_manual
from research import show_research
from value_map import show_sector_map

# --- 1. ページ基本設定 ---
st.set_page_config(page_title="極・投資AI司令室(フル機能版)", layout="wide")


# --- 2. 共通ヘルパー ---
def to_num(x):
    """yfinance の値を数値に。None・文字列・NaN は None にする"""
    try:
        v = float(x)
        return v if np.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def fmt(x, digits=1, suffix=""):
    return "—" if x is None or pd.isna(x) else f"{x:.{digits}f}{suffix}"


# 色の決まり: 赤=上昇・利益、緑=下落・損失（日本の証券会社と同じ）
UP_COLOR, DOWN_COLOR = "#d73027", "#1a9850"


def updown_gradient(styler, col: str):
    """0を境に、プラスを赤・マイナスを緑にする"""
    limit = styler.data[col].abs().max()
    limit = limit if limit > 0 else 1
    return styler.background_gradient(subset=[col], cmap="RdYlGn_r", vmin=-limit, vmax=limit)


def news_title(n):
    """新旧どちらの yfinance ニュース形式にも対応"""
    if not isinstance(n, dict):
        return ""
    return n.get("title") or (n.get("content") or {}).get("title") or ""


# --- 3. ニュース感情分析エンジン ---
def analyze_sentiment_free(news_list):
    titles = [t for t in (news_title(n) for n in (news_list or [])[:5]) if t]
    if not titles:
        return "【判定：中立 😐】\n有効なニュースはありません。"
    pos_words = ["増益", "上方修正", "最高益", "提携", "買収", "拡大", "好調", "反発", "期待", "上昇", "buy", "growth"]
    neg_words = ["減益", "下方修正", "赤字", "不祥事", "懸念", "失速", "続落", "売り", "下落", "risk", "sell"]
    score = 0
    for title in titles:
        t_l = title.lower()
        score += sum(w in t_l for w in pos_words) - sum(w in t_l for w in neg_words)
    judgment = "【判定：ポジティブ 📈】" if score > 0 else "【判定：ネガティブ 📉】" if score < 0 else "【判定：中立 😐】"
    return f"{judgment}\n\n対象ニュース:\n" + "\n".join(f"・{t}" for t in titles)


# --- 4. データ取得（キャッシュ付き） ---
# 成功したデータだけを銘柄ごとに保存する。失敗した銘柄は次のスキャンで自動的に取り直す。
PRICE_TTL = 60 * 30        # 株価: 30分
FUND_TTL = 60 * 60 * 24    # 財務: 1日


@st.cache_resource
def data_store() -> dict:
    return {}


def get_fresh(key, ttl):
    hit = data_store().get(key)
    return hit[1] if hit and time.time() - hit[0] < ttl else None


def prices_for(data: pd.DataFrame, ticker: str) -> pd.DataFrame:
    if data is None or data.empty:
        return pd.DataFrame()
    if isinstance(data.columns, pd.MultiIndex):
        if ticker not in data.columns.get_level_values(0):
            return pd.DataFrame()
        return data[ticker].dropna(how="all")
    return data.dropna(how="all")


def load_prices(tickers: list) -> dict:
    """株価をまとめて取得する。戻り値は {銘柄コード: 株価}（失敗した銘柄は含まない）"""
    missing = [t for t in tickers if get_fresh(("price", t), PRICE_TTL) is None]
    if missing:
        data = yf.download(missing, period="100d", group_by="ticker",
                           auto_adjust=True, threads=True, progress=False)
        for t in missing:
            df = prices_for(data, t)
            if not df.empty:
                # 未確定の当日足は「取得した時点」で取り除いてから保存する
                data_store()[("price", t)] = (time.time(), drop_incomplete_bar(df, t))
    found = {t: get_fresh(("price", t), PRICE_TTL) for t in tickers}
    return {t: df for t, df in found.items() if df is not None}


def fetch_fundamentals(ticker: str) -> dict:
    t = yf.Ticker(ticker)
    info = t.info or {}
    if not (info.get("shortName") or info.get("currentPrice") or info.get("regularMarketPrice")):
        raise ValueError("Yahooから空の応答")

    # 配当利回りは「年間配当 ÷ 株価」で自前計算する。
    # dividendYield は yfinance のバージョンによって 0.025 / 2.5 と表記が変わるため使わない。
    price = to_num(info.get("currentPrice") or info.get("regularMarketPrice"))
    rate = to_num(info.get("dividendRate"))
    if rate is not None and price:
        div = rate / price * 100
    else:
        trailing = to_num(info.get("trailingAnnualDividendYield"))  # 小数表記 (0.025)
        div = trailing * 100 if trailing is not None else 0.0

    equity, complete = None, True
    try:
        bal = t.balance_sheet
        complete = not bal.empty
        equity = float(bal.loc["Stockholders Equity"].iloc[0] / bal.loc["Total Assets"].iloc[0] * 100)
    except KeyError:
        pass  # 金融機関など、項目名が違う企業は自己資本比率なし扱い
    except Exception:
        complete = False  # 一時的な失敗。保存せず次回取り直す

    try:
        news = t.news or []
    except Exception:
        news = []

    return {
        "name": info.get("shortName") or ticker,
        "sector": info.get("sector") or "未分類",
        "summary": (info.get("longBusinessSummary") or "")[:200],
        "per": to_num(info.get("trailingPE")),   # 赤字企業は None
        "pbr": to_num(info.get("priceToBook")),
        "div": div,
        "equity": equity,
        "news": news,
        "complete": complete,
    }


def load_all_fundamentals(tickers: list):
    """財務データを並列取得。失敗した銘柄は errors に記録"""
    results, errors, missing = {}, {}, []
    for t in tickers:
        hit = get_fresh(("fund", t), FUND_TTL)
        if hit is None:
            missing.append(t)
        else:
            results[t] = hit
    with ThreadPoolExecutor(max_workers=4) as ex:
        futures = {ex.submit(fetch_fundamentals, t): t for t in missing}
        for fut in as_completed(futures):
            t = futures[fut]
            try:
                results[t] = fut.result()
                if results[t]["complete"]:
                    data_store()[("fund", t)] = (time.time(), results[t])
            except Exception as e:
                errors[t] = f"財務データ取得失敗。サインのみ表示 ({e})"
    return results, errors


# 財務データが取れなかった銘柄用（サインだけは表示する）
NO_FUND = {"sector": "未分類", "summary": "", "per": None, "pbr": None, "div": np.nan, "equity": None, "news": []}


def safety_score(f: dict) -> int:
    conds = [
        f["per"] is not None and 0 < f["per"] < 15,
        f["pbr"] is not None and 0 < f["pbr"] < 1.2,
        f["equity"] is not None and f["equity"] > 40,
        f["div"] > 3,
    ]
    return 25 * sum(conds)


def run_scan(tickers: list) -> dict:
    errors = {}

    prices = load_prices(tickers)
    sigs = {}
    for t in tickers:
        try:
            s = calc_signals(prices.get(t, pd.DataFrame()), t)
            if s is None:
                errors[t] = "価格データ不足（上場直後・コード誤りなど）"
            else:
                sigs[t] = s
        except Exception as e:
            errors[t] = f"指標計算エラー ({e})"

    funds, fund_errors = load_all_fundamentals(list(sigs))
    errors.update(fund_errors)

    rows = []
    for t, s in sigs.items():
        has_fund = t in funds
        f = funds[t] if has_fund else {**NO_FUND, "name": t}
        rows.append({
            "コード": t, "企業名": f["name"], "業種": f["sector"],
            "判定": signal_label(s), "価格": round(s["price"], 1), "騰落率(%)": round(s["change_pct"], 2),
            "配当(%)": round(f["div"], 2), "安全スコア": float(safety_score(f)) if has_fund else np.nan, "RSI": round(s["rsi"], 1),
            "出来高(倍)": round(s["vol_ratio"], 2),
            "GC": s["gc"], "MACD": s["macd_buy"], "BB": s["bb_low"],
            "ニュース": f["news"], "概要": f["summary"], "PER": f["per"], "PBR": f["pbr"], "自己資本": f["equity"],
        })

    dates = [s["date"] for s in sigs.values()]
    return {
        "df": pd.DataFrame(rows),
        "errors": errors,
        "bar_date": max(dates).strftime("%Y-%m-%d") if dates else "—",
        "scanned_at": datetime.now().strftime("%H:%M"),
    }


# --- 5. サイドバー ---
st.sidebar.title("🛠️ 分析設定")
map_color = st.sidebar.radio("ヒートマップの色分け", ["値動き（騰落率）", "健全性（安全スコア）"])
mode = st.sidebar.radio("スキャン戦略", ["勢い重視（順張り）", "底値狙い（逆張り）"])
st.sidebar.subheader("🏥 財務フィルター (NISA向)")
min_safety = st.sidebar.slider("最小安全スコア", 0, 100, 0, step=25)
min_dividend = st.sidebar.slider("最小配当利回り(%)", 0.0, 7.0, 0.0)
st.sidebar.divider()
if st.sidebar.button("🔄 キャッシュを消して最新データを取り直す"):
    st.cache_data.clear()
    data_store().clear()
    st.session_state.pop("scan", None)
    st.sidebar.success("キャッシュを消去しました。もう一度スキャンしてください。")

# --- 6. タブ構成 ---
tab1, tab2, tab3, tab5, tab4 = st.tabs(["🔍 多角スキャナー & ヒートマップ", "📊 過去検証", "💰 ポートフォリオ", "🏢 企業研究", "📖 使い方"])

# --- 7. タブ1: スキャナー & ヒートマップ ---
with tab1:
    try:
        with open("tickers.txt", "r") as f:
            target_stocks = [line.strip() for line in f if line.strip()]
    except FileNotFoundError:
        st.error("tickers.txt が見つかりません。")
        target_stocks = []

    if st.button("全銘柄・多角スキャン開始！", disabled=not target_stocks):
        with st.spinner(f"{len(target_stocks)}銘柄のテクニカル・財務を解析中...（初回は数分かかります）"):
            # 結果を session_state に保存 → スライダー等を動かしても消えない
            st.session_state["scan"] = run_scan(target_stocks)

    scan = st.session_state.get("scan")
    if not scan:
        st.caption("はじめての方は、上の「📖 使い方」タブをご覧ください。")
    if scan:
        df_res = scan["df"]
        st.caption(f"判定に使った足: {scan['bar_date']}（確定足）／ スキャン実行: {scan['scanned_at']}"
                   f"／ 取得成功 {len(df_res)}銘柄")
        if scan["errors"]:
            with st.expander(f"⚠️ {len(scan['errors'])}銘柄で取得・計算に失敗（もう一度スキャンすると、失敗した分だけ取り直します）"):
                st.write(pd.Series(scan["errors"], name="理由"))

        if not df_res.empty:
            # ヒートマップ（フィルター前の全銘柄）
            is_change = map_color == "値動き（騰落率）"
            color_col = "騰落率(%)" if is_change else "安全スコア"
            # 財務データがない銘柄は、安全スコアの色分けからは除く
            df_map = df_res.dropna(subset=[color_col])
            if not df_map.empty:
                fig = px.treemap(
                    df_map, path=["業種", "企業名"], values=np.abs(df_map["騰落率(%)"]) + 1, color=color_col,
                    color_continuous_scale="RdYlGn_r" if is_change else "Greens",
                    color_continuous_midpoint=0 if is_change else None,
                )
                st.plotly_chart(fig, use_container_width=True)

            with st.expander("🗺️ 割安マップ（同じ業種の中でPER・PBR・ROEを比べる）"):
                show_sector_map(df_res)

            # 絞り込み（保存済みの結果に対して行うので再取得は発生しない）
            results = df_res[(df_res["安全スコア"].fillna(0) >= min_safety) & (df_res["配当(%)"].fillna(0) >= min_dividend)]
            if mode == "勢い重視（順張り）":
                results = results[(results["騰落率(%)"] >= 3.0) | (results["判定"] != "")]
            else:
                results = results[(results["RSI"] <= 35) | results["BB"]]
            results = results.copy()

            if not results.empty:
                results["rank"] = results["判定"].apply(lambda x: 1 if "◎" in x else (2 if "★" in x else 3))
                results = results.sort_values(["rank", "騰落率(%)"], ascending=[True, False])

                st.success(f"{len(results)} 件の注目銘柄を検出")
                st.dataframe(
                    results.drop(columns=["概要", "ニュース", "rank", "業種", "GC", "MACD", "BB"])
                    .style.pipe(updown_gradient, "騰落率(%)")
                    .background_gradient(subset=["安全スコア"], cmap="Greens", vmin=0, vmax=100)
                    .format({"価格": "{:,.1f}", "騰落率(%)": "{:.2f}", "RSI": "{:.1f}", "出来高(倍)": lambda v: fmt(v, 2),
                             "配当(%)": lambda v: fmt(v, 2), "安全スコア": lambda v: fmt(v, 0), "PER": lambda v: fmt(v), "PBR": lambda v: fmt(v, 2), "自己資本": lambda v: fmt(v, suffix="%")}),
                    use_container_width=True,
                )

                for _, row in results[results["判定"] != ""].iterrows():
                    with st.expander(f"【{row['判定']}】 {row['企業名']} ({row['コード']})"):
                        c1, c2 = st.columns(2)
                        with c1:
                            st.write(f"**財務診断:** PER:{fmt(row['PER'])} / 自己資本:{fmt(row['自己資本'], suffix='%')}"
                                     f" / スコア:{fmt(row['安全スコア'], 0)}点\n\n**概要:** {row['概要']}...")
                        with c2:
                            st.info(analyze_sentiment_free(row["ニュース"]))
            else:
                st.warning("条件に合う銘柄は見つかりませんでした。")

# --- 8. タブ2: バックテスト ---
with tab2:
    st.title("📊 過去検証（あの時買えばよかった！）")
    c1, c2, c3 = st.columns(3)
    sel_t = c1.text_input("検証したい銘柄コード", value="6758.T").strip()
    hold = c2.slider("保有日数", 1, 20, 3)
    cost = c3.number_input("往復コスト(%)（手数料＋スリッページ）", 0.0, 2.0, 0.2, 0.05)

    if st.button("過去の勝率を検証！"):
        df_b = yf.Ticker(sel_t).history(period="2y")
        if len(df_b) <= 50:
            st.session_state.pop("bt", None)
            st.error("データが足りません。銘柄コードを確認してください（日本株は末尾に .T）。")
        else:
            close = df_b["Close"]
            gc = golden_cross(close)
            # GCはその日の終値で確定 → 現実的に買えるのは「翌日の始値」
            entry = df_b["Open"].shift(-1)
            exit_ = close.shift(-hold)
            ret = (exit_ / entry - 1) * 100 - cost
            st.session_state["bt"] = {
                "ticker": sel_t, "hold": hold, "cost": cost, "df": df_b, "gc": gc,
                "trades": ret[gc].dropna(), "base": ret.dropna(),
            }

    bt = st.session_state.get("bt")
    if bt:
        trades, base = bt["trades"], bt["base"]
        st.caption(f"{bt['ticker']}／翌日始値で買い、{bt['hold']}日後の終値で売り／往復コスト{bt['cost']}%差し引き")
        c1, c2, c3 = st.columns(3)
        c1.metric("★GC発生回数（2年）", f"{int(bt['gc'].sum())}回")
        if len(trades):
            win = (trades > 0).mean() * 100
            base_win = (base > 0).mean() * 100
            c2.metric("GC後の勝率", f"{win:.1f}%", f"{win - base_win:+.1f}pt（いつ買っても比）", delta_color="inverse")
            c3.metric("GC後の平均損益", f"{trades.mean():.2f}%", f"{trades.mean() - base.mean():+.2f}%（いつ買っても比）",
                      delta_color="inverse")  # inverse = プラスを赤で表示
            st.caption(f"比較基準「いつ買っても」＝同じ2年間の毎営業日に同じルールで買った場合"
                       f"（勝率 {base_win:.1f}%・平均 {base.mean():.2f}%）。これを上回って初めてGCに意味があります。")
            if len(trades) < 10:
                st.warning(f"検証できたトレードが{len(trades)}回しかないため、勝率は偶然の影響が大きいです。")
        else:
            c2.metric("GC後の勝率", "—")

        d = bt["df"]
        fig = go.Figure([go.Candlestick(x=d.index, open=d["Open"], high=d["High"], low=d["Low"],
                                        close=d["Close"], name="株価",
                                        increasing_line_color=UP_COLOR, decreasing_line_color=DOWN_COLOR)])
        gc_days = d.index[bt["gc"]]
        fig.add_trace(go.Scatter(x=gc_days, y=d.loc[gc_days, "Low"] * 0.97, mode="markers", name="GC",
                                 marker=dict(symbol="triangle-up", size=11, color="gold")))
        fig.update_layout(xaxis_rangeslider_visible=False)
        st.plotly_chart(fig, use_container_width=True)


# --- 9. タブ3: ポートフォリオ ---
@st.cache_data(ttl=60 * 10, show_spinner=False)
def last_close(symbol: str):
    h = yf.Ticker(symbol).history(period="5d")  # 1d だと取引時間前に空になることがある
    return float(h["Close"].iloc[-1]) if not h.empty else None


def to_jpy_rate(ticker: str):
    if ticker.upper().endswith(".T"):
        return 1.0, "JPY"
    cur = (yf.Ticker(ticker).fast_info.get("currency") or "USD").upper()
    return (1.0, cur) if cur == "JPY" else (last_close(f"{cur}JPY=X"), cur)


with tab3:
    st.title("💰 ポートフォリオ管理")
    pt_i = st.text_area("形式: コード,取得単価,株数（1行に1銘柄。単価は現地通貨）", "7203.T,2500,100")
    if st.button("評価額を更新する"):
        pf, bad = [], []
        for no, line in enumerate(pt_i.splitlines(), 1):
            if not line.strip():
                continue
            try:
                c, p, n = [x.strip() for x in line.split(",")]
                p, n = float(p), float(n)
                curr = last_close(c)
                if curr is None:
                    raise ValueError("株価が取得できません")
                fx, cur = to_jpy_rate(c)
                if fx is None:
                    raise ValueError(f"{cur}/JPY の為替レートが取得できません")
                pf.append({"コード": c, "通貨": cur, "取得単価": p, "現在値": round(curr, 2), "株数": n,
                           "評価額(円)": curr * n * fx, "損益(円)": (curr - p) * n * fx,
                           "騰落(%)": (curr - p) / p * 100})
            except Exception as e:
                bad.append(f"{no}行目「{line}」: {e}")
        st.session_state["pf"] = (pd.DataFrame(pf), bad)

    if "pf" in st.session_state:
        df_pf, bad = st.session_state["pf"]
        for b in bad:
            st.error(b)
        if not df_pf.empty:
            c1, c2 = st.columns(2)
            c1.metric("総評価額", f"{df_pf['評価額(円)'].sum():,.0f}円")
            c2.metric("総損益", f"{df_pf['損益(円)'].sum():,.0f}円")
            st.caption("外貨建て銘柄は現在の為替レートで円換算しています（取得時の為替差は含みません）。")
            st.dataframe(
                df_pf.style.pipe(updown_gradient, "損益(円)")
                .format({"評価額(円)": "{:,.0f}", "損益(円)": "{:,.0f}", "騰落(%)": "{:.2f}"}),
                use_container_width=True,
            )

# --- 10. タブ: 企業研究 ---
def cached_fundamentals(ticker: str) -> dict:
    """スキャナーと同じ保存場所を使い、同じ銘柄を二度取りに行かない"""
    hit = get_fresh(("fund", ticker), FUND_TTL)
    if hit is None:
        hit = fetch_fundamentals(ticker)
        if hit["complete"]:
            data_store()[("fund", ticker)] = (time.time(), hit)
    return hit


with tab5:
    show_research(target_stocks, cached_fundamentals, fmt)


# --- 11. タブ: 使い方 ---
with tab4:
    show_manual()
