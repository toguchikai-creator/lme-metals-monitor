"""毎日：最新の為替レート（USD/JPY、GBP/JPY、GBP/USD）を取得して data/fx.json に保存する。

取得元: Frankfurter（欧州中央銀行の参照レートを配信する無料API、キー不要）
  https://api.frankfurter.dev/v1/latest?base=USD&symbols=JPY,GBP
  応答例（2026-12-07 に実際に取得して確認）:
    {"amount":1.0,"base":"USD","date":"2026-12-04","rates":{"GBP":0.77227,"JPY":161.05}}
- ECBの参照レートは平日1回（日本時間の深夜）の公表。LMEの公式換算レートとは別物
- 履歴は持たず、最新の1件だけを上書き保存する
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
FX_JSON = ROOT / "data" / "fx.json"
API_URL = "https://api.frankfurter.dev/v1/latest"
USER_AGENT = "lme-metals-monitor/1.0 (personal use; daily FX rate)"


def main():
    try:
        resp = requests.get(API_URL, params={"base": "USD", "symbols": "JPY,GBP"},
                            headers={"User-Agent": USER_AGENT}, timeout=30)
        resp.raise_for_status()
        body = resp.json()
        jpy, gbp = float(body["rates"]["JPY"]), float(body["rates"]["GBP"])
        if jpy <= 0 or gbp <= 0:
            raise ValueError(f"レートが不正です: {body['rates']}")
    except Exception as e:
        # 失敗しても前回の fx.json は残すので、画面は前回のレートで表示を続ける
        print(f"[失敗] 為替レートの取得: {e}", file=sys.stderr)
        sys.exit(1)

    fx = {
        "date": body["date"],                 # レートの基準日（ECB公表日）
        "usdjpy": round(jpy, 2),              # 1ドル = 何円
        "gbpjpy": round(jpy / gbp, 2),        # 1ポンド = 何円（画面に表示）
        "gbpusd": round(1 / gbp, 4),          # 1ポンド = 何ドル（GBP建価格の換算に使う。APIは 1ドル = 何ポンド で返す）
        "source": "ECB reference rates (Frankfurter)",
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    FX_JSON.parent.mkdir(parents=True, exist_ok=True)
    FX_JSON.write_text(json.dumps(fx, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"為替 {fx['date']}: USD/JPY {fx['usdjpy']} / GBP/JPY {fx['gbpjpy']} / GBP/USD {fx['gbpusd']}")


if __name__ == "__main__":
    main()
