"""アプリ内の「🏢 企業研究」タブ。

INDUSTRIES の数字は決算発表をもとに手で入力したもの（自動更新されない）。
新しい決算が出たら、数字・as_of・sources を一緒に直すこと。
"""
from urllib.parse import quote

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

COLORS = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9"]  # 色覚の違いに配慮した配色
SEG_COLORS = {"コンテナ船": "#0072B2", "ドライバルク": "#E69F00", "エネルギー": "#009E73",
              "自動車船": "#CC79A7", "その他・調整": "#B0B0B0"}

INDUSTRIES = {
    "海運（大手3社）": {
        "as_of": "2026年11月発表の中間決算（2026年4〜9月）",
        "companies": {"9101.T": "日本郵船", "9104.T": "商船三井", "9107.T": "川崎汽船"},
        # 経常利益の内訳（億円）。合計が各社の経常利益と一致するよう、残りを「その他・調整」に入れている
        "segments": {
            "日本郵船": {"コンテナ船": 979, "ドライバルク": 297, "エネルギー": 454, "自動車船": 351, "その他・調整": 51},
            "商船三井": {"コンテナ船": 734, "ドライバルク": 197, "エネルギー": 336, "自動車船": None, "その他・調整": 369},
            "川崎汽船": {"コンテナ船": 744, "ドライバルク": 160, "エネルギー": 48, "自動車船": 153, "その他・調整": 78},
        },
        "segment_note": "商船三井は自動車船だけの利益を短信で分けて載せていないため、「その他・調整」に含めた。"
                        "また、子会社の決算期変更で一部が9か月分になっており、前年や他社とは単純に比べられない。",
        "facts": pd.DataFrame({
            "日本郵船": ["2,132億円（+79.8%）", "3,350億円", "805億円（38%）", "56.3%", "330円（増配）"],
            "商船三井": ["1,636億円（+42.8%）※", "2,950億円", "641億円（31%）", "48.9%", "205円（株式分割前の基準）"],
            "川崎汽船": ["1,183億円（+98.4%）", "1,900億円", "657億円（31%）", "76.9%（2026年3月末）", "120円"],
        }, index=["上期の経常利益（前年比）", "通期の経常利益予想", "ONEからの利益（出資比率）", "自己資本比率（2026年9月末）", "年間配当の予想"]),
        "profiles": {
            "日本郵船": "陸・海・空を持つ総合物流型。物流事業は売上が大きいが、上期は8億円の赤字。"
                        "NSユナイテッド海運の子会社化を決め、鉄鋼原料輸送を強化する。",
            "商船三井": "エネルギー、化学品、不動産（ダイビル）まで広げる多角化型。自己資本比率は3社で最も低く、"
                        "借入も使って投資を進めている。2027年1月1日に1株を3株に分割する。",
            "川崎汽船": "海上輸送に集中する型。自己資本比率は3社で最も高い。新しい中期計画（2027〜2031年度）では、"
                        "ONE以外の自営事業の純利益1,200億円以上と、全社ROE15%以上を目標にしている。",
        },
        "points": [
            ("3社とも「自分で動かしていない事業」に利益を頼っている",
             "コンテナ船は3社が共同出資するONEが運営し、利益だけが各社に入る。上期の経常利益に占めるコンテナ船の割合は、"
             "川崎汽船が約63%、日本郵船が約46%、商船三井が約45%。だから営業利益より**経常利益**を見る。",
             "コンテナ運賃が下がったとき、御社の利益を支える事業は何ですか。"),
            ("好決算の理由の多くは、会社の努力ではなく市況",
             "ホルムズ海峡の封鎖や港の混雑で船が足りなくなり、運賃が上がった。円安も追い風だった。一方で自動車船は、"
             "遠回りや燃料高で3社とも利益が減った。同じ出来事が、事業によって逆に働く。",
             "封鎖が解けて運賃が下がる場合に備え、どんな手を打っていますか。"),
            ("稼いだお金の使い道に、会社の考え方が出る",
             "日本郵船は企業買収、商船三井は海運以外への多角化、川崎汽船は自営の海運への集中と大きな株主還元"
             "（5年で7,000億〜8,000億円）が目立つ。",
             "株主還元と成長投資の配分は、どのように決めていますか。"),
        ],
        "terms": {
            "ドライバルク": "鉄鉱石・石炭・穀物などを、包装せずそのまま運ぶ船",
            "持分法": "出資先の利益を、出資比率に応じて自社の利益に加える会計の方法。営業利益には入らず、経常利益に入る",
            "市況": "運賃の相場。船の数と荷物の量のバランスで大きく変わる",
        },
        "events": [
            ("2026-02-28", "米国・イスラエルのイラン攻撃でホルムズ海峡が事実上封鎖"),
            ("2026-04-08", "停戦合意。運賃が下がるとの見方"),
            ("2026-10-23", "川崎汽船が通期予想を上方修正（引け後）"),
            ("2026-10-29", "日本郵船が通期予想を上方修正"),
            ("2026-11-02", "商船三井が通期予想を上方修正（引け後）"),
            ("2026-11-04", "川崎汽船が中間決算と新しい中期計画を発表（引け後）"),
            ("2026-11-05", "日本郵船が中間決算を発表、増配"),
            ("2026-11-09", "商船三井が中間決算を発表"),
        ],
        "sources": [
            ("日本郵船 中間決算（LNEWS）", "https://www.lnews.jp/2026/11/s1105702.html"),
            ("日本郵船 企業分析（KabuGraph）", "https://kabugraph.com/articles/nyk-9101-analysis"),
            ("商船三井 中間決算短信", "https://ir.mol.co.jp/ja/ir/library/mrsfcfh/main/00/teaserItems1/011115/linkList/03/link/(J)2026.2Q%20Financial%20Highlights.pdf"),
            ("川崎汽船 決算説明会（ログミー）", "https://finance.logmi.jp/articles/386399"),
            ("川崎汽船 中間決算（LNEWS）", "https://www.lnews.jp/2026/11/s1104106.html"),
            ("川崎汽船 中期経営計画", "https://www.kline.co.jp/ja/news/other/other-20261104.html"),
            ("3社の還元策の比較（財経新聞）", "https://www.zaikei.co.jp/article/20261107/876347.html"),
            ("3社の財務比較（自己資本比率・2026年3月末）", "https://note.com/joyful_salvia128/n/n999dae173f43"),
        ],
    },
}
CUSTOM = "自分で選ぶ"


