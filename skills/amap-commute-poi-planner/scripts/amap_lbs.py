"""高德地图 LBS 动态定位、空间距离排序与多模态交通通勤核算模块。"""

import math
import re
import time
from typing import Any, Dict, List, Optional
import httpx


def _clean_str(val: Any, default: str = "") -> str:
    """清洗高德 API 返回字段（兼容高德空值返回空列表 [] 的行为）。"""
    if isinstance(val, list):
        return str(val[0]).strip() if val else default
    if val is None:
        return default
    return str(val).strip()


def haversine_distance_m(coords_a: str, coords_b: str) -> int:
    """计算两个 "经度,纬度" 坐标间的地球球面直线距离（单位：米）。"""
    try:
        lon1, lat1 = [math.radians(float(x)) for x in coords_a.split(",")[:2]]
        lon2, lat2 = [math.radians(float(x)) for x in coords_b.split(",")[:2]]
        dlon, dlat = lon2 - lon1, lat2 - lat1
        a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
        return int(2 * 6371000 * math.asin(math.sqrt(a)))
    except Exception:
        return 999999


class AmapLBSClient:
    """高德地图 LBS Web 服务封装客户端。"""

    def __init__(self, api_key: str):
        self.api_key = api_key.strip()
        self._last_call_ts = 0.0

    def _amap_get(self, url: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """带速率限制与自动退避重试的高德 GET 请求封装（控制 <= 2.8 QPS）。"""
        query_params = {"key": self.api_key, **params}
        attempt = 0
        max_attempts = 3

        while attempt < max_attempts:
            elapsed = time.time() - self._last_call_ts
            if elapsed < 0.35:
                time.sleep(0.35 - elapsed)

            self._last_call_ts = time.time()
            try:
                with httpx.Client(timeout=8.0) as client:
                    data = client.get(url, params=query_params).json()
                if "CUQPS" in str(data.get("info", "")):
                    attempt += 1
                    time.sleep(0.6)
                    continue
                return data
            except Exception:
                attempt += 1
                time.sleep(0.4)

        return {}

    def _coords_to_geo_context(self, coords: str, method_label: str, label_override: str = "") -> Dict[str, str]:
        """通过逆地理编码将经纬度解析为标准省、市、区与街道上下文。"""
        data = self._amap_get("https://restapi.amap.com/v3/geocode/regeo", {"location": coords})
        regeo = data.get("regeocode") or {}
        comp = regeo.get("addressComponent") or {}

        province = _clean_str(comp.get("province"))
        raw_city = comp.get("city")
        city = raw_city if (isinstance(raw_city, str) and raw_city) else province
        district = _clean_str(comp.get("district"))
        formatted_addr = label_override or _clean_str(regeo.get("formatted_address"), f"坐标({coords})")

        return {
            "coords": coords,
            "province": province,
            "city": city,
            "district": district,
            "address": formatted_addr,
            "locate_method": method_label,
        }

    def detect_geo_context(self, raw_location_input: str = "") -> Dict[str, str]:
        """动态识别用户所在城市与起点坐标（优先经纬度，次选地标解析，最后 IP 兜底）。"""
        loc = (raw_location_input or "").strip()

        if re.match(r"^\d+\.\d+\s*,\s*\d+\.\d+$", loc):
            return self._coords_to_geo_context(loc.replace(" ", ""), "手机GPS定位")

        ip_data = self._amap_get("https://restapi.amap.com/v3/ip", {})
        ip_city = _clean_str(ip_data.get("city"))

        if loc:
            poi_params: Dict[str, Any] = {"keywords": loc, "offset": 1}
            if ip_city and not any(t in loc for t in ("市", "省", "北京", "上海", "广州", "深圳", "杭州", "成都", "重庆", "武汉", "西安")):
                poi_params["city"] = ip_city
            pois = (self._amap_get("https://restapi.amap.com/v3/place/text", poi_params)).get("pois") or []
            if pois:
                top = pois[0]
                label = f"{_clean_str(top.get('cityname'))}{_clean_str(top.get('adname'))}·{_clean_str(top.get('name'))}"
                return self._coords_to_geo_context(_clean_str(top.get("location")), "地标解析", label_override=label)

        rect = _clean_str(ip_data.get("rectangle"))
        if ";" in rect:
            p1, p2 = rect.split(";")[:2]
            lon1, lat1 = [float(x) for x in p1.split(",")]
            lon2, lat2 = [float(x) for x in p2.split(",")]
            center = f"{(lon1 + lon2) / 2:.6f},{(lat1 + lat2) / 2:.6f}"
            return self._coords_to_geo_context(center, "网络IP定位")

        return {
            "coords": "",
            "province": "",
            "city": "",
            "district": "",
            "address": "未获取到位置",
            "locate_method": "未知",
        }

    def locate_place_in_city(self, place_name: str, city: str) -> Optional[Dict[str, str]]:
        """检索目标城市内指定公共图书馆的精确坐标、地址与联系电话。"""
        clean_name = re.sub(r"\(.*?\)|（.*?）", "", place_name).strip()
        for kw in (place_name, clean_name):
            pois = (
                self._amap_get(
                    "https://restapi.amap.com/v3/place/text",
                    {"keywords": kw, "city": city, "citylimit": "true", "offset": 1},
                )
            ).get("pois") or []
            if pois:
                p = pois[0]
                return {
                    "name": _clean_str(p.get("name"), place_name),
                    "address": _clean_str(p.get("address"), city),
                    "coords": _clean_str(p.get("location")),
                    "tel": _clean_str(p.get("tel"), "暂无公开电话"),
                }
        return None

    def rank_branches_by_distance(
        self, origin_coords: str, branches: List[Dict[str, Any]], city: str, max_locate: int = 6, top_k: int = 2
    ) -> List[Dict[str, Any]]:
        """将所有在架馆藏点按距用户坐标的球面直线距离升序排列，返回最近的 Top K 家。"""
        enriched: List[Dict[str, Any]] = []
        for b in branches[:max_locate]:
            place = self.locate_place_in_city(b["branch_name"], city=city)
            if place and place["coords"]:
                dist_m = haversine_distance_m(origin_coords, place["coords"])
                enriched.append({
                    **b,
                    "address": place["address"],
                    "coords": place["coords"],
                    "tel": place["tel"],
                    "distance_m": dist_m,
                })
        enriched.sort(key=lambda item: item["distance_m"])
        return enriched[:top_k]

    def search_nearby_public_libraries(self, origin_coords: str, radius_m: int = 10000, limit: int = 2) -> List[Dict[str, Any]]:
        """未接入 OPAC 直连城市的空间降级检索：返回用户周边最近的主要公共图书馆。"""
        data = self._amap_get(
            "https://restapi.amap.com/v3/place/around",
            {"location": origin_coords, "keywords": "图书馆", "types": "140500", "radius": radius_m, "sortrule": "distance", "offset": 8},
        )
        libs: List[Dict[str, Any]] = []
        for p in (data.get("pois") or []):
            name = _clean_str(p.get("name"))
            if any(skip in name for skip in ("停车场", "洗手间", "自习室", "咖啡", "书屋", "社区")):
                continue
            libs.append({
                "branch_name": name,
                "address": _clean_str(p.get("address")),
                "coords": _clean_str(p.get("location")),
                "distance_m": int(float(_clean_str(p.get("distance"), "0") or 0)),
                "tel": _clean_str(p.get("tel"), "暂无公开电话"),
            })
            if len(libs) >= limit:
                break
        return libs

    def search_nearby_bookstores(self, origin_coords: str, radius_m: int = 6000, limit: int = 2) -> List[Dict[str, Any]]:
        """按指定半径检索用户周边的品牌实体书店（支持由上游条件回环动态放大半径）。"""
        data = self._amap_get(
            "https://restapi.amap.com/v3/place/around",
            {
                "location": origin_coords,
                "keywords": "新华书店|西西弗书店|新华文轩|方所|钟书阁|诚品|书店",
                "radius": radius_m,
                "sortrule": "distance",
                "offset": 10,
            },
        )
        stores: List[Dict[str, Any]] = []
        for p in (data.get("pois") or []):
            name = _clean_str(p.get("name"))
            if any(bad in name for bad in ("自习室", "报刊", "智能书柜", "打印", "文具店")):
                continue
            stores.append({
                "name": name,
                "address": _clean_str(p.get("address")),
                "coords": _clean_str(p.get("location")),
                "distance_m": int(float(_clean_str(p.get("distance"), "0") or 0)),
                "tel": _clean_str(p.get("tel"), "暂无公开电话"),
            })
            if len(stores) >= limit:
                break
        return stores

    def compare_commute_modes(self, origin_coords: str, dest_coords: str, city: str) -> Dict[str, Any]:
        """横向计算步行、骑行、公共交通与驾车四种方式的耗时与预估打车费。"""
        modes: Dict[str, str] = {}
        candidate_mins: List[int] = []
        green_mins_list: List[int] = []
        taxi_yuan = 0.0

        w_paths = (self._amap_get("https://restapi.amap.com/v3/direction/walking", {"origin": origin_coords, "destination": dest_coords}).get("route") or {}).get("paths") or []
        if w_paths:
            mins = max(1, int(w_paths[0].get("duration", 0)) // 60)
            km = round(int(w_paths[0].get("distance", 0)) / 1000, 1)
            modes["walking"] = f"步行约 {mins} 分钟 ({km} km)"
            if km <= 2.5:
                green_mins_list.append(mins)

        b_paths = (self._amap_get("https://restapi.amap.com/v4/direction/bicycling", {"origin": origin_coords, "destination": dest_coords}).get("data") or {}).get("paths") or []
        if b_paths:
            mins = max(1, int(b_paths[0].get("duration", 0)) // 60)
            km = round(int(b_paths[0].get("distance", 0)) / 1000, 1)
            modes["bicycling"] = f"骑行约 {mins} 分钟 ({km} km)"
            candidate_mins.append(mins)
            if km <= 6.0:
                green_mins_list.append(mins)

        transits = (self._amap_get("https://restapi.amap.com/v3/direction/transit/integrated", {"origin": origin_coords, "destination": dest_coords, "city": city}).get("route") or {}).get("transits") or []
        if transits:
            best = transits[0]
            mins = max(1, int(best.get("duration", 0)) // 60)
            lines: List[str] = []
            for seg in (best.get("segments") or []):
                buslines = (seg.get("bus") or {}).get("buslines") or []
                if buslines:
                    ln = _clean_str(buslines[0].get("name")).split("(")[0]
                    if ln:
                        lines.append(ln)
            route_str = " → ".join(lines) if lines else "公交/地铁"
            modes["transit"] = f"公共交通约 {mins} 分钟（{route_str}）"
            candidate_mins.append(mins)
            green_mins_list.append(mins)
        else:
            modes["transit"] = "距离很近，建议直接步行或骑行"

        route_obj = self._amap_get("https://restapi.amap.com/v3/direction/driving", {"origin": origin_coords, "destination": dest_coords}).get("route") or {}
        d_paths = route_obj.get("paths") or []
        if d_paths:
            mins = max(1, int(d_paths[0].get("duration", 0)) // 60)
            taxi = _clean_str(route_obj.get("taxi_cost"))
            if taxi and taxi.replace(".", "").isdigit():
                taxi_yuan = float(taxi)
            fee_txt = f"，打车约 {int(taxi_yuan)} 元" if taxi_yuan > 0 else ""
            modes["driving"] = f"驾车/打车约 {mins} 分钟{fee_txt}"
            candidate_mins.append(mins)

        green_mins = min(green_mins_list) if green_mins_list else (min(candidate_mins) if candidate_mins else 30)
        return {
            "modes": modes,
            "green_commute_minutes": green_mins,
            "fastest_minutes": min(candidate_mins) if candidate_mins else 20,
            "taxi_cost_yuan": round(taxi_yuan, 1),
        }
