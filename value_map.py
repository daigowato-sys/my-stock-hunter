"""割安マップ。PER・PBR・ROE を1枚で見て、同じ業種の中で比べる"""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

SECTORS = {
    "Basic Materials": "素材（化学・鉄鋼など）", "Communication Services": "通信・メディア", "Consumer Cyclical": "消費（車・小売・レジャーなど）",
    "Consumer Defensive": "生活必需品（食品・日用品など）", "Energy": "エネルギー", "Financial Services": "金融", "Healthcare": "医薬・医療",
    "Industrials": "産業（機械・商社・運輸・建設など）", "Real Estate": "不動産", "Technology": "IT・電子部品", "Utilities": "電力・ガス",
}


def prepare(df: pd.DataFrame) -> tuple[pd.DataFrame, list]:
    """企業・PER・PBR の表から ROE（＝PBR÷PER）と、真ん中のPERとの差を計算する。計算できない会社は名前を返す"""
    d = df[["企業", "PER", "PBR"]].copy()
    d[["PER", "PBR"]] = d[["PER", "PBR"]].apply(pd.to_numeric, errors="coerce")
    ok = (d["PER"] > 0) & (d["PBR"] > 0)
    skipped = d.loc[~ok, "企業"].tolist()
    d = d[ok].copy()
    d["ROE"] = d["PBR"] / d["PER"] * 100
    d["PERの差"] = (d["PER"] / d["PER"].median() - 1) * 100
    return d.sort_values("PER"), skipped


def show_value_map(df: pd.DataFrame, key: str, group: str = "選んだ会社"):
    d, skipped = prepare(df)
    if len(d) < 2:
        st.info("PERとPBRがそろう会社が2社未満のため、割安マップは表示できません。")
        return
    many = len(d) > 8
    # 飛び抜けた会社に合わせると残りがつぶれるので、会社が多いときは範囲を絞る
    xmax, ymax = (d[c].quantile(0.95 if many else 1) * 1.25 for c in ("ROE", "PBR"))
    out = d[(d["ROE"] > xmax) | (d["PBR"] > ymax)]["企業"].tolist()
    mid = d["PER"].median()

    fig = go.Figure()
    x_end = min(xmax, ymax / mid * 100)
    fig.add_scatter(x=[0, x_end], y=[0, mid * x_end / 100], mode="lines", line=dict(color="#808080", width=2, dash="dash"), hoverinfo="skip")
    shown = d[~d["企業"].isin(out)]
    fig.add_scatter(x=shown["ROE"], y=shown["PBR"], mode="markers" if many else "markers+text", text=shown["企業"], textposition="top center",
                    marker=dict(size=11, color="#3b6fb6", opacity=0.8, line=dict(width=1, color="white")), customdata=shown["PER"], cliponaxis=False,
                    hovertemplate="<b>%{text}</b><br>PER %{customdata:.1f}倍<br>PBR %{y:.2f}倍<br>ROE %{x:.1f}%<extra></extra>")
    fig.update_layout(height=400, showlegend=False, margin=dict(l=0, r=0, t=10, b=0),
                      xaxis=dict(title="ROE（%） 右ほど稼ぐ力が強い", range=[0, xmax]), yaxis=dict(title="PBR（倍） 下ほど株価が安い", range=[0, ymax]))
    st.plotly_chart(fig, use_container_width=True, key=f"{key}_map")
    st.caption(f"点線は、{group}の真ん中のPER（{mid:.1f}倍）。線より右下の会社は、稼ぐ力の割に株価が安めです。"
               "ただし、安いのには理由があることも多く、買いの合図ではありません。一時的な利益（株や土地の売却益など）があると、PERは低く、ROEは高く出ます。")
    if out:
        st.caption("図の外にある会社: " + "、".join(out))
    if skipped:
        st.caption("赤字やデータ不足で計算できない会社: " + "、".join(skipped))

    st.dataframe(d, hide_index=True, use_container_width=True, height=min(38 + 35 * len(d), 320), column_config={
        "PER": st.column_config.NumberColumn("PER（倍）", format="%.1f"), "PBR": st.column_config.NumberColumn("PBR（倍）", format="%.2f"),
        "ROE": st.column_config.NumberColumn("ROE（%）", format="%.1f"),
        "PERの差": st.column_config.NumberColumn("真ん中のPERとの差", format="%+.0f%%")})
    st.caption("PERが低い順。このROEは「PBR÷PER」で計算した、直近1年の利益による目安です。決算期ごとのROEや会社の発表とはずれます。")


def show_sector_map(scan_df: pd.DataFrame):
    """スキャン結果を使い、業種を選んで比べる"""
    counts = scan_df["業種"].value_counts()
    options = [s for s in counts.index if s != "未分類" and counts[s] >= 3]
    if not options:
        st.info("財務データを取得できた会社が少ないため、表示できません。")
        return
    sector = st.selectbox("業種", options, format_func=lambda s: f"{SECTORS.get(s, s)}　{counts[s]}社")
    d = scan_df[scan_df["業種"] == sector]
    show_value_map(d.rename(columns={"企業名": "企業"}), "sector", "この業種")
    st.caption("業種はYahoo Financeの大まかな分類です。商売の中身が違う会社も混ざります。")
