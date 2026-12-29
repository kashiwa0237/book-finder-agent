"""线上正版比价、离群异常报价统计清洗与多属性效用（MAUT）排序模块。"""

import math
import re
import statistics
from typing import Any, Dict, List
import httpx
from bs4 import BeautifulSoup


def fetch_online_prices_and_delivery(book_title: str, isbn: str, list_price: float, detected_city: str) -> Dict[str, Any]:
    """抽样线上电商正版报价，按官方码洋边界剔除离群值并估算城市物流送达时效。"""
    raw_prices: List[float] = []
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/125.0.0.0"}
    search_key = isbn if isbn else book_title

    try:
        with httpx.Client(headers=headers, follow_redirects=True, timeout=8.0) as client:
            resp = client.get("https://search.dangdang.com/", params={"key": search_key, "act": "input"})
            if resp.status_code == 200:
                soup = BeautifulSoup(resp.text, "lxml")
                for span in soup.select("p.price span.search_now_price")[:8]:
                    txt = span.get_text(strip=True).replace("¥", "").replace(",", "").strip()
                    if re.match(r"^\d+(\.\d+)?$", txt):
                        raw_prices.append(float(txt))
    except Exception:
        pass

    base_price = list_price if list_price > 5.0 else 48.0
    lower_bound, upper_bound = round(base_price * 0.22, 2), round(base_price * 1.60, 2)
    valid_prices = [p for p in raw_prices if lower_bound <= p <= upper_bound]
    filtered_outliers = [p for p in raw_prices if p < lower_bound or p > upper_bound]

    new_book_est = round(statistics.median(valid_prices), 2) if valid_prices else round(base_price * 0.58, 2)

    tier1_hubs = ("北京", "上海", "广州", "深圳", "成都", "杭州", "武汉", "南京", "重庆", "西安", "天津", "苏州")
    fast_h, std_h = (18.0, 48.0) if any(c in (detected_city or "") for c in tier1_hubs) else (36.0, 72.0)

    return {
        "official_list_price": base_price,
        "online_new_price": new_book_est,
        "discount_rate": f"{round((new_book_est / base_price) * 10, 1)}折",
        "filtered_outliers": filtered_outliers,
        "fast_shipping_hours": fast_h,
        "standard_shipping_hours": std_h,
    }


def _time_utility_score(hours: float) -> float:
    """对数时间贴现效用函数：将获取等待小时数映射为 0~100 分时间满意度。"""
    return round(100.0 / (1.0 + 0.35 * math.log(1.0 + max(0.0, float(hours)) * 2.0)), 1)


def _cost_utility_score(cost_yuan: float, reference_full_price: float) -> float:
    """金钱节省效用函数：0 元记 100 分，随支出占码洋比例线性递减。"""
    ratio = max(0.0, float(cost_yuan)) / max(20.0, float(reference_full_price))
    return round(max(5.0, min(100.0, 100.0 - 55.0 * ratio)), 1)


