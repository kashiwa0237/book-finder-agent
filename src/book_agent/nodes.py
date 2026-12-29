"""LangGraph 多智能体节点执行层实现模块。

支持两大分支：
1. 作家高分代表作推荐分支（intent == "author"）：跳过地图、馆藏与比价，直接输出高分作品与 1~2 句简介；
2. 全渠道单书寻书看板分支（intent == "book"）：四路并发采集 + 条件回环质检 + MAUT 统计效用排序 + 精简顾问拍板。
"""

import importlib.util
import json
import re
from pathlib import Path
from typing import Any, Dict, List
from langchain_core.messages import HumanMessage, SystemMessage

from book_agent.configuration import AgentConfig, get_llm
from book_agent.prompts import (
    AUTHOR_RECOMMEND_SYSTEM_PROMPT,
    EXECUTIVE_ADVISOR_SYSTEM_PROMPT,
    RESOLVER_SYSTEM_PROMPT,
)
from book_agent.state import BookSearchState

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _load_skill(rel_script_path: str, module_name: str):
    """按项目根目录相对路径动态加载 skills/ 中的独立工具模块。"""
    spec = importlib.util.spec_from_file_location(module_name, PROJECT_ROOT / rel_script_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


opac_skill = _load_skill("skills/cn-library-opac-scout/scripts/city_library_opac.py", "city_library_opac")
amap_skill = _load_skill("skills/amap-commute-poi-planner/scripts/amap_lbs.py", "amap_lbs")
rep_skill = _load_skill("skills/book-reputation-auditor/scripts/reputation_scraper.py", "reputation_scraper")
util_skill = _load_skill("skills/omni-channel-acquire-advisor/scripts/channel_utility.py", "channel_utility")


def _extract_usage(ai_response: Any) -> Dict[str, int]:
    """提取单次 LLM 响应中的真实输入/输出 Token 消耗。"""
    usage = getattr(ai_response, "usage_metadata", None) or {}
    return {
        "input_tokens": int(usage.get("input_tokens", 0)),
        "output_tokens": int(usage.get("output_tokens", 0)),
    }


def resolver_node(state: BookSearchState) -> Dict[str, Any]:
    """入口路由与前置锚定节点：识别意图（书名/作家）；仅在查书分支调用高德定位与 OPAC 编目。"""
    cfg = AgentConfig()
    raw_query = (state.get("user_query") or "").strip()
    loc_input = (state.get("raw_location_input") or "").strip()
    preference = (state.get("preference") or "").strip()
    intent = "book"
    target = re.sub(r"[《》]", "", raw_query).strip()
    author_candidates: List[str] = []
    token_records: List[Dict[str, int]] = []

    if raw_query:
        try:
            llm = get_llm(temperature=0.0, max_tokens=140)
            resp = llm.invoke([SystemMessage(content=RESOLVER_SYSTEM_PROMPT), HumanMessage(content=raw_query)])
            token_records.append(_extract_usage(resp))
            m = re.search(r"\{.*\}", str(resp.content).strip(), flags=re.DOTALL)
            parsed = json.loads(m.group(0) if m else str(resp.content).strip())
            intent = "author" if parsed.get("intent") == "author" else "book"
            target = str(parsed.get("target") or target).strip()
            raw_cands = parsed.get("author_candidates") or []
            if isinstance(raw_cands, list):
                author_candidates = [str(x).strip() for x in raw_cands if str(x).strip()]
            if not loc_input and parsed.get("location_hint"):
                loc_input = str(parsed["location_hint"]).strip()
            if not preference and parsed.get("preference"):
                preference = str(parsed["preference"]).strip()
        except Exception:
            pass

    # 若识别为搜作者意图，直接跳过高德定位与图书馆编目，实现轻量极速分流
    if intent == "author":
        return {
            "intent": "author",
            "author_name": target,
            "author_candidates": author_candidates,
            "token_records": token_records,
            "execution_logs": [f"识别为作家检索：{target}"],
        }

    amap = amap_skill.AmapLBSClient(api_key=cfg.amap_api_key)
    geo_ctx = amap.detect_geo_context(loc_input)
    meta = opac_skill.lookup_book_catalog_meta(target)

    return {
        "intent": "book",
        "book_name": meta["title"] or target,
        "preference": preference or "综合均衡",
        "geo_context": geo_ctx,
        "book_meta": meta,
        "bookstore_radius_m": state.get("bookstore_radius_m") or 6000,
        "retry_count": state.get("retry_count") or 0,
        "token_records": token_records,
        "execution_logs": [f"锚定《{meta['title']}》｜{geo_ctx['city']}{geo_ctx['district']}"],
    }


def _clean_short_intro(raw_intro: str, max_len: int = 70) -> str:
    """清洗原版简介中的营销符号并截取前 1~2 句完整表述，0 Token 极速生成。"""
    text = re.sub(r"[★☆◆■●※\r\n]+", " ", raw_intro or "").strip()
    text = re.sub(r"\s+", " ", text)
    # 按中文句号/感叹号切分，优先保留前 2 句完整语义
    sentences = [s.strip() for s in re.split(r"(?<=[。！？])", text) if s.strip()]
    picked = ""
    for sent in sentences:
        if len(picked) + len(sent) <= max_len + 15:
            picked += sent
        else:
            break
    if picked:
        return picked
    return (text[:max_len] + "...") if len(text) > max_len else (text or "暂无公开简介。")


def author_recommend_node(state: BookSearchState) -> Dict[str, Any]:
    """作家高分作品推荐节点：执行全称规范化、同名作家按读者热度消歧，并 0 Token 极速生成代表作推荐。"""
    raw_query = (state.get("user_query") or "").strip()
    author = (state.get("author_name") or raw_query).strip()
    llm_candidates = state.get("author_candidates") or []

    # 1. 基于真实中文读者评价总人数（客观热度标准）进行全称校验与同名消歧
    disamb = rep_skill.resolve_author_disambiguation(raw_query or author)
    canonical_author = disamb["primary_author"] if len(disamb["primary_author"]) >= len(author) else author

    # 合并书库检出与语义识别出的其他知名同名作家（去重并排除当前主作家）
    other_authors: List[str] = []
    for cand in list(disamb.get("other_candidates") or []) + list(llm_candidates):
        if cand and cand != canonical_author and cand not in other_authors:
            other_authors.append(cand)
    other_authors = other_authors[:3]

    # 若存在多位知名同名作家，在顶部先列举其他同名作家并说明按读者热度优先推荐首位
    disamb_header = ""
    if other_authors:
        others_str = "、".join(other_authors)
        disamb_header = (
            f"🔎 **同名知名作家还有**：{others_str}（回复对应全称可切换）\n"
            f"🏆 **按中文读者综合热度最高，优先推荐**：**{canonical_author}**\n\n"
        )

    top_books = rep_skill.fetch_author_top_books(canonical_author, top_k=4)
    if not top_books and canonical_author != author:
        top_books = rep_skill.fetch_author_top_books(author, top_k=4)

    if top_books:
        blocks = [
            f"**《{b['title']}》** ｜ {b['rating_display']}\n{_clean_short_intro(b['raw_intro'])}"
            for b in top_books
        ]
        return {
            "author_name": canonical_author,
            "author_recommend_result": {
                "author": canonical_author,
                "markdown": disamb_header + "\n\n".join(blocks),
            },
            "execution_logs": [f"完成作家《{canonical_author}》0-Token 极速代表作推荐"],
        }

    llm = get_llm(temperature=0.2, max_tokens=300)
    resp = llm.invoke([
        SystemMessage(content=AUTHOR_RECOMMEND_SYSTEM_PROMPT),
        HumanMessage(content=f"作家：{canonical_author}\n请推荐该作者评分最高的 3~4 部经典代表作并标注参考评分。"),
    ])

    return {
        "author_name": canonical_author,
        "author_recommend_result": {
            "author": canonical_author,
            "markdown": disamb_header + str(resp.content).strip(),
        },
        "token_records": [_extract_usage(resp)],
        "execution_logs": [f"完成作家《{canonical_author}》高分代表作推荐"],
    }


def book_dispatch_node(state: BookSearchState) -> Dict[str, Any]:
    """单书查询并行分发中转节点（用于配合条件边安全触发四路并行）。"""
    return {}


def library_scout_node(state: BookSearchState) -> Dict[str, Any]:
    """并行节点 A（0 Token）：检索当地著名公共大馆在架状态并按距用户由近到远计算四维通勤。"""
    cfg = AgentConfig()
    geo = state.get("geo_context") or {}
    meta = state.get("book_meta") or {}
    city, coords = geo.get("city", ""), geo.get("coords", "")
    query_key = meta.get("isbn") or meta.get("title") or state.get("book_name", "")

    lib_raw = opac_skill.search_library_by_city(query_key, detected_city=city)
    amap = amap_skill.AmapLBSClient(api_key=cfg.amap_api_key)

    nearest_available = []
    if lib_raw["opac_supported"] and lib_raw["available_branches"] and coords:
        for b in amap.rank_branches_by_distance(coords, lib_raw["available_branches"], city=city, top_k=2):
            nearest_available.append({**b, **amap.compare_commute_modes(coords, b["coords"], city=city)})
    elif not lib_raw["opac_supported"] and coords:
        for lb in amap.search_nearby_public_libraries(coords, limit=2):
            nearest_available.append({
                **lb,
                "loanable_count": "需核实",
                "call_no": "到馆查询",
                **amap.compare_commute_modes(coords, lb["coords"], city=city),
            })

    return {
        "library_report": {
            "system_name": lib_raw["system_name"],
            "opac_supported": lib_raw["opac_supported"],
            "nearest_available": nearest_available,
        },
        "execution_logs": [f"馆藏检索完成（匹配 {len(nearest_available)} 家最近大馆）"],
    }


def offline_store_node(state: BookSearchState) -> Dict[str, Any]:
    """并行节点 B（0 Token）：按动态半径扫描周边品牌实体书店并计算四维通勤。"""
    cfg = AgentConfig()
    geo = state.get("geo_context") or {}
    coords, city = geo.get("coords", ""), geo.get("city", "")
    radius_m = int(state.get("bookstore_radius_m") or 6000)

    amap = amap_skill.AmapLBSClient(api_key=cfg.amap_api_key)
    raw_stores = amap.search_nearby_bookstores(coords, radius_m=radius_m, limit=2) if coords else []
    enriched_stores = [{**s, **amap.compare_commute_modes(coords, s["coords"], city=city)} for s in raw_stores]

    return {
        "offline_report": {"radius_m": radius_m, "nearby_stores": enriched_stores},
        "execution_logs": [f"周边书店扫描完成（定位 {len(enriched_stores)} 家）"],
    }


def review_curator_node(state: BookSearchState) -> Dict[str, Any]:
    """并行节点 C（0 Token）：确定性采集多平台评分、贝叶斯平滑分与官方原版内容简介。"""
    meta = state.get("book_meta") or {}
    title = meta.get("title") or state.get("book_name", "")
    rep_data = rep_skill.fetch_book_reputation_and_synopsis(title, meta.get("isbn", ""))
    return {
        "review_report": rep_data,
        "execution_logs": ["口碑评分与原版梗概提取完成"],
    }


def online_channel_node(state: BookSearchState) -> Dict[str, Any]:
    """并行节点 D（0 Token）：抽样线上电商正版报价并估算目标城市快递时效。"""
    geo = state.get("geo_context") or {}
    meta = state.get("book_meta") or {}
    online_data = util_skill.fetch_online_prices_and_delivery(
        meta.get("title") or state.get("book_name", ""),
        meta.get("isbn", ""),
        float(meta.get("list_price") or 48.0),
        geo.get("city", ""),
    )
    return {
        "online_report": online_data,
        "execution_logs": [f"线上正版参考价 ¥{online_data['online_new_price']}"],
    }


def quality_auditor_node(state: BookSearchState) -> Dict[str, Any]:
    """质检与统计精算节点（0 Token）：判定是否触发扩大半径回环，并输出 5 渠道效用排序。"""
    cur_radius = int(state.get("bookstore_radius_m") or 6000)
    cur_retry = int(state.get("retry_count") or 0)

    audit_res = util_skill.run_quality_audit_and_utility_scoring(
        book_meta=state.get("book_meta") or {},
        library_report=state.get("library_report") or {},
        offline_report=state.get("offline_report") or {},
        review_report=state.get("review_report") or {},
        online_report=state.get("online_report") or {},
        preference=state.get("preference") or "综合均衡",
        bookstore_radius_m=cur_radius,
        retry_count=cur_retry,
    )

    if audit_res["needs_expanded_retry"]:
        return {
            "needs_expanded_retry": True,
            "bookstore_radius_m": audit_res["recommended_next_radius_m"],
            "retry_count": cur_retry + 1,
            "audit_utility_report": audit_res,
            "execution_logs": ["6km内无书店，自动扩大至15km回环补搜"],
        }

    return {
        "needs_expanded_retry": False,
        "audit_utility_report": audit_res,
        "execution_logs": ["统计效用排序完成"],
    }


def compact_commute_text(item: Dict[str, Any]) -> str:
    """将四维通勤信息浓缩为适合移动端窄屏展示的单行摘要。"""
    modes = item.get("modes") or {}
    dist_m = int(item.get("distance_m") or 0)
    parts: List[str] = []

    if dist_m <= 1500:
        if modes.get("bicycling"):
            parts.append(modes["bicycling"].split("(")[0].strip())
        if modes.get("walking"):
            parts.append(modes["walking"].split("(")[0].strip())
    else:
        if modes.get("bicycling") and dist_m <= 6000:
            parts.append(modes["bicycling"].split("(")[0].strip())
        if modes.get("transit") and "无需乘车" not in modes["transit"]:
            parts.append(modes["transit"])
        if modes.get("driving"):
            parts.append(modes["driving"])

    return (" / ".join(parts[:2]) if parts else "详见地图").replace("|", "｜")


def decision_advisor_node(state: BookSearchState) -> Dict[str, Any]:
    """终审决策节点：仅向 LLM 传入极简 5 行摘要生成 2 句行动拍板，并记录精确 Token 账单。"""
    meta = state.get("book_meta") or {}
    audit_rep = state.get("audit_utility_report") or {}
    on_rep = state.get("online_report") or {}
    lib_rep = state.get("library_report") or {}
    off_rep = state.get("offline_report") or {}

    title = meta.get("title") or state.get("book_name", "目标图书")
    top3 = [
        f"{c['channel']} | ¥{c['est_cost_yuan']} | {c['est_time_label']}"
        for c in (audit_rep.get("ranked_channels") or [])[:3]
    ]
    nearest_lib = (lib_rep.get("nearest_available") or [None])[0]
    nearest_store = (off_rep.get("nearby_stores") or [None])[0]

    compact_prompt = (
        f"书名：《{title}》｜定价：¥{meta.get('list_price', 48)}｜偏好：{state.get('preference', '综合均衡')}\n"
        f"前3推荐：{'；'.join(top3)}\n"
        f"最近可借馆：{nearest_lib['branch_name'] + ' 索书号 ' + nearest_lib['call_no'] if nearest_lib else '无'}\n"
        f"最近书店：{nearest_store['name'] if nearest_store else '无'}｜线上正版：¥{on_rep.get('online_new_price')}"
    )

    llm = get_llm(temperature=0.2, max_tokens=220)
    resp = llm.invoke([
        SystemMessage(content=EXECUTIVE_ADVISOR_SYSTEM_PROMPT),
        HumanMessage(content=compact_prompt),
    ])

    return {
        "advisor_advice_text": str(resp.content).strip(),
        "token_records": [_extract_usage(resp)],
        "execution_logs": ["终审决策生成完毕"],
    }
