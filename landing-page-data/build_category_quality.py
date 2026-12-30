#!/usr/bin/env python3
"""Build a compact category-page quality and product-recommendation snapshot.

Run from landing-page-data after aggregate_detail.py and update_pdp.py:
    python3 -B build_category_quality.py
"""
import csv
from datetime import date, datetime, timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
DEFAULT_PRODUCT_RULES = {
    "min_avg_weekly_active_users": 20,
    "min_views": 30,
    "min_cart_intensity": 2.0,
    "max_bounce_rate": 40.0,
    "min_category_clicks": 3,
    "top_n": 10,
}
MIN_PAGE_SESSIONS = 30
WINDOW_SIZE = 4


def number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if value == value and abs(value) != float("inf") else None


def parse_percent(value):
    if value is None:
        return None
    text = str(value).strip().replace(",", "").replace("%", "")
    if not text:
        return None
    return number(text)


def page_identity(path):
    path = (path or "").strip()
    if path.startswith("/collections/"):
        return path.rsplit("/", 1)[-1], "collection"
    if path.startswith("/pages/"):
        return path.rsplit("/", 1)[-1], "content"
    if path == "/linkdolls.com":
        return "linkdolls.com", "homepage"
    return path.strip("/") or "unknown", "other"


def read_page_targets(path):
    result = {}
    if not path.exists():
        return result
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            slug, page_type = page_identity(row.get("着陆页", ""))
            if slug == "unknown":
                continue
            result[slug] = {
                "path": (row.get("着陆页") or "").strip(),
                "pageType": page_type,
                "owner": (row.get("负责人") or "-").strip() or "-",
                "q4ConversionTarget": parse_percent(row.get("q4转化率")),
            }
    return result


def week_date(week):
    try:
        return week.split("_", 1)[1]
    except (AttributeError, IndexError):
        return ""


def sort_weeks(weeks):
    return sorted(set(weeks), key=week_date)


def percentile(values, fraction):
    values = sorted(v for v in values if number(v) is not None)
    if not values:
        return None
    if len(values) == 1:
        return round(values[0], 4)
    position = (len(values) - 1) * fraction
    low = int(position)
    high = min(low + 1, len(values) - 1)
    weight = position - low
    return round(values[low] * (1 - weight) + values[high] * weight, 4)


def page_week_metrics(record):
    record = record or {}
    ga4 = record.get("ga4") or {}
    landing = record.get("landingPage") or {}
    missing = []
    active_users = number(ga4.get("activeUsers"))
    if ga4.get("available") is False or active_users is None:
        missing.append("GA4 活跃用户")
    required = ("sessions", "addToCart", "purchase", "bounceRate")
    if landing.get("available") is False:
        missing.append(landing.get("reason") or "着陆页访问数据")
    for key in required:
        if number(landing.get(key)) is None or key in (landing.get("missingFields") or {}):
            label = {
                "sessions": "访问次数", "addToCart": "加购访问",
                "purchase": "完成结账访问", "bounceRate": "跳出率",
            }[key]
            missing.append(label)
    sessions = number(landing.get("sessions"))
    adds = number(landing.get("addToCart"))
    purchases = number(landing.get("purchase"))
    bounce = number(landing.get("bounceRate"))
    available = not missing
    return {
        "week": record.get("weekFolder", ""),
        "available": available,
        "missing": list(dict.fromkeys(missing)),
        "activeUsers": active_users,
        "sessions": sessions,
        "addToCartSessions": adds,
        "purchaseSessions": purchases,
        "addToCartRate": (adds / sessions * 100) if available and sessions > 0 else None,
        "conversionRate": (purchases / sessions * 100) if available and sessions > 0 else None,
        "bounceRate": (bounce * 100) if available else None,
    }


def aggregate_page(weekly):
    available = [item for item in weekly if item["available"]]
    sessions = sum(item["sessions"] for item in available)
    adds = sum(item["addToCartSessions"] for item in available)
    purchases = sum(item["purchaseSessions"] for item in available)
    bounce_weight = sum(item["bounceRate"] * item["sessions"] for item in available)
    return {
        "coverage": len(available),
        "windowWeeks": len(weekly),
        "sessions": sessions if available else None,
        "activeUsersAvg": (
            sum(item["activeUsers"] for item in available) / len(available)
            if available else None
        ),
        "addToCartSessions": adds if available else None,
        "purchaseSessions": purchases if available else None,
        "addToCartRate": adds / sessions * 100 if sessions > 0 else None,
        "conversionRate": purchases / sessions * 100 if sessions > 0 else None,
        "bounceRate": bounce_weight / sessions if sessions > 0 else None,
        "complete": len(available) == len(weekly) and bool(weekly),
        "missing": [
            f'{item["week"]}: {", ".join(item["missing"])}'
            for item in weekly if not item["available"]
        ],
    }


