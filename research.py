"""アプリ内の「🏢 企業研究」タブ。

INDUSTRIES の数字は決算発表をもとに手で入力したもの（自動更新されない）。
新しい決算が出たら、数字・as_of・sources を一緒に直すこと。
"""
from urllib.parse import quote

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

from value_map import show_value_map

COLORS = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9"]  # 色覚の違いに配慮した配色
UP_COLOR, DOWN_COLOR = "#d73027", "#1a9850"  # app.py と同じ決まり: 赤=増加、緑=減少
SEG_COLORS = [*COLORS[:4], "#B0B0B0"]  # 最後の「その他・調整」は灰色

INDUSTRIES = {
    "海運（大手3社）": {
        "as_of": "2026年11月発表の中間決算（2026年4〜9月）",
        "companies": {"9101.T": "日本郵船", "9104.T": "商船三井", "9107.T": "川崎汽船"},
        "segment_title": "上期の経常利益に占める割合。",
        "fact_note": "※ 商船三井は決算期変更の影響を含む。",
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
    "総合商社（大手5社）": {
        "as_of": "2026年11月発表の中間決算（2026年4〜9月）",
        "companies": {"8058.T": "三菱商事", "8031.T": "三井物産", "8001.T": "伊藤忠商事", "8053.T": "住友商事", "8002.T": "丸紅"},
        "segment_title": "上期の純利益に占める割合。",
        "fact_note": "※1 資産の売却益などを除いた「基礎収益」は33%増。 ※2 株式分割後の基準。 ※3 ネット有利子負債÷自己資本で計算した値。"
                     " 1株あたりの配当は株価の水準が違うため、額では比べられない。",
        # 純利益の内訳（億円）。会社ごとの事業区分を、下の5つに独自にまとめ直したもの
        #   金属資源: 三菱=金属資源 三井=金属資源 伊藤忠=金属 住友=資源 丸紅=金属
        #   エネルギー・電力・化学: 三菱=エネルギー&パワー+マテリアル 三井=エネルギー+化学品 伊藤忠=エネルギー・化学品
        #                           住友=エネルギートランスフォーメーション+化学品・エレクトロニクス・農業 丸紅=エネルギー・化学品+電力・インフラ
        #   機械・インフラ・金融: 三菱=社会インフラ+モビリティ 三井=モビリティ・デジタル・インフラ 伊藤忠=機械
        #                         住友=自動車+輸送機・建機+都市総合開発 丸紅=金融・リース・不動産+エアロスペース・モビリティ
        #   食料・生活・情報: 三菱=食品産業+S.L.C. 三井=ウェルネス 伊藤忠=繊維+食料+住生活+情報・金融+第8
        #                     住友=コミュニケーション+デジタル・AI+ライフスタイル 丸紅=ライフスタイル+食料・アグリ+情報+次世代事業開発
        "segments": {
            "三菱商事": {"金属資源": 1358, "エネルギー・電力・化学": 2186, "機械・インフラ・金融": 1259, "食料・生活・情報": 1217, "その他・調整": 177},
            "三井物産": {"金属資源": 1397, "エネルギー・電力・化学": 1735, "機械・インフラ・金融": 1537, "食料・生活・情報": 208, "その他・調整": 872},
            "伊藤忠商事": {"金属資源": 922, "エネルギー・電力・化学": 904, "機械・インフラ・金融": 1237, "食料・生活・情報": 1994, "その他・調整": 748},
            "住友商事": {"金属資源": 544, "エネルギー・電力・化学": 796, "機械・インフラ・金融": 1054, "食料・生活・情報": 369, "その他・調整": 716},
            "丸紅": {"金属資源": 894, "エネルギー・電力・化学": 1000, "機械・インフラ・金融": 784, "食料・生活・情報": 643, "その他・調整": 59},
        },
        "segment_note": "事業の分け方は会社ごとに違うため、このアプリで5つにまとめ直した大まかな比較。"
                        "三井物産と伊藤忠の電力事業は、主に「機械・インフラ・金融」に入る。住友商事の鉄鋼は「その他・調整」に含めた。",
        "facts": pd.DataFrame({
            "三菱商事": ["6,197億円（+74.2%）", "1兆2,000億円（上方修正）", "125円", "約0.45倍 ※3"],
            "三井物産": ["5,749億円（+35.7%）", "1兆500億円（上方修正）", "140円", "0.47倍"],
            "伊藤忠商事": ["5,805億円（+16.0%）※1", "9,500億円（据え置き）", "44円 ※2", "0.52倍"],
            "住友商事": ["3,479億円（+15.5%）", "6,700億円（上方修正）", "44円（増額）※2", "0.81倍"],
            "丸紅": ["3,380億円（+10.6%）", "6,300億円（上方修正）", "125円（増額）", "0.46倍"],
        }, index=["上期の純利益（前年比）", "通期の純利益予想", "年間配当の予想", "ネットDER（2026年9月末）"]),
        "profiles": {
            "三菱商事": "LNGと銅が利益の柱。米国のシェールガス会社Aethonを買収した一方、国内の洋上風力3海域からは撤退した。"
                        "上限1兆円の自社株買いも決めた。",
            "三井物産": "鉄鉱石とエネルギーに強く、自動車や医療にも広げている。2026年度からの中期計画では、"
                        "2029年3月期に純利益1.1兆円超、ROE12%超を目標にしている。",
            "伊藤忠商事": "繊維、食料、情報など、消費者に近い事業が厚い。基礎収益の約85%が非資源。"
                          "ファミリーマートの担当は今年度から第8カンパニーから食料カンパニーに移り、利益の7割は第8に配分される。",
            "住友商事": "成長8分野に力を入れ、SCSKの完全子会社化でデジタルを強化。鉄鋼（鋼管）や航空機リースも持つ。"
                        "ネットDERは5社で最も高い。",
            "丸紅": "銅などの金属に加え、農業資材や電力に特色がある。中期戦略GC2027では、電力の卸売・小売、"
                    "航空機の部品・整備、医薬品販売などを「戦略プラットフォーム型事業」として伸ばす。",
        },
        "points": [
            ("増益の中身は「実力」と「一時的な利益」に分けて見る",
             "商社は資産を売った利益や再評価の利益が大きい。三井物産の増益1,512億円のうち約830億円は、資産の入れ替えや一時的な要因。"
             "三菱商事の通期予想も、1兆2,000億円のうち2,700億円が一時的な利益。伊藤忠は一時的な利益が減ったのに、"
             "基礎収益が33%増えて増益になった。",
             "一時的な利益を除いた基礎的な収益を、今後どの事業で伸ばしていきますか。"),
            ("どの会社にも「資源の波」があるが、大きさが違う",
             "銅や原油が上がると利益が増え、下がると減る。伊藤忠以外の4社は、資源高などを受けて通期予想を引き上げた。"
             "金属資源の割合は丸紅が約26%、三井物産が約24%、三菱商事が約22%、伊藤忠と住友商事が約16%で、規模の小さい丸紅も金属への依存は低くない。",
             "資源価格が下がったとき、利益を支える事業は何ですか。"),
            ("電力は「発電所を持つ」から「電気を売買する」へ広がっている",
             "丸紅は電力の卸売・小売を、伸ばす事業の代表に置いている。ただし上期の電力・インフラの増益には、海外の発電事業の売却益も入っている。"
             "三菱商事は欧州のEnecoを持つ一方、国内の洋上風力からは撤退した。住友商事も海外の発電資産の入れ替えで利益を出した。",
             "発電所への投資と、電力の卸売・小売では、求められる力はどう違いますか。"),
        ],
        "terms": {
            "非資源": "食料、機械、小売、ITなど、資源価格に左右されにくい事業",
            "基礎収益": "資産の売却益や減損など、一時的な損益を除いた利益。会社によって呼び方と計算方法が違う",
            "ネットDER": "借金から現金を引いた額が、自己資本の何倍か。低いほど借金が少ない",
            "IPP": "発電所を持ち、作った電気を電力会社などに売る事業者",
        },
        "events": [
            ("2026-01-16", "三菱商事が米シェールガス会社Aethonの買収を発表"),
            ("2026-02-28", "米国・イスラエルのイラン攻撃でホルムズ海峡が事実上封鎖"),
            ("2026-04-08", "米国とイランの停戦合意"),
            ("2026-05-01", "大手5社の通期決算と今期予想が出そろう"),
            ("2026-09-21", "三菱商事がフィリピンのAyalaへの追加出資を発表"),
            ("2026-10-21", "三菱商事が米国の銅鉱山の開発を決定"),
            ("2026-11-02", "住友商事が中間決算を発表、通期予想を上方修正"),
            ("2026-11-04", "三菱商事・三井物産・伊藤忠・丸紅が中間決算を発表。三菱商事は上限1兆円の自社株買いも発表"),
        ],
        "sources": [
            ("三菱商事 中間決算短信（BigGo）", "https://finance.biggo.jp/news/jpx_tdnet_140120261102563183"),
            ("三菱商事 企業分析（KabuGraph）", "https://kabugraph.com/articles/mitsubishicorp-8058-analysis"),
            ("三井物産 決算説明会資料", "https://www.mitsui.com/jp/ja/ir/library/meeting/pdf/ja_273_2q_ppt.pdf"),
            ("伊藤忠商事 中間決算短信（BigGo）", "https://finance.biggo.jp/news/jpx_tdnet_140120261104563560"),
            ("伊藤忠商事 決算の解説（株式劇場）", "https://stockexpress.jp/itochu20261104/"),
            ("住友商事 決算説明会資料", "https://www.sumitomocorp.com/-/media/Files/hq/ir/report/summary/2026/2609Presentation.pdf?sc_lang=ja"),
            ("丸紅 中間決算短信（BigGo）", "https://finance.biggo.jp/news/jpx_tdnet_140120261104563473"),
            ("丸紅 統合報告書2026", "https://www.marubeni.com/jp/ir/reports/integrated_report/2026/"),
            ("5社の通期予想の比較（BigGo）", "https://finance.biggo.jp/news/2409f8d9-3e54-4647-9534-bb512d1cf02e"),
        ],
    },
    "エネルギー（5社）": {
        "as_of": "2026年10〜11月発表の決算（INPEXは2026年1〜9月、ほかは4〜9月）",
        "companies": {"1605.T": "INPEX", "5020.T": "ENEOS", "9531.T": "東京ガス", "9532.T": "大阪ガス", "9503.T": "関西電力"},
        "change_title": "資源高で、どの事業が増えて、どの事業が減ったか",
        # (会社, 事業, 前年同期からの増減・億円)
        "changes": [
            ("INPEX", "イクシスLNG（豪州）", 1198),
            ("INPEX", "それ以外の合計", -56),
            ("ENEOS", "石油の精製・販売", 1373),
            ("ENEOS", "石油・天然ガス開発", 402),
            ("ENEOS", "電気", -68),
            ("東京ガス", "海外（米シェールなど）", 303),
            ("東京ガス", "国内のガス・電力", -229),
            ("大阪ガス", "海外エネルギー", 154),
            ("大阪ガス", "国内エネルギー", -422),
            ("関西電力", "発電・電力販売", -1891),
            ("関西電力", "送配電", -146),
        ],
        "change_note": "主な事業だけを載せた。利益の種類は会社ごとに違う（INPEXは純利益、ENEOSは在庫影響を除く営業利益、"
                       "ガス2社は営業利益＋持分法損益、関西電力は経常利益）ため、金額の大小より増減の向きを見る。"
                       "ENEOSの石油の精製・販売は、製油所のトラブルが減ったことも大きい。",
        "facts": pd.DataFrame({
            "INPEX": ["4,076億円（+38.9%）※1", "5,500億円（上方修正）", "112円", "60.8%（6月末）"],
            "ENEOS": ["5,119億円（約7.9倍）※2", "6,150億円（上方修正）", "38円（増額）", "38.9%（6月末）"],
            "東京ガス": ["990億円（−23.6%）※3", "1,400億円", "120円", "42.4%"],
            "大阪ガス": ["666億円（−29.8%）", "1,450億円（据え置き）", "130円", "52.3%"],
            "関西電力": ["1,829億円（−21.4%）※4", "3,100億円（据え置き）", "80円", "36.3%"],
        }, index=["純利益（前年比）", "通期の純利益予想", "年間配当の予想", "自己資本比率（9月末）"]),
        "fact_note": "※1 INPEXは12月決算で、1〜9月の数字。 ※2 原油高で在庫の評価額が上がった利益や、JX金属株の売却益833億円を含む。"
                     " ※3 経常利益は25.2%増。前年にあった特別利益がなくなった影響が大きい。"
                     " ※4 きんでん株の売却益1,050億円を含む。経常利益は64.6%減。",
        "profiles": {
            "INPEX": "石油・天然ガスを掘る会社。1〜9月の純利益の約4分の3を、豪州のイクシスLNGが稼ぐ。"
                     "次の柱はインドネシアのアバディLNGで、2027年の半ばに投資の最終決定を目指している。",
            "ENEOS": "石油を精製して売る最大手。シェブロンのアジア燃料油事業の買収を決めた。"
                     "再生可能エネルギーでは1,118億円の減損を出し、陸上風力の新規開発を止めた。",
            "東京ガス": "首都圏の都市ガスが基盤。米国のシェールガスを、海外事業の成長の柱にしている。"
                        "2026〜2028年度の中期計画では、ROE9%を最も重要な目標に置く。",
            "大阪ガス": "関西の都市ガスが基盤。2026年3月期は、海外エネルギーの利益が国内を上回った。"
                        "米国のLNG基地とシェールガスが稼ぎ頭。不動産や材料の事業も持つ。",
            "関西電力": "原子力の割合が高い電力会社。上期は原子力の稼働率が77.2%から62.7%に下がり、燃料費も増えて大きく減益。"
                        "通信（eo光）や不動産も持つ。",
        },
        "points": [
            ("同じ原油高でも、掘る会社は得をし、買う会社は損をする",
             "INPEXは高く売れて増益になった。一方、ガス・電力会社は、原料の値上がりが料金に反映されるまで数か月かかるため、その間は利益が減る。"
             "これを**タイムラグ**と呼ぶ。大阪ガスの経常利益は21.6%減だが、タイムラグを除くと25.8%増だった。"
             "減益でも、商売が悪くなったとは限らない。",
             "原料価格の変動に左右されにくい利益を、どう増やしていきますか。"),
            ("都市ガス会社も「掘る側」に回り、損得を打ち消している",
             "東京ガスは国内が229億円減った一方、海外が303億円増えた。大阪ガスも海外が154億円増えた。"
             "自分でガスを掘っていれば、値上がりの損を一部取り戻せる。国内の人口が減るなかで、成長の場を海外に求める意味もある。",
             "海外の上流事業と国内の安定供給に、人と資金をどう配分していますか。"),
            ("脱炭素は「進める」から「採算を見て選ぶ」へ",
             "ENEOSは開発費や金利の上昇を受け、再エネの投資を大きく見直した。INPEXと東京ガスは、当面のつなぎとして天然ガスに力を入れる。"
             "関西電力は原子力が利益を左右し、稼働率が1%変わると年間で約57億円動く。どの会社も、安定供給・脱炭素・採算の3つの間で選択している。",
             "安定供給・脱炭素・採算がぶつかったとき、何を優先して判断しますか。"),
        ],
        "terms": {
            "上流・下流": "上流は石油やガスを掘る事業、下流は精製して売る事業",
            "タイムラグ": "原料価格の変化が、ガスや電気の料金に反映されるまでの時間差。値上がり中は利益が減り、値下がり中は増える",
            "在庫影響": "原油の値上がりで、安く仕入れた在庫の分だけ利益が増えて見えること。実力を見るときは除く",
            "FID": "大きな開発を始めるかどうかの、最終的な投資決定",
        },
        "events": [
            ("2026-02-28", "米国・イスラエルのイラン攻撃でホルムズ海峡が事実上封鎖"),
            ("2026-04-08", "米国とイランの停戦合意"),
            ("2026-05-14", "ENEOSがシェブロンのアジア燃料油事業の買収を契約"),
            ("2026-08-07", "INPEXが中間決算を発表、通期予想を上方修正し増配"),
            ("2026-10-29", "東京ガス・大阪ガス・関西電力が中間決算を発表"),
            ("2026-11-11", "ENEOSが中間決算を発表。上方修正と再エネの減損"),
            ("2026-11-12", "INPEXが第3四半期決算を発表、通期予想を上方修正"),
        ],
        "sources": [
            ("INPEX 第3四半期決算の解説（タグの株ブログ）", "https://kabu.tagu-blog.com/inpex-q3-2026-record-profit-dividend-cash-allocation/"),
            ("INPEX 半期報告書", "https://www.inpex.com/ir/library/upload/securities20260810.pdf"),
            ("ENEOS 中間決算（マイナビニュース）", "https://news.mynavi.jp/techplus/article/20261113-5310801/"),
            ("ENEOS 企業分析（KabuGraph）", "https://www.kabugraph.com/articles/eneos-5020-analysis"),
            ("東京ガス 中間決算短信", "https://www.tokyo-gas.co.jp/news/press/20261029-01.pdf"),
            ("大阪ガス 中間決算", "https://www.osakagas.co.jp/company/press/pr2026/__icsFiles/afieldfile/2026/10/29/261029_2_2.pdf"),
            ("関西電力 中間決算", "https://www.kepco.co.jp/corporate/pr/2026/pdf/20261029_3j.pdf"),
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
def show_table(by_company: pd.DataFrame):
    """列が会社の表。4社以上は会社を縦に並べ、横にスクロールできる表にする（スマホ対策）"""
    if by_company.shape[1] <= 3:
        st.table(by_company)
    else:
        st.dataframe(by_company.T, use_container_width=True)


def show_notes(ind: dict):
    st.caption(f"この部分の数字: {ind['as_of']}。自動では更新されません。")
    st.subheader("ひとことで言うと")
    items = list(ind["profiles"].items())
    for i in range(0, len(items), 3):
        for col, (name, text) in zip(st.columns(3), items[i:i + 3]):
            col.markdown(f"**{name}**\n\n{text}")

    if "changes" in ind:
        show_changes(ind)
    else:
        show_segments(ind)
    show_table(ind["facts"])
    st.caption(ind["fact_note"])

    st.subheader("面接で使える3つの論点")
    for i, (title, body, question) in enumerate(ind["points"], 1):
        with st.expander(f"{i}. {title}", expanded=i == 1):
            st.markdown(f"{body}\n\n**逆質問の例:** {question}")
    with st.expander("用語"):
        st.markdown("\n".join(f"- **{k}**: {v}" for k, v in ind["terms"].items()))


def show_changes(ind: dict):
    """事業ごとの利益の増減（会社の事業が違いすぎて、割合では比べられない業界向け）"""
    st.subheader(ind["change_title"])
    rows = ind["changes"]
    fig = go.Figure(go.Bar(
        y=[f"<b>{c}</b><br>{b}" for c, b, _ in rows], x=[v for *_, v in rows], orientation="h",
        marker_color=[UP_COLOR if v > 0 else DOWN_COLOR for *_, v in rows],
        text=[f"{v:+,}" for *_, v in rows], textposition="outside", cliponaxis=False,
        hovertemplate="%{y}<br>%{x:+,}億円<extra></extra>"))
    edge = max(abs(v) for *_, v in rows) * 1.75  # 棒の外に数字を置く余白
    fig.update_layout(height=30 + 42 * len(rows), margin=dict(l=0, r=0, t=10, b=0), yaxis_autorange="reversed",
                      xaxis=dict(range=[-edge, edge], showticklabels=False))
    st.plotly_chart(fig, use_container_width=True, key="research_changes")
    st.caption("前年の同じ期間と比べて、増えた・減った利益（億円）。" + ind["change_note"])


def show_segments(ind: dict):
    st.subheader("どの事業で稼いでいるか")
    fig = go.Figure()
    segs = list(next(iter(ind["segments"].values())))
    for seg, color in zip(segs, SEG_COLORS):
        vals = {n: s[seg] for n, s in ind["segments"].items()}
        total = {n: sum(v for v in s.values() if v) for n, s in ind["segments"].items()}
        share = [100 * v / total[n] if v else None for n, v in vals.items()]
        fig.add_bar(y=list(vals), x=share, name=seg, orientation="h", marker_color=color,
                    text=[f"{s:.0f}%" if s else "" for s in share], textposition="inside", textangle=0,
                    customdata=[v or 0 for v in vals.values()],
                    hovertemplate="%{y} " + seg + "<br>%{customdata:,}億円（%{x:.1f}%）<extra></extra>")
    fig.update_layout(barmode="stack", height=120 + 50 * len(ind["segments"]), margin=dict(l=0, r=0, t=10, b=0), xaxis_ticksuffix="%",
                      yaxis_autorange="reversed", legend=dict(orientation="h", traceorder="normal", y=-0.2))
    st.plotly_chart(fig, use_container_width=True, key="research_segments")
    st.caption(ind["segment_title"] + ind["segment_note"])


def show_live(names: dict, events: list, fundamentals, fmt):
    st.subheader("今の株価と財務")
    rows, values, trends, bad = [], [], {}, []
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
        values.append((n, f.get("per"), f.get("pbr")))
        rows.append({"企業": n, "PER": f.get("per"), "PBR": f.get("pbr"), "配当利回り(%)": f.get("div"), **extra})
    for b in bad:
        st.warning(b)
    df = pd.DataFrame(rows).set_index("企業")
    for c in df.columns:
        d = 0 if "億円" in c else 1
        if c != "決算期":
            df[c] = [("—" if v is None or pd.isna(v) else f"{v:,.{d}f}") for v in df[c]]
    show_table(df.fillna("—").T)
    st.caption("Yahoo Financeの数字。ROEは「純利益÷期末の自己資本」で計算した簡易版で、会社の発表とは少しずれます。")

    st.subheader("割安マップ")
    show_value_map(pd.DataFrame(values, columns=["企業", "PER", "PBR"]), "research")

    if trends:
        st.subheader("純利益の移り変わり（億円）")
        fig = go.Figure()
        for (n, a), c in zip(trends.items(), COLORS):
            fig.add_bar(x=[f"{d.year - (d.month <= 3)}年度" for d in a.index], y=a["純利益"], name=n, marker_color=c,
                        hovertemplate="%{x} " + n + "<br>%{y:,.0f}億円<extra></extra>")
        fig.update_layout(barmode="group", height=320, margin=dict(l=0, r=0, t=10, b=0), yaxis_tickformat=",",
                          xaxis=dict(type="category", categoryorder="category ascending"), legend=dict(orientation="h", y=-0.15))
        st.plotly_chart(fig, use_container_width=True, key="research_profit")
        st.caption("2025年度は、3月決算の会社なら2026年3月期、12月決算の会社なら2025年12月期です。")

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