# --- データ取得（失敗は例外にして、キャッシュに残さない） ---
@st.cache_data(ttl=60 * 60 * 24, show_spinner=False)
def annual_results(ticker: str) -> pd.DataFrame:
    """直近数年の通期業績（億円）"""
    t = yf.Ticker(ticker)
    inc, bal = t.income_stmt, t.balance_sheet

    def row(df, *names):
        for n in names:
            if n in df.index and df.loc[n].notna().any():   # 行はあっても中身が空のことがある
                return df.loc[n].astype(float)
        return pd.Series(dtype=float)

    out = pd.DataFrame({
        "売上高": row(inc, "Total Revenue", "Operating Revenue") / 1e8,
        "純利益": row(inc, "Net Income Common Stockholders", "Net Income") / 1e8,
        "自己資本": row(bal, "Stockholders Equity", "Common Stock Equity") / 1e8,
        "総資産": row(bal, "Total Assets") / 1e8,
    }).sort_index()
    out = out[out["純利益"].notna()]
    if out.empty:
        raise ValueError("業績データが空")
    return out


@st.cache_data(ttl=60 * 30, show_spinner=False)
def year_prices(tickers: tuple) -> pd.DataFrame:
    """1年分の終値（配当・分割の調整後）。最後の列は日経平均"""
    data = yf.download(list(tickers) + ["^N225"], period="1y", auto_adjust=True, threads=True, progress=False)
    close = data["Close"] if data is not None and not data.empty else pd.DataFrame()
    missing = [t for t in (*tickers, "^N225") if t not in close.columns or close[t].dropna().empty]
    if missing:
        raise ValueError(f"株価を取得できません: {', '.join(missing)}")
    return close[list(tickers) + ["^N225"]].dropna()


