#!/usr/bin/env python3
"""Build monthly category monitoring, weekly top-10 recommendations and owner reports."""
import csv
from datetime import date, datetime, timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
RULES = {
    "min_avg_weekly_active_users": 20,
    "min_views": 20,
    "min_cart_intensity": 2.0,
    "min_orders_for_sales_badge": 1,
    "max_bounce_rate": 40.0,
    "min_category_clicks": 3,
    "top_n": 10,
}
MIN_PAGE_SESSIONS = 100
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
    return number(text) if text else None


def page_identity(path):
    path = (path or "").strip()
    if path.startswith("/collections/"):
        slug = path.rsplit("/", 1)[-1]
        # Shopify's in-stock collection has a legacy URL alias.
        if slug == "in-stock-usa-1":
            slug = "in-stock-usa"
        return slug, "collection"
    if path.startswith("/pages/"):
        return path.rsplit("/", 1)[-1], "content"
    if path in ("/", "/linkdolls.com"):
        return "linkdolls.com", "homepage"
    return path.strip("/") or "unknown", "other"


def week_date(week):
    try:
        return week.split("_", 1)[1]
    except (AttributeError, IndexError):
        return ""


def sorted_weeks(weeks):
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


def relative_change(current, previous):
    if current is None or previous is None or previous == 0:
        return None
    return (current / previous - 1) * 100


def trend_label(delta, epsilon=0.05):
    if delta is None:
        return "基准期不足"
    if delta > epsilon:
        return "上升"
    if delta < -epsilon:
        return "下降"
    return "持平"


def page_week_metrics(record, week):
    record = record or {}
    ga4 = record.get("ga4") or {}
    landing = record.get("landingPage") or {}
    missing = []
    active = number(ga4.get("activeUsers"))
    if ga4.get("available") is False or active is None:
        missing.append("GA4 活跃用户")
    required = ("sessions", "addToCart", "purchase", "bounceRate")
    if landing.get("available") is False:
        missing.append(landing.get("reason") or "着陆页访问数据")
    labels = {
        "sessions": "访问次数", "addToCart": "加购访问",
        "purchase": "完成购买访问", "bounceRate": "跳出率",
    }
    for key in required:
        if number(landing.get(key)) is None or key in (landing.get("missingFields") or {}):
            missing.append(labels[key])
    sessions = number(landing.get("sessions"))
    adds = number(landing.get("addToCart"))
    purchases = number(landing.get("purchase"))
    bounce = number(landing.get("bounceRate"))
    available = not missing
    return {
        "week": week, "available": available, "missing": list(dict.fromkeys(missing)),
        "activeUsers": active, "sessions": sessions,
        "addToCartSessions": adds, "purchaseSessions": purchases,
        "addToCartRate": adds / sessions * 100 if available and sessions > 0 else None,
        "conversionRate": purchases / sessions * 100 if available and sessions > 0 else None,
        "bounceRate": bounce * 100 if available else None,
    }