def run_quality_audit_and_utility_scoring(
    book_meta: Dict[str, Any],
    library_report: Dict[str, Any],
    offline_report: Dict[str, Any],
    review_report: Dict[str, Any],
    online_report: Dict[str, Any],
    preference: str = "综合均衡",
    bookstore_radius_m: int = 6000,
    retry_count: int = 0,
) -> Dict[str, Any]:
    """执行空间覆盖质检（决定是否触发条件回环），并对 5 大正规渠道计算综合效用排序。"""
    stores = offline_report.get("nearby_stores") or []
    needs_retry = (len(stores) == 0 and retry_count < 1)
    next_radius = 15000 if needs_retry else bookstore_radius_m

    list_price = float((book_meta or {}).get("list_price") or online_report.get("official_list_price") or 48.0)
    b_stats = review_report.get("bayesian_stats") or {}
    bayesian_score = float(b_stats.get("bayesian_score_10") or 7.3)
    sample_votes = int(b_stats.get("total_sample_votes") or 0)

    weight_map = {
        "最快到手": (0.75, 0.25),
        "省钱优先": (0.25, 0.75),
        "买新书收藏": (0.40, 0.60),
        "综合均衡": (0.50, 0.50),
    }
    w_time, w_cost = weight_map.get(preference, (0.50, 0.50))
    trial_bonus = 6.0 if (sample_votes < 200 or bayesian_score < 7.0) else 0.0
    collect_bonus = 12.0 if preference == "买新书收藏" else 0.0

    channels: List[Dict[str, Any]] = []

    ranked_libs = library_report.get("nearest_available") or []
    if ranked_libs:
        best_lib = ranked_libs[0]
        c_mins = int(best_lib.get("green_commute_minutes") or 30)
        lib_cost = 2.0 if c_mins > 20 else 0.0
        u = round(w_time * _time_utility_score(c_mins / 60.0) + w_cost * _cost_utility_score(lib_cost, list_price) + trial_bonus - (8.0 if preference == "买新书收藏" else 0.0), 1)
        channels.append({
            "type": "library",
            "channel": f"图书馆免费借阅（{best_lib['branch_name']}）",
            "est_cost_yuan": lib_cost,
            "est_time_label": f"约 {c_mins} 分钟到达",
            "utility_score": min(100.0, u),
        })

    if stores:
        top_store = stores[0]
        s_mins = int(top_store.get("green_commute_minutes") or 20)
        u_s = round(w_time * _time_utility_score(s_mins / 60.0) + w_cost * _cost_utility_score(list_price, list_price) + collect_bonus * 0.5, 1)
        channels.append({
            "type": "offline",
            "channel": f"线下书店自提（{top_store['name']}）",
            "est_cost_yuan": list_price,
            "est_time_label": f"约 {s_mins} 分钟到店",
            "utility_score": min(100.0, u_s),
        })

        delivery_fee = round(5.0 + min(12.0, top_store["distance_m"] / 1000.0 * 2.0), 1)
        flash_cost = round(list_price + delivery_fee, 1)
        u_f = round(w_time * _time_utility_score(0.75) + w_cost * _cost_utility_score(flash_cost, list_price) + collect_bonus * 0.3, 1)
        channels.append({
            "type": "flash",
            "channel": "同城外卖闪购",
            "est_cost_yuan": flash_cost,
            "est_time_label": "约 40~55 分钟送到家",
            "utility_score": min(100.0, u_f),
        })

    online_price = float(online_report.get("online_new_price") or round(list_price * 0.58, 1))
    fast_h = float(online_report.get("fast_shipping_hours") or 24.0)
    std_h = float(online_report.get("standard_shipping_hours") or 48.0)
    u_on = round(w_time * _time_utility_score(fast_h) + w_cost * _cost_utility_score(online_price, list_price) + collect_bonus, 1)
    channels.append({
        "type": "online",
        "channel": "电商正版新书",
        "est_cost_yuan": online_price,
        "est_time_label": f"约 {int(fast_h)}~{int(std_h)} 小时送达",
        "utility_score": min(100.0, u_on),
    })

    if (review_report.get("weread_ebook") or {}).get("available"):
        u_e = round(w_time * _time_utility_score(0.0) + w_cost * _cost_utility_score(0.0, list_price) + trial_bonus - (18.0 if preference == "买新书收藏" else 0.0), 1)
        channels.append({
            "type": "ebook",
            "channel": "线上电子书",
            "est_cost_yuan": 0.0,
            "est_time_label": "0 分钟即刻可读",
            "utility_score": min(100.0, u_e),
        })

    channels.sort(key=lambda c: c["utility_score"], reverse=True)
    return {
        "needs_expanded_retry": needs_retry,
        "recommended_next_radius_m": next_radius,
        "preference_used": preference,
        "ranked_channels": channels,
    }