def big_moves(close: pd.DataFrame, names: dict, events: list, top: int = 8) -> pd.DataFrame:
    """日経平均との差が大きかった日。業界や会社に特有の理由がありそうな日を探す"""
    ret = close.pct_change().dropna() * 100
    mean = ret[list(names)].mean(axis=1)
    gap = mean - ret["^N225"]
    days = gap.abs().sort_values(ascending=False).index[:top]
    pos = {d: i for i, d in enumerate(close.index)}
    rows = []
    for d in sorted(days, reverse=True):
        prev = close.index[pos[d] - 1]
        # 前の営業日から当日までに起きたこと（引け後や休日の発表は翌営業日に反映される）
        near = [f"{e[5:].replace('-', '/')} {text}" for e, text in events if prev.date() <= pd.Timestamp(e).date() <= d.date()]
        q = f"{' OR '.join(names.values())} 株価 after:{(d - pd.Timedelta(days=2)).date()} before:{(d + pd.Timedelta(days=2)).date()}"
        rows.append({"日付": d.strftime("%Y-%m-%d"), **{n: ret.at[d, t] for t, n in names.items()},
                     "日経平均": ret.at[d, "^N225"], "平均との差": gap[d],
                     "近い日の出来事": " / ".join(near) or "—",
                     "ニュース": "https://news.google.com/search?hl=ja&gl=JP&ceid=JP:ja&q=" + quote(q)})
    return pd.DataFrame(rows)


# --- 画面 ---
def show_notes(ind: dict):
    st.caption(f"この部分の数字: {ind['as_of']}。自動では更新されません。")
    st.subheader("ひとことで言うと")
    for col, (name, text) in zip(st.columns(len(ind["profiles"])), ind["profiles"].items()):
        col.markdown(f"**{name}**\n\n{text}")

    st.subheader("どの事業で稼いでいるか")
    fig = go.Figure()
    for seg, color in SEG_COLORS.items():
        vals = {n: s[seg] for n, s in ind["segments"].items()}
        total = {n: sum(v for v in s.values() if v) for n, s in ind["segments"].items()}
        share = [100 * v / total[n] if v else None for n, v in vals.items()]
        fig.add_bar(y=list(vals), x=share, name=seg, orientation="h", marker_color=color,
                    text=[f"{s:.0f}%" if s else "" for s in share], textposition="inside", textangle=0,
                    customdata=[v or 0 for v in vals.values()],
                    hovertemplate="%{y} " + seg + "<br>%{customdata:,}億円（%{x:.1f}%）<extra></extra>")
    fig.update_layout(barmode="stack", height=270, margin=dict(l=0, r=0, t=10, b=0), xaxis_ticksuffix="%",
                      yaxis_autorange="reversed", legend=dict(orientation="h", traceorder="normal", y=-0.2))
    st.plotly_chart(fig, use_container_width=True, key="research_segments")
    st.caption("上期の経常利益に占める割合。" + ind["segment_note"])
    st.table(ind["facts"])
    st.caption("※ 商船三井は決算期変更の影響を含む。")

    st.subheader("面接で使える3つの論点")
    for i, (title, body, question) in enumerate(ind["points"], 1):
        with st.expander(f"{i}. {title}", expanded=i == 1):
            st.markdown(f"{body}\n\n**逆質問の例:** {question}")
    with st.expander("用語"):
        st.markdown("\n".join(f"- **{k}**: {v}" for k, v in ind["terms"].items()))


