"""テクニカル指標とシグナル判定（app.py / auto_monitor.py / hunter.py 共通）

判定ロジックはここだけに書く。アプリとLINE通知で判定がずれないようにするため。
"""
from datetime import datetime, time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

MIN_BARS = 35  # MACD(26+9) を計算するのに必要な最低本数

# 当日足を「確定」とみなす時刻（これより前に取得した当日足は「未確定」扱い）
# 大引け（東証15:30 / 米国16:00）＋ Yahoo の配信遅れ約20分 ＋ 余裕5分
_MARKETS = {
    "Asia/Tokyo": time(15, 55),
    "America/New_York": time(16, 25),
}


def market_tz(ticker: str) -> str:
    """銘柄コードから取引所のタイムゾーンを推定（.T=東証、それ以外=米国）"""
    return "Asia/Tokyo" if ticker.upper().endswith(".T") else "America/New_York"


def drop_incomplete_bar(df: pd.DataFrame, ticker: str) -> pd.DataFrame:
    """取引時間中に取得した、まだ確定していない当日足を取り除く。

    ザラ場中の最終行は途中経過の値なので、そのまま使うとGCなどが
    「出たり消えたり」する。確定した足だけで判定するために使う。
    """
    if df.empty:
        return df
    tz_name = market_tz(ticker)
    now = datetime.now(ZoneInfo(tz_name))
    last = df.index[-1]
    last_date = last.tz_convert(tz_name).date() if last.tzinfo else last.date()
    if last_date == now.date() and now.time() < _MARKETS[tz_name]:
        return df.iloc[:-1]
    return df


def golden_cross(close: pd.Series, short: int = 5, long: int = 25) -> pd.Series:
    """短期線が長期線を下から上に抜けた日に True"""
    s, l = close.rolling(short).mean(), close.rolling(long).mean()
    return (s > l) & (s.shift(1) <= l.shift(1))


def macd_cross(close: pd.Series) -> pd.Series:
    """MACD線がシグナル線を下から上に抜けた日に True"""
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    sig = macd.ewm(span=9, adjust=False).mean()
    return (macd > sig) & (macd.shift(1) <= sig.shift(1))


def bb_lower_touch(close: pd.Series, window: int = 20, k: float = 2.0) -> pd.Series:
    """終値がボリンジャーバンド -2σ 以下の日に True"""
    mid = close.rolling(window).mean()
    std = close.rolling(window).std()
    return close <= mid - k * std


def rsi_wilder(close: pd.Series, period: int = 14) -> pd.Series:
    """一般的なWilder式のRSI（証券会社のチャートと同じ計算方法）"""
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rsi = 100 - 100 / (1 + gain / loss)
    # 下落が一度もない期間は0除算になるので個別に処理
    rsi = rsi.mask((loss == 0) & (gain > 0), 100.0)
    rsi = rsi.mask((loss == 0) & (gain == 0), 50.0)
    return rsi


def calc_signals(df: pd.DataFrame, ticker: str) -> dict | None:
    """最新の確定足で各シグナルを判定する。データ不足なら None を返す。"""
    if df.empty or "Close" not in df.columns:
        return None
    df = drop_incomplete_bar(df.dropna(subset=["Close"]), ticker)
    if len(df) < MIN_BARS:
        return None

    close, volume = df["Close"], df["Volume"]
    prev_vol = volume.iloc[-6:-1].mean()

    return {
        "date": df.index[-1],
        "price": float(close.iloc[-1]),
        "change_pct": float((close.iloc[-1] / close.iloc[-2] - 1) * 100),
        "vol_ratio": float(volume.iloc[-1] / prev_vol) if prev_vol > 0 else np.nan,
        "rsi": float(rsi_wilder(close).iloc[-1]),
        "gc": bool(golden_cross(close).iloc[-1]),
        "macd_buy": bool(macd_cross(close).iloc[-1]),
        "bb_low": bool(bb_lower_touch(close).iloc[-1]),
    }


def signal_label(sig: dict) -> str:
    """シグナルの組み合わせを表示用ラベルにする。

    旧版の「GC かつ (MACD or BB-2σ)」は、GC(上昇局面)とBB-2σ割れ(急落局面)が
    逆方向の状態で同時にはほぼ成立しないため、「GC かつ MACD」に整理した。
    """
    if sig["gc"] and sig["macd_buy"]:
        return "◎GC＋MACD同時"
    if sig["gc"]:
        return "★GC発生"
    if sig["macd_buy"]:
        return "MACD買"
    if sig["bb_low"]:
        return "売られすぎ"
    return ""
