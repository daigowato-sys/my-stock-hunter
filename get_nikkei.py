from io import StringIO

import pandas as pd
import requests

URL = "https://ja.wikipedia.org/wiki/%E6%97%A5%E7%B5%8C%E5%B9%B3%E5%9D%87%E6%A0%AA%E4%BE%A1"
# User-Agent がないと Wikipedia に 403 で拒否されることがある
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; nikkei-list-updater/1.0)"}


def extract_codes(tables) -> list[str]:
    """「コード」列を持つ表から銘柄コードを集める。225前後にならなければ空リスト"""
    per_table = []
    for t in tables:
        cols = [c for c in t.columns if "コード" in str(c)]
        if cols:
            # 2024年以降の新しいコードは英字入り（例: 285A）
            codes = t[cols[0]].astype(str).str.extract(r"^\s*(\d[0-9A-Z]\d[0-9A-Z])(?![0-9A-Z])")[0]
            per_table.append(codes.dropna().tolist())
    merged = [c for codes in per_table for c in codes]
    for codes in per_table + [merged]:  # 1つの表にまとまっている場合も、業種別に分かれている場合も対応
        unique = list(dict.fromkeys(codes))
        if 220 <= len(unique) <= 230:
            return unique
    return []


def update_nikkei_list():
    print("日経平均225の銘柄リストを取得中...")
    try:
        res = requests.get(URL, headers=HEADERS, timeout=20)
        res.raise_for_status()
        codes = extract_codes(pd.read_html(StringIO(res.text)))
    except Exception as e:
        print(f"❌ エラーが発生しました: {e}")
        print("tickers.txt は変更していません。")
        return

    if not codes:
        print("❌ 225銘柄前後の一覧が見つかりませんでした。tickers.txt は変更していません。")
        print("公式の一覧: https://indexes.nikkei.co.jp/nkave/index/component?idx=nk225")
        return

    with open("tickers.txt", "w") as f:
        f.writelines(f"{c}.T\n" for c in codes)
    print(f"✅ 成功！ {len(codes)} 銘柄を tickers.txt に保存しました。")


if __name__ == "__main__":
    update_nikkei_list()