def product_percentile(values, value):
    clean = [v for v in values if number(v) is not None]
    if not clean:
        return 50.0
    return sum(1 for v in clean if v <= value) / len(clean) * 100


def category_products(slug, products, product_week_index, window_dates):
    candidates = []
    for product in products:
        source = next(
            (item for item in (product.get("trafficSources") or [])
             if item.get("slug") == slug and number(item.get("clicks")) and item.get("clicks") > 0),
            None,
        )
        if not source:
            continue
        indexes = [product_week_index.get(day) for day in window_dates]
        present = [index for index in indexes if index is not None]
        views_values = product.get("weeklyViews") or []
        users_values = product.get("weeklyUsers") or []
        carts_values = product.get("weeklyCarts") or []
        bounce_values = product.get("weeklyBounce") or []
        source_values = source.get("weeklyClicks") or []

        def at(values, index):
            return number(values[index]) if index is not None and index < len(values) else 0.0

        views = sum(at(views_values, index) for index in present)
        users = sum(at(users_values, index) for index in present)
        carts = sum(at(carts_values, index) for index in present)
        bounce_weight = sum(
            at(bounce_values, index) * at(views_values, index) for index in present
        )
        source_clicks = sum(at(source_values, index) for index in present)
        bounce = bounce_weight / views if views > 0 else None
        cart_intensity = carts / views * 100 if views > 0 else None
        active_users_avg = users / len(window_dates) if window_dates else None
        candidates.append({
            "code": str(product.get("code") or ""),
            "name": str(product.get("name") or product.get("code") or ""),
            "activeUsersAvg": round(active_users_avg, 2) if active_users_avg is not None else None,
            "views": int(views),
            "cartAdds": int(carts),
            "cartIntensity": round(cart_intensity, 2) if cart_intensity is not None else None,
            "bounceRate": round(bounce, 2) if bounce is not None else None,
            "categoryClicks": int(source_clicks),
            "categoryClicksTotal": int(number(source.get("clicks")) or 0),
            "windowCoverage": len(present),
        })

    active_values = [x["activeUsersAvg"] for x in candidates if x["activeUsersAvg"] is not None]
    cart_values = [x["cartIntensity"] for x in candidates if x["cartIntensity"] is not None]
    bounce_values = [x["bounceRate"] for x in candidates if x["bounceRate"] is not None]
    click_values = [x["categoryClicks"] for x in candidates]
    for item in candidates:
        active_rank = product_percentile(active_values, item["activeUsersAvg"] or 0)
        cart_rank = product_percentile(cart_values, item["cartIntensity"] or 0)
        bounce_rank = 100 - product_percentile(bounce_values, item["bounceRate"] or 100)
        click_rank = product_percentile(click_values, item["categoryClicks"])
        item["score"] = round(
            active_rank * 0.30 + cart_rank * 0.35 + bounce_rank * 0.20 + click_rank * 0.15,
            1,
        )
        item["qualified"] = (
            item["windowCoverage"] == len(window_dates)
            and item["activeUsersAvg"] is not None
            and item["activeUsersAvg"] >= DEFAULT_PRODUCT_RULES["min_avg_weekly_active_users"]
            and item["views"] >= DEFAULT_PRODUCT_RULES["min_views"]
            and item["cartIntensity"] is not None
            and item["cartIntensity"] >= DEFAULT_PRODUCT_RULES["min_cart_intensity"]
            and item["bounceRate"] is not None
            and item["bounceRate"] <= DEFAULT_PRODUCT_RULES["max_bounce_rate"]
            and item["categoryClicks"] >= DEFAULT_PRODUCT_RULES["min_category_clicks"]
        )
        reasons = []
        if item["windowCoverage"] != len(window_dates):
            reasons.append("产品周数据不完整")
        if item["activeUsersAvg"] is None or item["activeUsersAvg"] < DEFAULT_PRODUCT_RULES["min_avg_weekly_active_users"]:
            reasons.append("周均活跃用户不足")
        if item["views"] < DEFAULT_PRODUCT_RULES["min_views"]:
            reasons.append("商品浏览样本不足")
        if item["cartIntensity"] is None or item["cartIntensity"] < DEFAULT_PRODUCT_RULES["min_cart_intensity"]:
            reasons.append("加购强度未达标")
        if item["bounceRate"] is None or item["bounceRate"] > DEFAULT_PRODUCT_RULES["max_bounce_rate"]:
            reasons.append("商品跳出率偏高")
        if item["categoryClicks"] < DEFAULT_PRODUCT_RULES["min_category_clicks"]:
            reasons.append("该分类页近期点击证据不足")
        item["reasons"] = reasons
    candidates.sort(
        key=lambda x: (
            bool(x["qualified"]), x["score"], x["categoryClicks"],
            x["activeUsersAvg"] or 0,
        ),
        reverse=True,
    )
    return candidates


