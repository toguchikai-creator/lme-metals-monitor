"""毎日：為替レートを取得して保存する。

- data/fx.json         最新の1件（USD/JPY、GBP/JPY、GBP/USD）。画面の為替レート欄に使う
- data/fx_history.csv  日ごとの GBP/USD（date,gbpusd）。GBP建の価格・騰落率・チャートの換算に使う

取得元: Frankfurter（欧州中央銀行の参照レートを配信する無料API、キー不要）
  https://api.frankfurter.dev/v1/2026-11-25..?base=USD&symbols=JPY,GBP
  応答例（2026-12-07 に実際に取得して確認）:
    {"amount":1.0,"base":"USD","start_date":"2026-11-25","end_date":"2026-12-04",
     "rates":{"2026-11-25":{"GBP":0.76571,"JPY":159.32}, ...}}
- ECBの参照レートは平日1回（日本時間の深夜）の公表。LMEの公式換算レートとは別物
- 履歴が無いとき（初回）は 2020-12-01 以降をまとめて取得する。以後は最後の日付から先だけを取る
  （1回のリクエストで済み、実行を休んだ日があっても自動で埋まる）
"""

import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
FX_JSON = ROOT / "data" / "fx.json"
FX_HISTORY_CSV = ROOT / "data" / "fx_history.csv"
API_URL = "https://api.frankfurter.dev/v1/{start}.."
USER_AGENT = "lme-metals-monitor/1.0 (personal use; daily FX rate)"
HISTORY_START = "2020-12-01"  # 価格データ（2021-01〜）より少し前から


def load_history():
    if not FX_HISTORY_CSV.exists():
        return {}
    with FX_HISTORY_CSV.open(newline="", encoding="utf-8") as f:
        return {r["date"]: r["gbpusd"] for r in csv.DictReader(f)}


def main():
    history = load_history()
    start = max(history) if history else HISTORY_START
    try:
        resp = requests.get(API_URL.format(start=start), params={"base": "USD", "symbols": "JPY,GBP"},
                            headers={"User-Agent": USER_AGENT}, timeout=30)
        resp.raise_for_status()
        rates = resp.json()["rates"]
        if not rates:
            raise ValueError("レートが1件も返ってきませんでした")
        for day, r in rates.items():
            if float(r["JPY"]) <= 0 or float(r["GBP"]) <= 0:
                raise ValueError(f"レートが不正です: {day} {r}")
    except Exception as e:
        # 失敗しても前回のファイルは残すので、画面は前回のレートで表示を続ける
        print(f"[失敗] 為替レートの取得: {e}", file=sys.stderr)
        sys.exit(1)

    # 履歴に追記（APIは 1ドル = 何ポンド で返すので逆数にする）
    added = 0
    for day, r in rates.items():
        added += day not in history
        history[day] = f"{1 / float(r['GBP']):.5f}"
    FX_HISTORY_CSV.parent.mkdir(parents=True, exist_ok=True)
    with FX_HISTORY_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["date", "gbpusd"])
        w.writerows(sorted(history.items()))

    # 最新の1件
    latest = max(rates)
    jpy, gbp = float(rates[latest]["JPY"]), float(rates[latest]["GBP"])
    fx = {
        "date": latest,                       # レートの基準日（ECB公表日）
        "usdjpy": round(jpy, 2),              # 1ドル = 何円
        "gbpjpy": round(jpy / gbp, 2),        # 1ポンド = 何円
        "gbpusd": round(1 / gbp, 4),          # 1ポンド = 何ドル
        "source": "ECB reference rates (Frankfurter)",
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    FX_JSON.write_text(json.dumps(fx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"為替 {fx['date']}: USD/JPY {fx['usdjpy']} / GBP/JPY {fx['gbpjpy']} / GBP/USD {fx['gbpusd']}"
          f"（履歴 新規{added}件・合計{len(history)}件）")


if __name__ == "__main__":
    main()
