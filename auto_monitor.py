import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf

from indicators import calc_signals, signal_label

FAIL_ALERT_RATIO = 0.2  # これ以上の割合で取得に失敗したら、LINEで知らせて異常終了にする
SIGNALS_FILE = "signals/latest.json"  # GC＋MACD同時の銘柄の保存先（Claudeの定期タスクが読む）
LINE_MAX_CHARS = 4500  # LINEのテキスト上限は5000文字。余裕を持って分割する


def send_line_push(messages: list[str]) -> bool:
    access_token = os.environ.get("LINE_ACCESS_TOKEN")
    user_id = os.environ.get("LINE_USER_ID")
    if not access_token or not user_id:
        print("エラー: 鍵が見つかりません。GitHub Secretsを確認してください。")
        return False

    # 1回のpushで送れるのは最大5通
    payload = {"to": user_id, "messages": [{"type": "text", "text": m} for m in messages[:5]]}
    try:
        response = requests.post(
            "https://api.line.me/v2/bot/message/push",
            headers={"Authorization": f"Bearer {access_token}"},
            json=payload,
            timeout=15,
        )
    except requests.RequestException as e:
        print(f"送信失敗（通信エラー）: {e}")
        return False

    if response.status_code == 200:
        print("LINE送信成功")
        return True
    print(f"送信失敗: {response.status_code} {response.text}")
    return False


def split_message(text: str, limit: int = LINE_MAX_CHARS) -> list[str]:
    """長すぎるメッセージを銘柄の区切り（空行）で分割する"""
    chunks, cur = [], ""
    for block in text.split("\n\n"):
        if cur and len(cur) + len(block) + 2 > limit:
            chunks.append(cur)
            cur = block
        else:
            cur = f"{cur}\n\n{block}" if cur else block
    if cur:
        chunks.append(cur)
    return chunks


def company_name(ticker: str) -> str:
    try:
        return yf.Ticker(ticker).info.get("shortName") or ticker
    except Exception:
        return ticker


def save_signals(strong: list[dict], bar_date, scanned: int, failed: int) -> None:
    """最新の結果をファイルに保存する。公開されるので、鍵や個人情報は入れないこと"""
    os.makedirs(os.path.dirname(SIGNALS_FILE), exist_ok=True)
    with open(SIGNALS_FILE, "w", encoding="utf-8") as f:
        json.dump({
            "generated_at": datetime.now(ZoneInfo("Asia/Tokyo")).isoformat(timespec="seconds"),
            "bar_date": bar_date.strftime("%Y-%m-%d") if bar_date is not None else None,
            "scanned": scanned,
            "failed": failed,
            "strong": strong,
        }, f, ensure_ascii=False, indent=2)
        f.write("\n")


def run_auto_scan() -> int:
    try:
        with open("tickers.txt", "r") as f:
            tickers = [l.strip() for l in f if l.strip()]
    except FileNotFoundError:
        print("tickers.txtが見つかりません。")
        return 1

    print(f"{len(tickers)} 銘柄を詳細スキャン中...")
    try:
        data = yf.download(tickers, period="100d", group_by="ticker", auto_adjust=True,
                           threads=True, progress=False)
    except Exception as e:
        print(f"株価の一括取得に失敗: {e}")
        data = None
    if data is None:
        data = pd.DataFrame()

    found_strong, found_normal, errors = [], [], []
    strong_rows = []
    bar_date = None

    for t in tickers:
        try:
            df = data[t].dropna(how="all") if t in data.columns.get_level_values(0) else pd.DataFrame()
            s = calc_signals(df, t)
            if s is None:
                errors.append(f"{t}: データ不足")
                continue
            bar_date = s["date"]
            label = signal_label(s)
            price = round(s["price"], 1)

            if label == "◎GC＋MACD同時":
                name = company_name(t)
                strong_rows.append({"code": t, "name": name, "price": price,
                                    "change_pct": round(s["change_pct"], 2)})
                found_strong.append(f"◎GC＋MACD同時 {name}({t})\n価格:{price}")
            elif label == "★GC発生":
                found_normal.append(f"★GC発生 {company_name(t)}({t})\n価格:{price}")
            elif label == "MACD買" and s["change_pct"] > 2.0:  # GCはないが勢いがある
                found_normal.append(f"📈MACD買 {company_name(t)}({t})\n価格:{price} (+{s['change_pct']:.1f}%)")
        except Exception as e:
            errors.append(f"{t}: {e}")

    if errors:
        print(f"⚠️ {len(errors)}銘柄で失敗:")
        for e in errors:
            print("  ", e)
    too_many_errors = len(errors) >= len(tickers) * FAIL_ALERT_RATIO

    save_signals(strong_rows, bar_date, len(tickers), len(errors))

    # メッセージの組み立て
    parts = []
    if too_many_errors:
        parts.append(f"⚠️ {len(tickers)}銘柄中{len(errors)}銘柄で株価を取得できませんでした。"
                     "今回の結果は不完全です。GitHub Actionsのログを確認してください。")
    if found_strong:
        parts.append("【◎GC＋MACD同時】\n※過去10年の検証では、買いサインとしての効果は確認できませんでした\n\n" + "\n\n".join(found_strong))
    if found_normal:
        parts.append("【🔔注目サイン】\n\n" + "\n\n".join(found_normal))

    if not parts:
        print("本日、特筆すべきサインはありませんでした。")
        return 0

    date_str = bar_date.strftime("%m/%d") if bar_date is not None else ""
    header = f"📊 AI自動監視レポート（{date_str}終値）" if date_str else "📊 AI自動監視レポート"
    ok = send_line_push(split_message(header + "\n\n" + "\n\n".join(parts)))
    return 0 if ok and not too_many_errors else 1  # 送信失敗・大量の取得失敗時は GitHub Actions を「失敗」にして気づけるようにする


if __name__ == "__main__":
    sys.exit(run_auto_scan())
