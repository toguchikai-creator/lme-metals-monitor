"""表示用JSON（docs/data/site_data.json）を生成する。

入力: data/prices.csv, data/stocks.csv, data/news.json, data/fx.json, data/fx_history.csv
出力: 価格一覧（騰落率・GBP換算つき）、為替レート、チャート用の時系列、セクション別のニュース
"""

import csv
import json
from bisect import bisect_right
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRICES_CSV = ROOT / "data" / "prices.csv"
STOCKS_CSV = ROOT / "data" / "stocks.csv"
NEWS_JSON = ROOT / "data" / "news.json"
FX_JSON = ROOT / "data" / "fx.json"
FX_HISTORY_CSV = ROOT / "data" / "fx_history.csv"
OUT_JSON = ROOT / "docs" / "data" / "site_data.json"

JST = timezone(timedelta(hours=9))

# 表示順と日本語名
METALS = [
    ("copper", "銅", "Copper"),
    ("aluminium", "アルミニウム", "Aluminium"),
    ("nickel", "ニッケル", "Nickel"),
    ("zinc", "亜鉛", "Zinc"),
    ("tin", "スズ", "Tin"),
    ("lead", "鉛", "Lead"),
]

NEWS_DAYS = 7           # 画面に出すニュースの期間
NEWS_PER_SECTION = 15   # セクションごとの最大件数
IMPORTANCE_ORDER = {"高": 0, "中": 1, "低": 2}


def shift_months(d, months):
    """月単位でさかのぼる。存在しない日（3/31 → 2/31 など）は月末に丸める。"""
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    return date(y, m + 1, min(d.day, monthrange(y, m + 1)[1]))


def base_dates(as_of, prev_day):
    """各期間の比較基準日。1日は前営業日、それ以外は暦でさかのぼる。"""
    return {
        "1d": prev_day,
        "1w": as_of - timedelta(days=7),
        "1m": shift_months(as_of, 1),
        "1y": shift_months(as_of, 12),
        "3y": shift_months(as_of, 36),
        "5y": shift_months(as_of, 60),
    }


def pct_change(dates, values, as_of, target):
    """基準日以前で最も近い営業日の現物価格と比べた騰落率（%）。データ不足なら None。"""
    if target is None or target < dates[0]:
        return None
    i = bisect_right(dates, target) - 1
    base = values[i]
    return round((values[-1] / base - 1) * 100, 2) if base else None


def load_prices():
    series = {key: [] for key, _, _ in METALS}
    with PRICES_CSV.open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["metal"] in series and r["cash"]:
                series[r["metal"]].append((date.fromisoformat(r["date"]), float(r["cash"]),
                                           float(r["three_month"]) if r["three_month"] else None))
    for rows in series.values():
        rows.sort()
    return series


def load_stocks():
    stocks = {}
    if STOCKS_CSV.exists():
        with STOCKS_CSV.open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                stocks.setdefault(r["metal"], []).append((r["date"], float(r["stock"])))
    for rows in stocks.values():
        rows.sort()
    return stocks


def load_fx():
    """最新の為替レート（update_fx.py が保存したもの）。無ければ None。"""
    if not FX_JSON.exists():
        return None
    fx = json.loads(FX_JSON.read_text(encoding="utf-8"))
    # gbpjpy は後から追加した項目なので、古い fx.json に無ければ掛け算で求める
    gbpjpy = fx.get("gbpjpy") or round(fx["usdjpy"] * fx["gbpusd"], 2)
    return {"date": fx["date"], "usdjpy": fx["usdjpy"], "gbpjpy": gbpjpy, "gbpusd": fx["gbpusd"]}


def load_fx_history():
    """日ごとの GBP/USD（update_fx.py が保存したもの）。無ければ空。"""
    if not FX_HISTORY_CSV.exists():
        return [], []
    with FX_HISTORY_CSV.open(encoding="utf-8") as f:
        rows = sorted((date.fromisoformat(r["date"]), float(r["gbpusd"])) for r in csv.DictReader(f))
    return [r[0] for r in rows], [r[1] for r in rows]