def aggregate_page(weekly):
    available = [item for item in weekly if item["available"]]
    sessions = sum(item["sessions"] for item in available)
    adds = sum(item["addToCartSessions"] for item in available)
    purchases = sum(item["purchaseSessions"] for item in available)
    bounce_weight = sum(item["bounceRate"] * item["sessions"] for item in available)
    return {
        "coverage": len(available), "windowWeeks": len(weekly),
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
    return sum(1 for v in clean if v <= value) / len(clean) * 100 if clean else 50.0


def category_products(slug, products, week_index, window_dates):
    candidates = []
    for product in products:
        source = next(
            (item for item in (product.get("trafficSources") or [])
             if item.get("slug") == slug and (number(item.get("clicks")) or 0) > 0),
            None,
        )
        if not source:
            continue
        indexes = [week_index.get(day) for day in window_dates]
        present = [index for index in indexes if index is not None]
        arrays = {
            "views": product.get("weeklyViews") or [],
            "users": product.get("weeklyUsers") or [],
            "carts": product.get("weeklyCarts") or [],
            "orders": product.get("weeklyOrderCount") or [],
            "purchased": product.get("weeklyPurchased") or [],
            "bounce": product.get("weeklyBounce") or [],
            "clicks": source.get("weeklyClicks") or [],
        }

        def at(values, index):
            return number(values[index]) if index is not None and index < len(values) else 0.0

        views = sum(at(arrays["views"], i) for i in present)
        users = sum(at(arrays["users"], i) for i in present)
        carts = sum(at(arrays["carts"], i) for i in present)
        orders = sum(at(arrays["orders"], i) for i in present)
        purchased = sum(at(arrays["purchased"], i) for i in present)
        bounce_weight = sum(at(arrays["bounce"], i) * at(arrays["views"], i) for i in present)
        clicks = sum(at(arrays["clicks"], i) for i in present)
        bounce = bounce_weight / views if views > 0 else None
        intensity = carts / views * 100 if views > 0 else None
        active_avg = users / len(window_dates) if window_dates else None
        coverage = sum(
            1 for i in indexes if i is not None
            and all(i < len(arrays[key]) for key in arrays)
        )
        weekly_metrics = []
        for day, index in zip(window_dates, indexes):
            week_available = index is not None and all(
                index < len(arrays[key]) for key in arrays
            )
            if not week_available:
                weekly_metrics.append({
                    "week": day, "available": False, "activeUsers": None,
                    "views": None, "cartAdds": None, "cartIntensity": None,
                    "bounceRate": None, "categoryClicks": None,
                })
                continue
            week_views = at(arrays["views"], index)
            week_carts = at(arrays["carts"], index)
            week_bounce = at(arrays["bounce"], index)
            week_orders = at(arrays["orders"], index)
            week_purchased = at(arrays["purchased"], index)
            weekly_metrics.append({
                "week": day,
                "available": True,
                "activeUsers": int(at(arrays["users"], index)),
                "views": int(week_views),
                "cartAdds": int(week_carts),
                "cartIntensity": (
                    round(week_carts / week_views * 100, 2)
                    if week_views > 0 else None
                ),
                "orders": int(week_orders),
                "purchasedUnits": int(week_purchased),
                "purchaseRate": (
                    round(week_orders / week_views * 100, 2)
                    if week_views > 0 else None
                ),
                "bounceRate": week_bounce if week_views > 0 else None,
                "categoryClicks": int(at(arrays["clicks"], index)),
            })
        candidates.append({
            "code": str(product.get("code") or ""),
            "name": str(product.get("name") or product.get("code") or ""),
            "activeUsersAvg": round(active_avg, 2) if active_avg is not None else None,
            "views": int(views), "cartAdds": int(carts),
            "cartIntensity": round(intensity, 2) if intensity is not None else None,
            "orders": int(orders), "purchasedUnits": int(purchased),
            "purchaseRate": round(orders / views * 100, 2) if views > 0 else None,
            "bounceRate": round(bounce, 2) if bounce is not None else None,
            "categoryClicks": int(clicks), "windowCoverage": coverage,
            "weeklyMetrics": weekly_metrics,
        })

    active_values = [x["activeUsersAvg"] for x in candidates]
    cart_values = [x["cartIntensity"] for x in candidates]
    purchase_values = [x["purchaseRate"] for x in candidates]
    bounce_values = [x["bounceRate"] for x in candidates]
    click_values = [x["categoryClicks"] for x in candidates]
    for item in candidates:
        active_rank = product_percentile(active_values, item["activeUsersAvg"] or 0)
        cart_rank = product_percentile(cart_values, item["cartIntensity"] or 0)
        purchase_rank = product_percentile(purchase_values, item["purchaseRate"] or 0)
        bounce_rank = 100 - product_percentile(bounce_values, item["bounceRate"] or 100)
        click_rank = product_percentile(click_values, item["categoryClicks"])
        item["score"] = round(
            active_rank * 0.25 + cart_rank * 0.30
            + purchase_rank * 0.25 + bounce_rank * 0.15 + click_rank * 0.05, 1
        )
        # Traffic, cart, purchase and bounce are ranking dimensions. Do not hard-exclude
        # a product solely for low conversion or zero orders; otherwise many categories
        # cannot produce a useful shortlist. Require complete data and category relevance.
        item["qualified"] = (
            item["windowCoverage"] == len(window_dates)
            and item["views"] >= RULES["min_views"]
        )
        item["salesEvidence"] = (
            "成交验证" if item["orders"] >= RULES["min_orders_for_sales_badge"]
            else "待成交验证"
        )
        reasons = []
        if item["windowCoverage"] != len(window_dates):
            reasons.append("近四周商品数据不完整")
        if item["activeUsersAvg"] is None or item["activeUsersAvg"] < RULES["min_avg_weekly_active_users"]:
            reasons.append("周均商品活跃用户不足（作为评分维度，不单独淘汰）")
        if item["views"] < RULES["min_views"]:
            reasons.append("商品浏览样本不足")
        if item["cartIntensity"] is None or item["cartIntensity"] < RULES["min_cart_intensity"]:
            reasons.append("商品加购表现偏弱（作为评分维度，不单独淘汰）")
        if item["orders"] < RULES["min_orders_for_sales_badge"]:
            reasons.append("近四周暂无成交订单（成交评分为低值）")
        if item["bounceRate"] is None or item["bounceRate"] > RULES["max_bounce_rate"]:
            reasons.append("商品跳出率偏高（作为评分维度，不单独淘汰）")
        if item["categoryClicks"] < RULES["min_category_clicks"]:
            reasons.append("该分类页近期点击证据不足")
        item["reasons"] = reasons

    candidates.sort(
        key=lambda x: (
            bool(x["qualified"]), x["score"], x["categoryClicks"],
            x["activeUsersAvg"] or 0,
        ), reverse=True,
    )
    return candidates


def product_optimization_reasons(product):
    reasons = []
    if product.get("activeUsersAvg") is None or product["activeUsersAvg"] < RULES["min_avg_weekly_active_users"]:
        reasons.append("商品流量偏低")
    if product.get("cartIntensity") is None or product["cartIntensity"] < RULES["min_cart_intensity"]:
        reasons.append("商品加购强度偏低")
    if product.get("orders", 0) < RULES["min_orders_for_sales_badge"]:
        reasons.append("近四周没有成交订单")
    if product.get("categoryClicks", 0) < RULES["min_category_clicks"]:
        reasons.append("该分类页近期点击偏低")
    if product.get("bounceRate") is None or product["bounceRate"] > RULES["max_bounce_rate"]:
        reasons.append("商品跳出率偏高")
    return reasons


def weekly_product_cohort_summary(products, week):
    metrics = [
        metric for product in products
        for metric in product.get("weeklyMetrics", [])
        if metric.get("week") == week and metric.get("available")
    ]
    views = sum(number(x.get("views")) or 0 for x in metrics)
    carts = sum(number(x.get("cartAdds")) or 0 for x in metrics)
    orders = sum(number(x.get("orders")) or 0 for x in metrics)
    purchased = sum(number(x.get("purchasedUnits")) or 0 for x in metrics)
    bounce_weight = sum(
        (number(x.get("bounceRate")) or 0) * (number(x.get("views")) or 0)
        for x in metrics
    )
    return {
        "products": len(products), "productsWithData": len(metrics),
        "activeUsersTotal": sum(number(x.get("activeUsers")) or 0 for x in metrics),
        "views": views, "cartAdds": carts,
        "cartIntensity": carts / views * 100 if views > 0 else None,
        "orders": orders, "purchasedUnits": purchased,
        "purchaseRate": orders / views * 100 if views > 0 else None,
        "bounceRate": bounce_weight / views if views > 0 else None,
    }


def build_weekly_cohort_comparison(recommendations, optimization_candidates, weeks):
    return [
        {
            "week": week,
            "recommended": weekly_product_cohort_summary(recommendations, week),
            "needsOptimization": weekly_product_cohort_summary(optimization_candidates, week),
        }
        for week in weeks
    ]


def actions_for(keys):
    mapping = {
        "activeUsers": "检查 GSC 展示、点击、关键词排名、索引状态及站内入口。",
        "addToCartRate": "检查首屏产品匹配、产品排序、价格与库存、筛选器和加购按钮可见性。",
        "conversionRate": "检查结账流程、运费与配送承诺、支付方式、优惠信息和信任内容。",
        "bounceRate": "检查搜索意图与页面内容匹配、首屏信息、移动端速度和产品相关性。",
        "data": "补齐缺失来源文件，核对页面 URL、日期范围、国家/设备过滤及导出字段。",
    }
    return list(dict.fromkeys(mapping[key] for key in keys if key in mapping))


def build_quality_data(detail, pdp, target_rows, receipt=None, generated_at=None):
    data = detail.get("data") or {}
    config = detail.get("config") or {}
    targets = {}
    for row in target_rows:
        slug, page_type = page_identity(row.get("着陆页", ""))
        if slug != "unknown":
            targets[slug] = {
                "path": (row.get("着陆页") or "").strip(),
                "pageType": page_type,
                "owner": (row.get("负责人") or config.get(slug, {}).get("owner") or "-").strip() or "-",
                "q4ConversionTarget": parse_percent(row.get("q4转化率")),
            }

    detail_weeks = sorted_weeks(detail.get("stats", {}).get("weeks") or [])
    pdp_starts = pdp.get("weekStarts") or []
    pdp_week_index = {day: index for index, day in enumerate(pdp_starts)}
    common_weeks = [week for week in detail_weeks if week_date(week) in pdp_week_index]
    if len(detail_weeks) < WINDOW_SIZE:
        raise ValueError("分类页数据共同可用周不足 4 周")
    if len(common_weeks) < WINDOW_SIZE:
        raise ValueError("分类页与商品数据共同可用周不足 4 周")

    monthly_current_weeks = detail_weeks[-WINDOW_SIZE:]
    monthly_previous_weeks = detail_weeks[-2 * WINDOW_SIZE:-WINDOW_SIZE]
    product_weeks = common_weeks[-WINDOW_SIZE:]
    product_dates = [week_date(w) for w in product_weeks]
    products = pdp.get("products") or []
    categories = []

    for slug, cfg in config.items():
        target = targets.get(slug, {})
        page_type = target.get("pageType") or ("collection" if slug in data else "other")
        if page_type != "collection":
            continue
        path = target.get("path") or f"/collections/{slug}"
        weekly = [
            page_week_metrics((data.get(slug) or {}).get(w), w)
            for w in monthly_current_weeks
        ]
        previous_weekly = [
            page_week_metrics((data.get(slug) or {}).get(w), w)
            for w in monthly_previous_weeks
        ]
        current = aggregate_page(weekly)
        previous = aggregate_page(previous_weekly)
        changes = {
            "addToCartRatePp": (
                current["addToCartRate"] - previous["addToCartRate"]
                if current["addToCartRate"] is not None and previous["addToCartRate"] is not None else None
            ),
            "conversionRatePp": (
                current["conversionRate"] - previous["conversionRate"]
                if current["conversionRate"] is not None and previous["conversionRate"] is not None else None
            ),
            "bounceRatePp": (
                current["bounceRate"] - previous["bounceRate"]
                if current["bounceRate"] is not None and previous["bounceRate"] is not None else None
            ),
            "activeUsersPct": relative_change(current["activeUsersAvg"], previous["activeUsersAvg"]),
            "addToCartRatePct": relative_change(current["addToCartRate"], previous["addToCartRate"]),
            "conversionRatePct": relative_change(current["conversionRate"], previous["conversionRate"]),
        }
        monthly = {
            **current,
            "basis": "rolling_4_complete_weeks",
            "label": "近 4 个完整周（28 天滚动窗口）",
            "previous": previous,
            "change": changes,
            "trend": {
                "addToCartRate": trend_label(changes["addToCartRatePp"], 0.05),
                "conversionRate": trend_label(changes["conversionRatePp"], 0.02),
            },
        }
        candidates = category_products(slug, products, pdp_week_index, product_dates)
        qualified = [p for p in candidates if p["qualified"]]
        recommendations = qualified[:RULES["top_n"]]
        recommended_codes = {p["code"] for p in recommendations}
        optimization_candidates = []
        for product in qualified:
            if product["code"] in recommended_codes:
                continue
            issues = product_optimization_reasons(product)
            if not issues:
                continue
            urgency = (
                (3 if product.get("bounceRate") is not None and product["bounceRate"] > RULES["max_bounce_rate"] else 0)
                + (3 if product.get("cartIntensity") is None or product["cartIntensity"] < RULES["min_cart_intensity"] else 0)
                + (2 if product.get("orders", 0) < RULES["min_orders_for_sales_badge"] else 0)
                + (1 if product.get("activeUsersAvg") is None or product["activeUsersAvg"] < RULES["min_avg_weekly_active_users"] else 0)
            )
            optimization_candidates.append({
                **product, "optimizationReasons": issues,
                "optimizationUrgency": urgency,
                "optimizationPriority": "P0" if urgency >= 5 else "P1" if urgency >= 3 else "P2",
            })
        optimization_candidates.sort(
            key=lambda p: (-p["optimizationUrgency"], -(p.get("views") or 0), p.get("score") or 0)
        )
        optimization_candidates = optimization_candidates[:RULES["top_n"]]
        item = {
            "slug": slug, "path": path, "owner": target.get("owner") or cfg.get("owner") or "-",
            "q4ConversionTarget": target.get("q4ConversionTarget"),
            "latest": weekly[-1], "weekly": weekly, "previousWeekly": previous_weekly,
            "monthly": monthly, "rolling4w": current,
            "productWindowWeeks": product_weeks,
            "candidateCount": len(candidates),
            "qualifiedProductCount": len(qualified),
            "recommendations": recommendations,
            "recommendationCount": len(recommendations),
            "optimizationCandidates": optimization_candidates,
            "optimizationCandidateCount": len(optimization_candidates),
            "weeklyCohortComparison": build_weekly_cohort_comparison(
                recommendations, optimization_candidates, product_dates
            ),
            "nearMisses": (
                [p for p in candidates if not p["qualified"]][:3]
                if len(recommendations) < RULES["top_n"] else []
            ),
        }
        categories.append(item)

    benchmark_pool = [
        x["monthly"] for x in categories
        if x["monthly"]["complete"] and (x["monthly"]["sessions"] or 0) >= MIN_PAGE_SESSIONS
    ]
    active_p25 = percentile([x["activeUsersAvg"] for x in benchmark_pool], 0.25)
    cart_median = percentile([x["addToCartRate"] for x in benchmark_pool], 0.50)
    conversion_median = percentile([x["conversionRate"] for x in benchmark_pool], 0.50)
    bounce_p75 = percentile([x["bounceRate"] for x in benchmark_pool], 0.75)
    benchmarks = {
        "activeUsersP25": active_p25, "addToCartRateMedian": cart_median,
        "conversionRateMedian": conversion_median, "bounceRateP75": bounce_p75,
        "eligibleCollectionPages": len(benchmark_pool),
        "minPageSessions": MIN_PAGE_SESSIONS, "windowWeeks": WINDOW_SIZE,
    }

    for item in categories:
        m = item["monthly"]
        insufficient = (
            not m["complete"] or (m["sessions"] or 0) < MIN_PAGE_SESSIONS
            or m["activeUsersAvg"] is None
        )
        failures = []
        monthly_alerts = []
        if not insufficient:
            if active_p25 is not None and m["activeUsersAvg"] < active_p25:
                failures.append({"key": "activeUsers", "label": "活跃用户偏低",
                                 "value": m["activeUsersAvg"], "threshold": active_p25})
            if cart_median is not None:
                reasons = []
                if m["addToCartRate"] < cart_median:
                    reasons.append("低于同类分类页中位数")
                delta = m["change"]["addToCartRatePp"]
                if delta is not None and delta <= -0.30:
                    reasons.append("较前一 28 天窗口下降至少 0.30 个百分点")
                if reasons:
                    monthly_alerts.append({
                        "key": "addToCartRate", "label": "月度加购率异常",
                        "value": m["addToCartRate"], "threshold": cart_median,
                        "changePp": delta, "reasons": reasons,
                    })
                    failures.append({"key": "addToCartRate", "label": "加购率异常",
                                     "value": m["addToCartRate"], "threshold": cart_median})
            conversion_target = item.get("q4ConversionTarget")
            target_label = "该页 Q4 目标"
            if conversion_target is None:
                conversion_target = conversion_median
                target_label = "同类页中位数"
            if conversion_target is not None:
                reasons = []
                if m["conversionRate"] < conversion_target:
                    reasons.append(f"低于{target_label}")
                delta = m["change"]["conversionRatePp"]
                if delta is not None and delta <= -0.10:
                    reasons.append("较前一 28 天窗口下降至少 0.10 个百分点")
                if reasons:
                    monthly_alerts.append({
                        "key": "conversionRate", "label": "月度转化率异常",
                        "value": m["conversionRate"], "threshold": conversion_target,
                        "changePp": delta, "reasons": reasons,
                    })
                    failures.append({"key": "conversionRate", "label": "转化率异常",
                                     "value": m["conversionRate"], "threshold": conversion_target})
            if bounce_p75 is not None and m["bounceRate"] > bounce_p75:
                failures.append({"key": "bounceRate", "label": "页面跳出率偏高",
                                 "value": m["bounceRate"], "threshold": bounce_p75})

        item["failures"] = failures
        item["monthlyAlerts"] = monthly_alerts
        item["status"] = (
            "数据不足" if insufficient else
            "不合格" if len(failures) >= 2 else
            "关注" if len(failures) == 1 else "达标"
        )
        item["monthlyStatus"] = (
            "数据不足" if insufficient else
            "不合格" if len(monthly_alerts) >= 2 else
            "关注" if len(monthly_alerts) == 1 else "达标"
        )
        keys = {x["key"] for x in failures}
        if insufficient:
            keys.add("data")
        item["recommendedActions"] = actions_for(keys)

    categories.sort(key=lambda x: (
        {"不合格": 0, "关注": 1, "数据不足": 2, "达标": 3}.get(x["monthlyStatus"], 4),
        -len(x["monthlyAlerts"]), -(x["monthly"]["sessions"] or 0),
    ))

    owners = {}
    for item in categories:
        owner = item["owner"] or "-"
        entry = owners.setdefault(owner, {
            "owner": owner, "pageCount": 0, "unqualified": 0, "watch": 0,
            "insufficient": 0, "healthy": 0, "tasks": [], "recommendationSlots": 0,
        })
        entry["pageCount"] += 1
        entry["unqualified"] += item["monthlyStatus"] == "不合格"
        entry["watch"] += item["monthlyStatus"] == "关注"
        entry["insufficient"] += item["monthlyStatus"] == "数据不足"
        entry["healthy"] += item["monthlyStatus"] == "达标"
        entry["recommendationSlots"] += item["recommendationCount"]
        if "productTasks" not in entry:
            entry["productTasks"] = []
        for product in item.get("optimizationCandidates", []):
            entry["productTasks"].append({
                "category": item["slug"], "sku": product["code"],
                "product": product["name"], "priority": product["optimizationPriority"],
                "reasons": product["optimizationReasons"],
            })
        if item["monthlyStatus"] != "达标" or item["status"] != "达标":
            entry["tasks"].append({
                "slug": item["slug"], "status": item["monthlyStatus"],
                "priority": "P0" if item["monthlyStatus"] == "不合格" else "P1",
                "alerts": [x["label"] for x in item["monthlyAlerts"]] or [x["label"] for x in item["failures"]],
                "actions": item["recommendedActions"],
                "addToCartRate": item["monthly"]["addToCartRate"],
                "conversionRate": item["monthly"]["conversionRate"],
            })
    owner_reports = sorted(owners.values(), key=lambda x: x["owner"].lower())

    current_start = date.fromisoformat(week_date(monthly_current_weeks[0]))
    current_end = date.fromisoformat(week_date(monthly_current_weeks[-1])) + timedelta(days=6)
    previous_start = date.fromisoformat(week_date(monthly_previous_weeks[0])) if monthly_previous_weeks else None
    previous_end = (
        date.fromisoformat(week_date(monthly_previous_weeks[-1])) + timedelta(days=6)
        if monthly_previous_weeks else None
    )
    product_start = date.fromisoformat(product_dates[0])
    product_end = date.fromisoformat(product_dates[-1]) + timedelta(days=6)
    summary = {
        "collectionPages": len(categories),
        "monthlyUnqualified": sum(x["monthlyStatus"] == "不合格" for x in categories),
        "monthlyWatch": sum(x["monthlyStatus"] == "关注" for x in categories),
        "monthlyHealthy": sum(x["monthlyStatus"] == "达标" for x in categories),
        "monthlyInsufficient": sum(x["monthlyStatus"] == "数据不足" for x in categories),
        "overallUnqualified": sum(x["status"] == "不合格" for x in categories),
        "weeklyRecommendations": sum(x["recommendationCount"] for x in categories),
        "pagesWithTenRecommendations": sum(x["recommendationCount"] == RULES["top_n"] for x in categories),
        "optimizationProducts": sum(x["optimizationCandidateCount"] for x in categories),
        "pagesWithOptimizationProducts": sum(bool(x["optimizationCandidateCount"]) for x in categories),
        "weeklyReportsRequired": len(categories),
    }
    receipt = receipt or {}
    data_warnings = []
    detail_latest = detail_weeks[-1] if detail_weeks else None
    pdp_latest = pdp_starts[-1] if pdp_starts else None
    receipt_week = receipt.get("week")
    if receipt_week and detail_latest and week_date(receipt_week) > week_date(detail_latest):
        data_warnings.append(
            f"发布回执记录到 {receipt_week}，但仓库中的分类页指标数据最新只有 {detail_latest}；"
            "本预览不把回执周误当成实际指标周。"
        )
    if receipt.get("completeness") == "partial":
        data_warnings.extend(receipt.get("warnings") or [])
    return {
        "schemaVersion": 2,
        "generatedAt": generated_at or datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
        "preview": True,
        "dataThrough": current_end.isoformat(),
        "monthlyBasis": "源数据按周汇总，月度监控使用最近 4 个完整周（28 天滚动窗口），与前一个不重叠的 28 天窗口比较；不将周数据伪拆成自然月。",
        "activeUserNote": "活跃用户展示为近四周周均值，不把每周去重用户相加伪装成月度去重用户。",
        "productMetricNote": "商品加购强度 = 加购商品件数 ÷ 商品浏览数 × 100；这是商品级事件比值，不是会话加购率，可能超过 100%。",
        "automationNote": "数据检查、评分、预警和报告由可解释规则自动生成；本静态版本没有调用外部大模型 API。",
        "currentWindowWeeks": monthly_current_weeks,
        "previousWindowWeeks": monthly_previous_weeks,
        "productWindowWeeks": product_weeks,
        "currentWindowLabel": f"{current_start.isoformat()} – {current_end.isoformat()}（近 28 天）",
        "previousWindowLabel": (
            f"{previous_start.isoformat()} – {previous_end.isoformat()}（前 28 天）"
            if previous_start and previous_end else "无可用基准期"
        ),
        "productWindowLabel": f"{product_start.isoformat()} – {product_end.isoformat()}",
        "benchmarks": benchmarks,
        "recommendationRules": dict(RULES),
        "recommendationScoring": "流量 25%、加购 30%、成交 25%、低跳出 15%、分类点击 5%；每个分类页独立排名。",
        "optimizationRule": "从非 TOP10 且近四周数据完整、浏览样本足够的历史分类归因产品中，筛选流量偏低、加购偏弱、近四周无成交、近期分类点击偏低或跳出率偏高的产品，按问题严重度和流量影响排序。",
        "weeklyReportRequirement": "每个分类页每周提交一份运营优化情况报告，必须分别填写 TOP10 推荐产品复核、待优化产品复核、本周优化动作、结果和下周计划。",
        "summary": summary,
        "categories": categories,
        "ownerReports": owner_reports,
        "dataWarnings": data_warnings,
        "sourceReceipt": {
            "week": receipt_week,
            "dataThrough": receipt.get("data_through"),
            "completeness": receipt.get("completeness"),
            "warnings": receipt.get("warnings") or [],
            "detailLatestWeek": detail_latest,
            "pdpLatestWeek": pdp_latest,
        },
    }


def write_reports(result):
    report_path = BASE / "category_quality_report.md"
    tasks_path = BASE / "category_quality_tasks.csv"
    products_path = BASE / "category_weekly_recommendations.csv"
    lines = [
        "# LinkDolls 分类页月度监控与每周产品推荐报告", "",
        f'- 生成时间：{result["generatedAt"]}',
        f'- 月度观察窗口：{result["currentWindowLabel"]}',
        f'- 对比窗口：{result["previousWindowLabel"]}',
        f'- 产品推荐窗口：{result["productWindowLabel"]}',
        f'- 数据口径：{result["monthlyBasis"]}', "",
        "## 月度总览", "",
        f'- 分类页：{result["summary"]["collectionPages"]} 个',
        f'- 月度不合格：{result["summary"]["monthlyUnqualified"]} 个',
        f'- 月度关注：{result["summary"]["monthlyWatch"]} 个',
        f'- 月度达标：{result["summary"]["monthlyHealthy"]} 个',
        f'- 数据不足：{result["summary"]["monthlyInsufficient"]} 个',
        f'- 每周推荐位：{result["summary"]["weeklyRecommendations"]} 个', "",
        "## 分类页月度表现", "",
        "| 分类页 | 负责人 | 加购率 | 加购环比 | 转化率 | 转化环比 | 月度状态 |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for item in result["categories"]:
        m = item["monthly"]
        ch = m["change"]
        def fmt(v, suffix=""):
            return f"{v:.2f}{suffix}" if v is not None else "—"
        lines.append(
            f'| {item["slug"]} | {item["owner"]} | {fmt(m["addToCartRate"], "%")} | '
            f'{fmt(ch["addToCartRatePp"], " pp")} | {fmt(m["conversionRate"], "%")} | '
            f'{fmt(ch["conversionRatePp"], " pp")} | {item["monthlyStatus"]} |'
        )
    lines += ["", "## 每周产品推荐 TOP 10", ""]
    for item in result["categories"]:
        lines += [f'### {item["slug"]} · {item["recommendationCount"]}/10', ""]
        if not item["recommendations"]:
            lines += ["暂无满足全部门槛的产品，不用低质量候选凑数。", ""]
            continue
        lines += [
            "| 排名 | SKU | 商品 | 评分 | 周均活跃用户 | 浏览 | 加购强度 | 跳出率 | 分类点击 |",
            "|---:|---|---|---:|---:|---:|---:|---:|---:|",
        ]
        for index, product in enumerate(item["recommendations"], 1):
            lines.append(
                f'| {index} | {product["code"]} | {product["name"].replace("|", "/")} | '
                f'{product["score"]:.1f} | {product["activeUsersAvg"]:.1f} | {product["views"]} | '
                f'{product["cartIntensity"]:.2f}% | {product["bounceRate"]:.2f}% | {product["categoryClicks"]} |'
            )
        lines.append("")
    lines += ["## 分类页需要优化的产品", ""]
    for item in result["categories"]:
        lines += [
            f'### {item["slug"]} · {item["optimizationCandidateCount"]} 个待优化候选',
            "",
        ]
        if not item["optimizationCandidates"]:
            lines += ["当前没有达到整改筛选条件的产品。", ""]
            continue
        lines += [
            "| SKU | 商品 | 优先级 | 流量 | 加购强度 | 订单 | 成交率/浏览 | 跳出率 | 问题 |",
            "|---|---|---:|---:|---:|---:|---:|---:|---|",
        ]
        for product in item["optimizationCandidates"]:
            lines.append(
                f'| {product["code"]} | {product["name"].replace("|", "/")} | '
                f'{product["optimizationPriority"]} | {product["activeUsersAvg"]:.1f} | '
                f'{product["cartIntensity"]:.2f}% | {product["orders"]} | '
                f'{product["purchaseRate"]:.2f}% | {product["bounceRate"]:.2f}% | '
                f'{"；".join(product["optimizationReasons"])} |'
            )
        lines.append("")
    lines += ["## TOP10 与待优化产品每周表现对比", ""]
    for item in result["categories"]:
        lines += [f'### {item["slug"]}', ""]
        lines += [
            "| 周次 | TOP10 浏览 | TOP10 加购 | TOP10 订单 | TOP10 跳出 | 待优化浏览 | 待优化加购 | 待优化订单 | 待优化跳出 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for row in item["weeklyCohortComparison"]:
            rec, opt = row["recommended"], row["needsOptimization"]
            def val(x):
                return f"{x:.2f}" if x is not None else "—"
            lines.append(
                f'| {row["week"]} | {rec["views"]} | {rec["cartAdds"]} | {rec["orders"]} | '
                f'{val(rec["bounceRate"])}% | {opt["views"]} | {opt["cartAdds"]} | '
                f'{opt["orders"]} | {val(opt["bounceRate"])}% |'
            )
        lines.append("")
    lines += ["## 负责人整改任务", ""]
    for owner in result["ownerReports"]:
        lines += [f'### {owner["owner"]}', ""]
        if not owner["tasks"] and not owner.get("productTasks"):
            lines += ["当前没有未达标页面或产品整改任务。", ""]
            continue
        for task in owner["tasks"]:
            lines.append(
                f'- **{task["priority"]} · 页面 {task["slug"]} · {task["status"]}**：'
                + "；".join(task["alerts"])
            )
            for action in task["actions"]:
                lines.append(f"  - {action}")
        for task in owner.get("productTasks", []):
            lines.append(
                f'- **{task["priority"]} · 产品 {task["category"]} · {task["sku"]}**：'
                + "；".join(task["reasons"])
            )
        lines.append("")
    lines += [
        "## 指标口径", "",
        result["monthlyBasis"], "",
        result["activeUserNote"], "",
        result["productMetricNote"], "",
        result["automationNote"], "",
    ]
    report_path.write_text("\n".join(lines), encoding="utf-8")

    with tasks_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "record_type", "priority", "owner", "category", "sku_or_status",
            "alerts_or_reasons", "recommended_actions", "add_to_cart_rate", "conversion_rate",
        ])
        for owner in result["ownerReports"]:
            for task in owner["tasks"]:
                writer.writerow([
                    "category_page", task["priority"], owner["owner"], task["slug"],
                    task["status"], "；".join(task["alerts"]), "；".join(task["actions"]),
                    task["addToCartRate"], task["conversionRate"],
                ])
            for task in owner.get("productTasks", []):
                writer.writerow([
                    "product", task["priority"], owner["owner"], task["category"],
                    task["sku"], "；".join(task["reasons"]), task["product"], "", "",
                ])

    with products_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "cohort", "category", "rank", "sku", "product", "score",
            "weekly_active_users_avg", "product_views", "cart_adds",
            "cart_intensity_per_100_views", "orders", "purchased_units",
            "purchase_rate_per_100_views", "product_bounce_rate", "category_clicks",
            "optimization_priority", "optimization_reasons",
        ])
        for item in result["categories"]:
            cohorts = [
                ("recommended_top10", item["recommendations"]),
                ("needs_optimization", item["optimizationCandidates"]),
            ]
            for cohort, products in cohorts:
                for rank, product in enumerate(products, 1):
                    writer.writerow([
                        cohort, item["slug"], rank, product["code"], product["name"],
                        product["score"], product["activeUsersAvg"], product["views"],
                        product["cartAdds"], product["cartIntensity"], product["orders"],
                        product["purchasedUnits"], product["purchaseRate"],
                        product["bounceRate"], product["categoryClicks"],
                        product.get("optimizationPriority", ""),
                        "；".join(product.get("optimizationReasons", [])),
                    ])

    weekly_path = BASE / "category_weekly_performance.csv"
    with weekly_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "record_type", "week", "category", "owner", "sku", "product",
            "sessions", "page_active_users", "page_add_to_cart_rate",
            "page_conversion_rate", "page_bounce_rate", "product_active_users",
            "product_views", "product_cart_adds", "product_cart_intensity",
            "product_orders", "purchased_units", "product_purchase_rate",
            "product_bounce_rate", "category_clicks",
        ])
        for item in result["categories"]:
            for week in item["weekly"]:
                writer.writerow([
                    "category", week["week"], item["slug"], item["owner"], "", "",
                    week["sessions"], week["activeUsers"], week["addToCartRate"],
                    week["conversionRate"], week["bounceRate"], "", "", "", "", "", "", "", "", "",
                ])
            for cohort, products in (
                ("recommended_top10", item["recommendations"]),
                ("needs_optimization", item["optimizationCandidates"]),
            ):
                for product in products:
                    for week in product.get("weeklyMetrics", []):
                        writer.writerow([
                            cohort, week["week"], item["slug"], item["owner"],
                            product["code"], product["name"], "", "", "", "", "",
                            week["activeUsers"], week["views"], week["cartAdds"],
                            week["cartIntensity"], week["orders"], week["purchasedUnits"],
                            week["purchaseRate"], week["bounceRate"], week["categoryClicks"],
                        ])


