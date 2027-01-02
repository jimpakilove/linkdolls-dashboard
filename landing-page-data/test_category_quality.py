import unittest

from build_category_quality import build_quality_data


def page_record(week, active=100, sessions=120, adds=8, purchases=3, bounce=0.25, available=True):
    return {
        "weekFolder": week,
        "ga4": {"available": available, "activeUsers": active},
        "landingPage": {
            "available": available, "sessions": sessions, "addToCart": adds,
            "purchase": purchases, "bounceRate": bounce, "missingFields": {},
        },
    }


class CategoryQualityTests(unittest.TestCase):
    def fixture(self):
        weeks = [
            "w06_2026-02-02", "w07_2026-02-09", "w08_2026-02-16", "w09_2026-02-23",
            "w10_2026-03-02", "w11_2026-03-09", "w12_2026-03-16", "w13_2026-03-23",
        ]
        good = {w: page_record(w) for w in weeks}
        weak = {w: page_record(w, active=10, sessions=120, adds=0, purchases=0, bounce=0.8) for w in weeks}
        weak["w13_2026-03-23"] = page_record("w13_2026-03-23", available=False)
        detail = {
            "stats": {"weeks": weeks},
            "config": {
                "test": {"owner": "owner-a"},
                "weak": {"owner": "owner-b"},
                "content": {"owner": "owner-c"},
            },
            "data": {"test": good, "weak": weak, "content": good},
        }
        product_template = {
            "code": "a123", "name": "A123 Product",
            "weeklyViews": [40] * 8, "weeklyUsers": [100] * 8,
            "weeklyCarts": [4] * 8, "weeklyOrderCount": [1] * 8,
            "weeklyPurchased": [1] * 8, "weeklyBounce": [20] * 8,
            "trafficSources": [{
                "slug": "test", "clicks": 80, "weeklyClicks": [10] * 8,
            }],
        }
        pdp = {
            "weekStarts": [w.split("_")[1] for w in weeks],
            "products": [dict(product_template)],
        }
        targets = [
            {"着陆页": "/collections/test", "负责人": "owner-a", "q4转化率": "0.50%"},
            {"着陆页": "/collections/weak", "负责人": "owner-b", "q4转化率": "0.50%"},
            {"着陆页": "/pages/content", "负责人": "owner-c", "q4转化率": "0.20%"},
        ]
        return detail, pdp, targets

    def test_monthly_metrics_and_non_overlapping_comparison(self):
        detail, pdp, targets = self.fixture()
        result = build_quality_data(detail, pdp, targets, generated_at="2026-12-31T10:00:00+08:00")
        good = next(x for x in result["categories"] if x["slug"] == "test")
        self.assertEqual(len(result["currentWindowWeeks"]), 4)
        self.assertEqual(len(result["previousWindowWeeks"]), 4)
        self.assertAlmostEqual(good["monthly"]["addToCartRate"], 8 / 120 * 100)
        self.assertAlmostEqual(good["monthly"]["conversionRate"], 3 / 120 * 100)
        self.assertEqual(good["monthly"]["trend"]["addToCartRate"], "持平")
        self.assertEqual(good["monthlyStatus"], "达标")
        self.assertEqual(len(good["recommendations"][0]["weeklyMetrics"]), 4)
        self.assertEqual(good["recommendations"][0]["weeklyMetrics"][0]["views"], 40)
        self.assertEqual(good["recommendations"][0]["weeklyMetrics"][0]["cartAdds"], 4)
        self.assertEqual(good["recommendations"][0]["weeklyMetrics"][0]["bounceRate"], 20)
        self.assertEqual(good["recommendations"][0]["weeklyMetrics"][0]["orders"], 1)
        self.assertEqual(good["recommendations"][0]["weeklyMetrics"][0]["purchasedUnits"], 1)
        self.assertEqual(good["recommendations"][0]["weeklyMetrics"][0]["purchaseRate"], 2.5)
        self.assertEqual(good["weeklyCohortComparison"][0]["recommended"]["views"], 40)
        self.assertEqual(good["weeklyCohortComparison"][0]["needsOptimization"]["views"], 0)

    def test_weekly_product_metrics_include_traffic_carts_and_bounce(self):
        detail, pdp, targets = self.fixture()
        result = build_quality_data(detail, pdp, targets)
        good = next(x for x in result["categories"] if x["slug"] == "test")
        product = good["recommendations"][0]
        self.assertEqual(
            [x["week"] for x in product["weeklyMetrics"]],
            ["2026-03-02", "2026-03-09", "2026-03-16", "2026-03-23"],
        )
        self.assertTrue(all(x["available"] for x in product["weeklyMetrics"]))
        self.assertEqual([x["views"] for x in product["weeklyMetrics"]], [40, 40, 40, 40])
        self.assertEqual([x["cartAdds"] for x in product["weeklyMetrics"]], [4, 4, 4, 4])
        self.assertEqual([x["bounceRate"] for x in product["weeklyMetrics"]], [20, 20, 20, 20])

    def test_missing_data_is_not_treated_as_zero(self):
        detail, pdp, targets = self.fixture()
        result = build_quality_data(detail, pdp, targets)
        weak = next(x for x in result["categories"] if x["slug"] == "weak")
        self.assertEqual(weak["monthlyStatus"], "数据不足")
        self.assertEqual(weak["monthly"]["coverage"], 3)
        self.assertTrue(weak["monthly"]["missing"])

    def test_non_collection_pages_are_excluded(self):
        detail, pdp, targets = self.fixture()
        result = build_quality_data(detail, pdp, targets)
        self.assertEqual(len(result["categories"]), 2)
        self.assertNotIn("content", [x["slug"] for x in result["categories"]])

    def test_top_ten_only_contains_qualified_products(self):
        detail, pdp, targets = self.fixture()
        template = pdp["products"][0]
        pdp["products"] = []
        for index in range(12):
            product = dict(template)
            product["code"] = f"a{200 + index}"
            product["name"] = f"A{200 + index} Test Product"
            product["trafficSources"] = [{
                "slug": "test", "clicks": 80, "weeklyClicks": [10] * 8,
            }]
            pdp["products"].append(product)
        result = build_quality_data(detail, pdp, targets)
        good = next(x for x in result["categories"] if x["slug"] == "test")
        self.assertEqual(good["qualifiedProductCount"], 12)
        self.assertEqual(len(good["recommendations"]), 10)
        self.assertTrue(all(x["qualified"] for x in good["recommendations"]))

    def test_top10_and_optimization_cohorts_are_disjoint_and_compared_weekly(self):
        detail, pdp, targets = self.fixture()
        template = pdp["products"][0]
        pdp["products"] = []
        for index in range(12):
            product = dict(template)
            product["code"] = f"a{300 + index}"
            product["name"] = f"A{300 + index} Product"
            product["trafficSources"] = [{
                "slug": "test", "clicks": 80, "weeklyClicks": [10] * 8,
            }]
            if index >= 10:
                product["weeklyUsers"] = [5] * 8
                product["weeklyCarts"] = [0] * 8
                product["weeklyOrderCount"] = [0] * 8
                product["weeklyPurchased"] = [0] * 8
                product["weeklyBounce"] = [55] * 8
            pdp["products"].append(product)
        result = build_quality_data(detail, pdp, targets)
        good = next(x for x in result["categories"] if x["slug"] == "test")
        self.assertEqual(len(good["recommendations"]), 10)
        self.assertEqual(len(good["optimizationCandidates"]), 2)
        top_codes = {x["code"] for x in good["recommendations"]}
        optimize_codes = {x["code"] for x in good["optimizationCandidates"]}
        self.assertFalse(top_codes & optimize_codes)
        self.assertIn("商品加购强度偏低", good["optimizationCandidates"][0]["optimizationReasons"])
        self.assertEqual(len(good["weeklyCohortComparison"]), 4)
        self.assertGreater(
            good["weeklyCohortComparison"][0]["needsOptimization"]["views"], 0
        )
        owner = next(x for x in result["ownerReports"] if x["owner"] == "owner-a")
        self.assertEqual(len(owner["productTasks"]), 2)
        self.assertTrue(all(x["category"] == "test" for x in owner["productTasks"]))

    def test_zero_orders_reduce_score_but_do_not_hide_otherwise_relevant_products(self):
        detail, pdp, targets = self.fixture()
        pdp["products"][0]["weeklyOrderCount"] = [0] * 8
        pdp["products"][0]["weeklyPurchased"] = [0] * 8
        result = build_quality_data(detail, pdp, targets)
        good = next(x for x in result["categories"] if x["slug"] == "test")
        self.assertEqual(len(good["recommendations"]), 1)
        self.assertEqual(good["recommendations"][0]["orders"], 0)
        self.assertEqual(good["recommendations"][0]["salesEvidence"], "待成交验证")
        self.assertIn("近四周暂无成交订单（成交评分为低值）", good["recommendations"][0]["reasons"])

    def test_low_recent_category_clicks_reduce_relevance_but_do_not_hide_product(self):
        detail, pdp, targets = self.fixture()
        pdp["products"][0]["trafficSources"][0]["weeklyClicks"] = [10, 10, 10, 10, 0, 0, 0, 0]
        result = build_quality_data(detail, pdp, targets)
        good = next(x for x in result["categories"] if x["slug"] == "test")
        self.assertEqual(len(good["recommendations"]), 1)
        self.assertIn("该分类页近期点击证据不足", good["recommendations"][0]["reasons"])

    def test_owner_report_has_actionable_tasks(self):
        detail, pdp, targets = self.fixture()
        result = build_quality_data(detail, pdp, targets)
        owner = next(x for x in result["ownerReports"] if x["owner"] == "owner-b")
        self.assertEqual(owner["insufficient"], 1)
        self.assertTrue(owner["tasks"])
        self.assertTrue(owner["tasks"][0]["actions"])

    def test_missing_previous_period_does_not_fake_zero_change(self):
        detail, pdp, targets = self.fixture()
        detail["stats"]["weeks"] = detail["stats"]["weeks"][-4:]
        result = build_quality_data(detail, pdp, targets)
        good = next(x for x in result["categories"] if x["slug"] == "test")
        self.assertIsNone(good["monthly"]["change"]["addToCartRatePp"])
        self.assertEqual(good["monthly"]["trend"]["addToCartRate"], "基准期不足")


if __name__ == "__main__":
    unittest.main()