def gbpusd_on(fx_dates, fx_rates, day):
    """その日の GBP/USD。為替の無い日（欧州の祝日など）は直前の営業日のレートを使う。"""
    i = bisect_right(fx_dates, day) - 1
    return fx_rates[i] if i >= 0 else None


def build_gbp(dates, cash, three_month_last, changes_base, fx_dates, fx_rates):
    """GBP建の現物・3カ月物・騰落率・チャート用の時系列。為替履歴が足りなければ None。"""
    rates = [gbpusd_on(fx_dates, fx_rates, d) for d in dates]
    if not fx_dates or any(r is None for r in rates):
        return None, None
    cash_gbp = [round(c / r, 2) for c, r in zip(cash, rates)]
    table = {
        "cash": cash_gbp[-1],
        "three_month": round(three_month_last / rates[-1], 2) if three_month_last is not None else None,
        "changes": {p: pct_change(dates, cash_gbp, dates[-1], t) for p, t in changes_base.items()},
    }
    return table, cash_gbp


def build_metals(series, stocks, fx_dates, fx_rates):
    table, chart = [], {}
    for key, name_ja, name_en in METALS:
        rows = series[key]
        dates = [r[0] for r in rows]
        cash = [r[1] for r in rows]
        as_of = dates[-1]
        prev = dates[-2] if len(dates) > 1 else None
        bases = base_dates(as_of, prev)
        changes = {p: pct_change(dates, cash, as_of, t) for p, t in bases.items()}
        gbp, cash_gbp = build_gbp(dates, cash, rows[-1][2], bases, fx_dates, fx_rates)

        st = stocks.get(key, [])
        table.append({
            "key": key, "name_ja": name_ja, "name_en": name_en,
            "date": as_of.isoformat(),
            "cash": cash[-1], "three_month": rows[-1][2],
            "stock": st[-1][1] if st else None,
            "stock_change": st[-1][1] - st[-2][1] if len(st) > 1 else None,
            "changes": changes,
            "gbp": gbp,   # GBP建（各日の GBP/USD で換算した参考値）。為替履歴が無ければ None
        })
        chart[key] = {"dates": [d.isoformat() for d in dates], "cash": cash}
        if cash_gbp:
            chart[key]["cash_gbp"] = cash_gbp
    return table, chart


def build_news():
    if not NEWS_JSON.exists():
        return {"nickel": [], "nonferrous": []}
    articles = json.loads(NEWS_JSON.read_text(encoding="utf-8"))["articles"]
    cutoff = (datetime.now(timezone.utc) - timedelta(days=NEWS_DAYS)).isoformat()
    sections = {"nickel": [], "nonferrous": []}
    for a in articles:
        if a["published"] < cutoff:
            continue
        # Claudeが付けたカテゴリを優先し、「その他」は検索クエリのセクションに入れる
        if a["category"] == "ニッケル":
            section = "nickel"
        elif a["category"] in ("銅", "アルミ"):
            section = "nonferrous"
        else:
            section = a["section"]
        sections[section].append({
            "title_ja": a["title_ja"], "summary_ja": a["summary_ja"], "title_en": a["title"],
            "source": a["source"], "link": a["link"], "published": a["published"],
            "category": a["category"], "importance": a["importance"],
        })
    for items in sections.values():
        items.sort(key=lambda a: a["published"], reverse=True)          # 新しい順
        items.sort(key=lambda a: IMPORTANCE_ORDER.get(a["importance"], 9))  # 重要度「高」を上に（安定ソート）
        del items[NEWS_PER_SECTION:]
    return sections


def main():
    table, chart = build_metals(load_prices(), load_stocks(), *load_fx_history())
    data = {
        "generated_at": datetime.now(JST).strftime("%Y-%m-%d %H:%M"),
        "as_of": max(m["date"] for m in table),
        "metals": table,
        "chart": chart,
        "fx": load_fx(),
        "news": build_news(),
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    n_news = sum(len(v) for v in data["news"].values())
    print(f"出力: {OUT_JSON.relative_to(ROOT)}（{OUT_JSON.stat().st_size // 1024} KB, 基準日 {data['as_of']}, ニュース {n_news} 件）")


if __name__ == "__main__":
    main()