def main():
    detail = json.loads((BASE / "dashboard_detail.json").read_text(encoding="utf-8"))
    pdp = json.loads((BASE / "top50_data.json").read_text(encoding="utf-8"))
    target_path = BASE.parent / "config" / "target-2026.csv"
    with target_path.open("r", encoding="utf-8-sig", newline="") as handle:
        targets = list(csv.DictReader(handle))
    receipt_path = BASE / "category_quality_receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8")) if receipt_path.exists() else {}
    result = build_quality_data(detail, pdp, targets, receipt=receipt)
    (BASE / "category_quality_data.json").write_text(
        json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
        encoding="utf-8",
    )
    write_reports(result)
    template_path = BASE / "dashboard_quality_template.html"
    template = template_path.read_text(encoding="utf-8")
    payload = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if template.count("__CATEGORY_QUALITY_DATA__") != 1:
        raise ValueError("dashboard_quality_template.html 必须且只能包含一个数据占位符")
    (BASE / "dashboard_quality.html").write_text(
        template.replace("__CATEGORY_QUALITY_DATA__", payload.replace("</", "<\\/")),
        encoding="utf-8",
    )
    print(
        f'分类页质量看板已生成：{result["summary"]["collectionPages"]} 个分类页；'
        f'{result["summary"]["weeklyRecommendations"]} 个推荐位；'
        f'{result["summary"]["monthlyUnqualified"]} 个月度不合格页面'
    )


if __name__ == "__main__":
    main()
