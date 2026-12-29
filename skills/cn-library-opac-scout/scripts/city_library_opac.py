"""中国公共图书馆 Interlib OPAC 馆藏实时检索与国家标准编目提取模块。

按动态识别的城市名路由至对应公共图书馆集群系统，并在采集源头静默排除
机关内部网点、社区微型书屋及不可外借书库，仅保留面向公众开放的主要公共图书馆。
"""

import re
from typing import Any, Dict, List, Optional
import httpx
from bs4 import BeautifulSoup

# 非公众开放内部网点、微型社区服务点及不可外借书库排除词表
EXCLUDED_VENUE_KEYWORDS = (
    "武警", "部队", "支队", "大队", "中队", "军", "警", "监狱", "看守所", "戒毒",
    "机关", "党委", "党校", "政府", "政协", "人大", "法院", "检察", "税务", "工会",
    "银行", "医院", "企业", "公司", "集团", "酒店", "人才", "基地", "驿站", "服务点",
    "社区", "街道", "街办", "乡镇", "镇", "村", "乡", "书屋", "城市书房", "借还柜",
    "外调", "不可外借", "密集", "保存本",
)

# 可扩展的城市 OPAC 路由注册表
CITY_OPAC_REGISTRY: Dict[str, Dict[str, Any]] = {
    "成都": {
        "system_name": "成都市公共图书馆联盟",
        "base_url": "https://opac.cdclib.cn",
        "major_codes": {
            "SC001", "CD101", "CD102", "JT", "QYQLIB", "JN", "WHTS", "CHQTSG",
            "CD190", "TFXQ", "SLTSG", "WT", "PX", "LQYLIB", "XD", "QBJ", "XJLIB",
            "CD190_GWH", "DJY", "PZ", "CD184", "QL", "JYSLIB",
        },
    },
    "广州": {
        "system_name": "广州市公共图书馆服务体系",
        "base_url": "https://opac.gzlib.org.cn",
        "major_codes": set(),
    },
}

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0.0.0 Safari/537.36"
}


def match_city_opac_config(detected_city: str) -> Optional[Dict[str, Any]]:
    """根据城市名匹配已注册的 OPAC 路由配置；未注册城市返回 None 触发空间定位兜底。"""
    city_text = (detected_city or "").strip()
    for city_key, cfg in CITY_OPAC_REGISTRY.items():
        if city_key in city_text:
            return cfg
    return None


def _is_major_public_library(lib_code: str, lib_name: str, room_name: str, city_cfg: Dict[str, Any]) -> bool:
    """判断馆藏点是否为面向公众开放的正规省/市/区级主要公共图书馆。"""
    combined = f"{lib_name} {room_name}"
    if any(bad in combined for bad in EXCLUDED_VENUE_KEYWORDS):
        return False

    major_codes = city_cfg.get("major_codes") or set()
    if major_codes:
        return lib_code in major_codes
    return lib_name.endswith("图书馆")


def lookup_book_catalog_meta(query: str) -> Dict[str, Any]:
    """检索全国统一的图书编目元数据（标准书名、作者、出版社、13位ISBN与官方定价）。"""
    clean_q = query.replace("-", "").strip()
    search_way = "isbn" if (clean_q.isdigit() and len(clean_q) in (10, 13)) else "title"

    try:
        with httpx.Client(headers=DEFAULT_HEADERS, follow_redirects=True, timeout=10.0) as client:
            resp = client.get(
                "https://opac.cdclib.cn/opac/search",
                params={"q": query, "searchWay": search_way, "rows": 5},
            )
            soup = BeautifulSoup(resp.text, "lxml")
            img_tags = soup.select("img.iconicImg[bookrecno]")
            if not img_tags:
                return {"title": query.strip(), "isbn": "", "author": "", "publisher": "", "list_price": 48.0}

            first = img_tags[0]
            first_recno = first.get("bookrecno", "").strip()
            meta: Dict[str, Any] = {
                "title": first.get("alt", query).strip(),
                "isbn": first.get("isbn", "").replace("-", "").strip(),
                "author": "",
                "publisher": "",
                "list_price": 0.0,
            }

            box = first.parent.parent if first.parent else None
            if box:
                parts = [p.strip() for p in box.get_text("|", strip=True).split("|") if p.strip()]
                for i in range(len(parts) - 1):
                    if parts[i] == "责任者" and not meta["author"]:
                        meta["author"] = parts[i + 1]
                    elif parts[i] == "出版信息" and not meta["publisher"]:
                        meta["publisher"] = parts[i + 1]
                if not meta["isbn"]:
                    m = re.search(r"978[-\d]{10,14}", box.get_text())
                    if m:
                        meta["isbn"] = m.group(0).replace("-", "")

            if first_recno:
                detail = client.get(f"https://opac.cdclib.cn/opac/api/holding/{first_recno}").json()
                for h in (detail.get("holdingList") or []):
                    price_val = h.get("singlePrice")
                    if price_val and float(price_val) > 1.0:
                        meta["list_price"] = round(float(price_val), 2)
                        break

            if meta["list_price"] <= 0:
                meta["list_price"] = 48.0
            return meta
    except Exception:
        return {"title": query.strip(), "isbn": "", "author": "", "publisher": "", "list_price": 48.0}