def build_quality_data(detail, pdp, target_rows, generated_at=None, preview=False, preview_note=""):
    data = detail.get("data") or {}
    config = detail.get("config") or {}
    page_targets = {}
    for row in target_rows:
        slug, page_type = page_identity(row.get("着陆页", ""))
        if slug == "unknown":
            continue
        page_targets[slug] = {
            "path": (row.get("着陆页") or "").strip(),
            "pageType": page_type,
            "owner": (row.get("负责人") or config.get(slug, {}).get("owner") or "-").strip() or "-",
            "q4ConversionTarget": parse_percent(row.get("q4转化率")),
        }

    detail_weeks = sort_weeks(detail.get("stats", {}).get("weeks") or [])
    pdp_week_starts = pdp.get("weekStarts") or []
    pdp_week_index = {day: index for index, day in enumerate(pdp_week_starts)}
    common_weeks = [week for week in detail_weeks if week_date(week) in pdp_week_index]
    window_weeks = common_weeks[-WINDOW_SIZE:]
    window_dates = [week_date(week) for week in window_weeks]
    if not window_weeks:
        raise ValueError("分类页和商品数据没有共同可用周，无法生成质量监控")
    latest_week = window_weeks[-1]
    products = pdp.get("products") or []
    categories = []
    other_pages = []

    for slug, cfg in config.items():
        target = page_targets.get(slug, {})
        page_type = target.get("pageType") or ("collection" if slug in data else "other")
        path = target.get("path") or (f"/collections/{slug}" if page_type == "collection" else "")
        weekly = [
            page_week_metrics((data.get(slug) or {}).get(week))
            for week in window_weeks
        ]
        rolling = aggregate_page(weekly)
        item = {
            "slug": slug,
            "path": path,
            "pageType": page_type,
            "owner": target.get("owner") or cfg.get("owner") or "-",
            "q4ConversionTarget": target.get("q4ConversionTarget"),
            "latest": weekly[-1],
            "rolling4w": rolling,
            "monthly": {
                **rolling,
                "basis": "rolling_4_complete_weeks",
                "label": "近4个完整周（28天滚动窗口）",
            },
            "weekly": weekly,
        }
        if page_type == "collection":
            item["products"] = category_products(slug, products, pdp_week_index, window_dates)
            qualified = [p for p in item["products"] if p["qualified"]]
            item["qualifiedProductCount"] = len(qualified)
            item["recommendations"] = qualified[:DEFAULT_PRODUCT_RULES["top_n"]]
            item["recommendationCount"] = len(item["recommendations"])
            item["nearMisses"] = (
                [p for p in item["products"] if not p["qualified"]][:3]
                if len(item["recommendations"]) < DEFAULT_PRODUCT_RULES["top_n"] else []
            )
            categories.append(item)
        else:
            other_pages.append(item)

    benchmark_pool = [
        item["rolling4w"] for item in categories
        if item["rolling4w"]["complete"]
        and (item["rolling4w"]["sessions"] or 0) >= MIN_PAGE_SESSIONS
    ]
    active_p25 = percentile([x["activeUsersAvg"] for x in benchmark_pool], 0.25)
    cart_median = percentile([x["addToCartRate"] for x in benchmark_pool], 0.50)
    bounce_p75 = percentile([x["bounceRate"] for x in benchmark_pool], 0.75)
    conversion_median = percentile([x["conversionRate"] for x in benchmark_pool], 0.50)
    benchmarks = {
        "activeUsersP25": active_p25,
        "addToCartRateMedian": cart_median,
        "bounceRateP75": bounce_p75,
        "conversionRateMedian": conversion_median,
        "eligibleCollectionPages": len(benchmark_pool),
        "minSessions": MIN_PAGE_SESSIONS,
        "windowWeeks": WINDOW_SIZE,
    }

    for item in categories:
        metric = item["rolling4w"]
        failures = []
        insufficient = (
            not metric["complete"]
            or metric["coverage"] < WINDOW_SIZE
            or (metric["sessions"] or 0) < MIN_PAGE_SESSIONS
            or metric["activeUsersAvg"] is None
        )
        if not insufficient:
            if active_p25 is not None and metric["activeUsersAvg"] < active_p25:
                failures.append({
                    "key": "activeUsers", "label": "活跃用户偏低",
                    "value": metric["activeUsersAvg"], "threshold": active_p25,
                    "detail": f'近4周周均活跃用户低于同类页 P25（{active_p25:.1f}）',
                })
            if cart_median is not None and metric["addToCartRate"] < cart_median:
                failures.append({
                    "key": "addToCartRate", "label": "加购率偏低",
                    "value": metric["addToCartRate"], "threshold": cart_median,
                    "detail": f'加购率低于同类页中位数（{cart_median:.2f}%）',
                })
            target = item.get("q4ConversionTarget")
            if target is not None and metric["conversionRate"] < target:
                failures.append({
                    "key": "conversionRate", "label": "转化未达目标",
                    "value": metric["conversionRate"], "threshold": target,
                    "detail": f'转化率低于 Q4 目标（{target:.2f}%）',
                })
            if bounce_p75 is not None and metric["bounceRate"] > bounce_p75:
                failures.append({
                    "key": "bounceRate", "label": "跳出率偏高",
                    "value": metric["bounceRate"], "threshold": bounce_p75,
                    "detail": f'跳出率高于同类页 P75（{bounce_p75:.1f}%）',
                })
        item["failures"] = failures
        item["status"] = (
            "数据不足" if insufficient else
            "不合格" if len(failures) >= 2 else
            "关注" if len(failures) == 1 else
            "达标"
        )
        item["severity"] = "严重" if len(failures) >= 3 else (
            "警示" if len(failures) >= 2 else "提醒" if failures else "正常"
        )

        monthly_alerts = []
        if insufficient:
            monthly_status = "数据不足"
        else:
            if cart_median is not None and metric["addToCartRate"] < cart_median:
                monthly_alerts.append({
                    "key": "addToCartRate",
                    "label": "月度加购率偏低",
                    "value": metric["addToCartRate"],
                    "threshold": cart_median,
                    "detail": f'近4周加购率低于同类分类页中位数（{cart_median:.2f}%）',
                })
            target = item.get("q4ConversionTarget")
            if target is not None and metric["conversionRate"] < target:
                monthly_alerts.append({
                    "key": "conversionRate",
                    "label": "月度转化率未达目标",
                    "value": metric["conversionRate"],
                    "threshold": target,
                    "detail": f'近4周转化率低于该页 Q4 目标（{target:.2f}%）',
                })
            monthly_status = (
                "不合格" if len(monthly_alerts) >= 2 else
                "关注" if len(monthly_alerts) == 1 else
                "达标"
            )
        item["monthlyAlerts"] = monthly_alerts
        item["monthlyStatus"] = monthly_status

    categories.sort(key=lambda x: (
        {"不合格": 0, "关注": 1, "数据不足": 2, "达标": 3}.get(x["status"], 4),
        -len(x["failures"]),
        x["rolling4w"]["activeUsersAvg"] or 0,
    ))
    other_pages.sort(key=lambda x: x["slug"])

    data_through = date.fromisoformat(week_date(latest_week)) + timedelta(days=6)
    return {
        "schemaVersion": 1,
        "generatedAt": generated_at or datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
        "dataThrough": data_through.isoformat(),
        "latestWeek": latest_week,
        "windowWeeks": window_weeks,
        "windowLabel": f'{window_weeks[0]} – {window_weeks[-1]}',
        "preview": bool(preview),
        "previewNote": preview_note,
        "benchmarks": benchmarks,
        "monthlyBasis": "近4个完整周（28天滚动窗口）；源数据为周汇总，不能伪装成自然月日级精确值",
        "productRules": dict(DEFAULT_PRODUCT_RULES),
        "categories": categories,
        "otherPages": other_pages,
        "summary": {
            "collectionPages": len(categories),
            "unqualified": sum(1 for x in categories if x["status"] == "不合格"),
            "watch": sum(1 for x in categories if x["status"] == "关注"),
            "healthy": sum(1 for x in categories if x["status"] == "达标"),
            "insufficient": sum(1 for x in categories if x["status"] == "数据不足"),
            "qualifiedProducts": sum(x["qualifiedProductCount"] for x in categories),
            "monthlyUnqualified": sum(1 for x in categories if x["monthlyStatus"] == "不合格"),
            "monthlyWatch": sum(1 for x in categories if x["monthlyStatus"] == "关注"),
            "monthlyHealthy": sum(1 for x in categories if x["monthlyStatus"] == "达标"),
            "recommendationSlots": sum(x["recommendationCount"] for x in categories),
        },
    }


def main():
    detail_path = BASE / "dashboard_detail.json"
    pdp_path = BASE / "top50_data.json"
    target_path = BASE.parent / "config" / "target-2026.csv"
    output_path = BASE / "category_quality_data.json"
    detail = json.loads(detail_path.read_text(encoding="utf-8"))
    pdp = json.loads(pdp_path.read_text(encoding="utf-8"))
    with target_path.open("r", encoding="utf-8-sig", newline="") as handle:
        target_rows = list(csv.DictReader(handle))
    result = build_quality_data(detail, pdp, target_rows)
    output_path.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(
        f'分类页质量数据已生成：{result["latestWeek"]}，'
        f'{result["summary"]["collectionPages"]} 个分类页，'
        f'{result["summary"]["qualifiedProducts"]} 个推荐候选'
    )


if __name__ == "__main__":
    main()
