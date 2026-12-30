import unittest

from build_category_quality import build_quality_data


def page_record(week, active=100, sessions=100, adds=5, purchases=1, bounce=0.4, available=True):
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
        weeks = ["w10_2026-03-02", "w11_2026-03-09", "w12_2026-03-16", "w13_2026-03-23"]
        good = {w: page_record(w) for w in weeks}
        weak = {w: page_record(w, active=10, adds=0, purchases=0, bounce=0.8) for w in weeks}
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
        product = {
            "code": "a123", "name": "A123 Product",
            "weeklyViews": [40, 40, 40, 40],
            "weeklyUsers": [100, 100, 100, 100],
            "weeklyCarts": [4, 4, 4, 4],
            "weeklyBounce": [20, 20, 20, 20],
            "trafficSources": [{
                "slug": "test", "clicks": 10, "weeklyClicks": [1, 2, 3, 4],
            }],
        }
        pdp = {"weekStarts": [w.split("_")[1] for w in weeks], "products": [product]}
        targets = [
            {"着陆页": "/collections/test", "负责人": "owner-a", "q4转化率": "0.50%"},
            {"着陆页": "/collections/weak", "负责人": "owner-b", "q4转化率": "0.50%"},
            {"着陆页": "/pages/content", "负责人": "owner-c", "q4转化率": "0.20%"},
        ]
        return detail, pdp, targets

    def test_collection_metrics_and_product_recommendation(self):
        detail, pdp, targets = self.fixture()
        result = build_quality_data(detail, pdp, targets, generated_at="2026-12-30T10:00:00+08:00")
        self.assertEqual(result["latestWeek"], "w13_2026-03-23")
        self.assertEqual(len(result["categories"]), 2)
        good = next(x for x in result["categories"] if x["slug"] == "test")
        self.assertAlmostEqual(good["rolling4w"]["activeUsersAvg"], 100)
        self.assertAlmostEqual(good["rolling4w"]["addToCartRate"], 5)
        self.assertAlmostEqual(good["rolling4w"]["conversionRate"], 1)
        self.assertAlmostEqual(good["rolling4w"]["bounceRate"], 40)
        self.assertEqual(good["products"][0]["code"], "a123")
        self.assertTrue(good["products"][0]["qualified"])
        self.assertEqual(good["qualifiedProductCount"], 1)

    def test_missing_data_is_not_misclassified_as_zero(self):
        detail, pdp, targets = self.fixture()
        result = build_quality_data(detail, pdp, targets)
        weak = next(x for x in result["categories"] if x["slug"] == "weak")
        self.assertEqual(weak["status"], "数据不足")
        self.assertEqual(weak["rolling4w"]["coverage"], 3)
        self.assertTrue(weak["rolling4w"]["missing"])

    def test_non_collection_pages_are_not_in_category_alert_cohort(self):
        detail, pdp, targets = self.fixture()
        result = build_quality_data(detail, pdp, targets)
        self.assertEqual([x["slug"] for x in result["otherPages"]], ["content"])
        self.assertNotIn("content", [x["slug"] for x in result["categories"]])

    def test_product_thresholds_require_volume_and_low_bounce(self):
        detail, pdp, targets = self.fixture()
        product = pdp["products"][0]
        product["weeklyViews"] = [2, 2, 2, 2]
        product["weeklyCarts"] = [8, 8, 8, 8]
        result = build_quality_data(detail, pdp, targets)
        good = next(x for x in result["categories"] if x["slug"] == "test")
        self.assertFalse(good["products"][0]["qualified"])
        self.assertIn("商品浏览样本不足", good["products"][0]["reasons"])


if __name__ == "__main__":
    unittest.main()