def show_live(names: dict, events: list, fundamentals, fmt):
    st.subheader("今の株価と財務")
    rows, trends, bad = [], {}, []
    for t, n in names.items():
        try:
            f = fundamentals(t)
        except Exception as e:
            bad.append(f"{n}: 株価指標を取得できません（{e}）")
            f = {}
        try:
            a = annual_results(t)
            trends[n] = a
            last = a.iloc[-1]
            extra = {"決算期": a.index[-1].strftime("%Y年%m月期"), "売上高(億円)": last["売上高"], "純利益(億円)": last["純利益"],
                     "純利益率(%)": last["純利益"] / last["売上高"] * 100, "ROE(%)": last["純利益"] / last["自己資本"] * 100,
                     "自己資本比率(%)": last["自己資本"] / last["総資産"] * 100}
        except Exception as e:
            bad.append(f"{n}: 業績を取得できません（{e}）")
            extra = {}
        rows.append({"企業": n, "PER": f.get("per"), "PBR": f.get("pbr"), "配当利回り(%)": f.get("div"), **extra})
    for b in bad:
        st.warning(b)
    df = pd.DataFrame(rows).set_index("企業")
    for c in df.columns:
        d = 0 if "億円" in c else 1
        if c != "決算期":
            df[c] = [("—" if v is None or pd.isna(v) else f"{v:,.{d}f}") for v in df[c]]
    st.table(df.fillna("—").T)
    st.caption("Yahoo Financeの数字。ROEは「純利益÷期末の自己資本」で計算した簡易版で、会社の発表とは少しずれます。")

    if trends:
        st.subheader("純利益の移り変わり（億円）")
        fig = go.Figure()
        for (n, a), c in zip(trends.items(), COLORS):
            fig.add_bar(x=[d.strftime("%Y/%m期") for d in a.index], y=a["純利益"], name=n, marker_color=c,
                        hovertemplate="%{x} " + n + "<br>%{y:,.0f}億円<extra></extra>")
        fig.update_layout(barmode="group", height=320, margin=dict(l=0, r=0, t=10, b=0), yaxis_tickformat=",",
                          xaxis=dict(type="category", categoryorder="category ascending"), legend=dict(orientation="h", y=-0.15))
        st.plotly_chart(fig, use_container_width=True, key="research_profit")

    try:
        close = year_prices(tuple(names))
    except Exception as e:
        st.warning(f"株価の比較を表示できません（{e}）")
        return
    st.subheader("1年間の値動き（1年前＝100）")
    fig = go.Figure()
    base = close / close.iloc[0] * 100
    for (t, n), c in zip(names.items(), COLORS):
        fig.add_scatter(x=base.index, y=base[t], name=n, line=dict(color=c, width=2))
    fig.add_scatter(x=base.index, y=base["^N225"], name="日経平均", line=dict(color="#808080", width=2, dash="dot"))
    fig.update_layout(height=340, margin=dict(l=0, r=0, t=10, b=0), hovermode="x unified", legend=dict(orientation="h", y=-0.15))
    st.plotly_chart(fig, use_container_width=True, key="research_price")

    st.subheader("日経平均と違う動きをした日")
    st.caption("選んだ会社の平均と日経平均の差が大きかった8日。「なぜこの日に動いたのか」を調べると、業界の仕組みがわかります。")
    pct = st.column_config.NumberColumn(format="%+.1f%%")
    st.dataframe(big_moves(close, names, events), hide_index=True, use_container_width=True, column_config={
        **{n: pct for n in names.values()}, "日経平均": pct, "平均との差": pct,
        "ニュース": st.column_config.LinkColumn(display_text="探す")})
    if events:
        st.caption("「近い日の出来事」は日付が近いものを並べただけです。株価が動いた理由とは限りません。")


def show_research(all_tickers: list, fundamentals, fmt):
    st.title("🏢 企業研究")
    choice = st.selectbox("業界", [*INDUSTRIES, CUSTOM])
    ind = INDUSTRIES.get(choice)
    if ind:
        show_notes(ind)
        names, events = ind["companies"], ind["events"]
    else:
        picked = st.multiselect("比べる会社（2〜5社。銘柄コードで選ぶ）", all_tickers, max_selections=5)
        st.caption("選んだ会社はどこにも保存されません。")
        if len(picked) < 2:
            st.info("2社以上選んでください。")
            return
        names, events = {t: t for t in picked}, []
    if st.button("株価と財務のデータを読み込む", key="research_load"):
        st.session_state["research_on"] = True
    if st.session_state.get("research_on"):
        with st.spinner("データを取得中..."):
            show_live(names, events, fundamentals, fmt)
    if ind:
        with st.expander("情報元"):
            st.markdown("\n".join(f"- [{n}]({u.replace('(', '%28').replace(')', '%29')})" for n, u in ind["sources"]))
            st.caption("面接で数字を使うときは、会社の決算資料で確認してください。")