def search_library_by_city(query: str, detected_city: str, max_records: int = 20) -> Dict[str, Any]:
    """按动态识别城市检索当地主要公共图书馆实时在架馆藏。"""
    city_cfg = match_city_opac_config(detected_city)
    if not city_cfg:
        return {
            "opac_supported": False,
            "found": False,
            "system_name": f"{detected_city or '当地'}公共图书馆",
            "available_branches": [],
            "message": f"未配置【{detected_city}】直连 OPAC，切换至周边主要公共图书馆空间定位。",
        }

    base_url = city_cfg["base_url"]
    clean_q = query.replace("-", "").strip()
    search_way = "isbn" if (clean_q.isdigit() and len(clean_q) in (10, 13)) else "title"

    try:
        with httpx.Client(headers=DEFAULT_HEADERS, follow_redirects=True, timeout=12.0) as client:
            resp = client.get(
                f"{base_url}/opac/search",
                params={"q": query, "searchWay": search_way, "rows": max_records},
            )
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "lxml")

            rec_numbers: List[str] = []
            for el in soup.find_all(attrs={"bookrecno": True}):
                rec = str(el.get("bookrecno", "")).strip()
                if rec and rec not in rec_numbers:
                    rec_numbers.append(rec)
                if len(rec_numbers) >= max_records:
                    break

            if not rec_numbers:
                return {
                    "opac_supported": True,
                    "found": False,
                    "system_name": city_cfg["system_name"],
                    "available_branches": [],
                    "message": f"{city_cfg['system_name']}暂未检索到目标书目。",
                }

            hp_resp = client.get(
                f"{base_url}/opac/book/holdingPreviews",
                params={"bookrecnos": ",".join(rec_numbers), "curLibcodes": "", "return_fmt": "json"},
            )
            previews = hp_resp.json().get("previews", {})

            available_branches: List[Dict[str, Any]] = []
            seen = set()

            for holding_list in previews.values():
                for item in holding_list:
                    lib_code = str(item.get("curlib", ""))
                    lib_name = str(item.get("curlibName", "未知图书馆"))
                    room_name = str(item.get("curlocalName", ""))
                    call_no = str(item.get("callno", "无索书号"))
                    loanable_cnt = int(item.get("loanableCount") or 0)

                    if loanable_cnt <= 0 or not _is_major_public_library(lib_code, lib_name, room_name, city_cfg):
                        continue

                    dedup_key = f"{lib_name}_{call_no}"
                    if dedup_key in seen:
                        continue
                    seen.add(dedup_key)

                    display_branch = f"{lib_name}（{room_name}）" if ("书店" in room_name or "分馆" in room_name) else lib_name
                    available_branches.append({
                        "lib_code": lib_code,
                        "branch_name": display_branch,
                        "room_name": room_name,
                        "call_no": call_no,
                        "loanable_count": loanable_cnt,
                    })

            return {
                "opac_supported": True,
                "found": True,
                "system_name": city_cfg["system_name"],
                "available_branches": available_branches,
                "message": f"检索到 {len(available_branches)} 处主要公共图书馆在架可借。",
            }
    except Exception as exc:
        return {
            "opac_supported": False,
            "found": False,
            "system_name": city_cfg["system_name"],
            "available_branches": [],
            "message": f"OPAC 接口访问异常({exc})，降级至周边公共图书馆空间定位。",
        }
