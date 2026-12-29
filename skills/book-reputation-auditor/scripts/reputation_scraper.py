"""多平台图书评分采集、贝叶斯收缩平滑、官方原版简介截取及作家代表作排序模块。"""

import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List
import httpx
from bs4 import BeautifulSoup

PROJECT_ROOT = Path(__file__).resolve().parents[3]
CACHE_DB_PATH = PROJECT_ROOT / "data" / "book_cache.db"

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125.0.0.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


def _read_cache(cache_key: str, max_age_seconds: int = 7 * 86400) -> Dict[str, Any]:
    """从本地 SQLite 读取有效期内（默认 7 天）的口碑缓存。"""
    if not CACHE_DB_PATH.exists():
        return {}
    try:
        with sqlite3.connect(CACHE_DB_PATH) as conn:
            row = conn.execute(
                "SELECT payload, updated_at FROM reputation_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if row and (time.time() - float(row[1]) < max_age_seconds):
                return json.loads(row[0])
    except Exception:
        return {}
    return {}


def _write_cache(cache_key: str, data: Dict[str, Any]) -> None:
    """将采集结果持久化写入本地 SQLite 数据库。"""
    CACHE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        with sqlite3.connect(CACHE_DB_PATH) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS reputation_cache (cache_key TEXT PRIMARY KEY, payload TEXT, updated_at REAL)"
            )
            conn.execute(
                "INSERT OR REPLACE INTO reputation_cache (cache_key, payload, updated_at) VALUES (?, ?, ?)",
                (cache_key, json.dumps(data, ensure_ascii=False), time.time()),
            )
    except Exception:
        pass


def compute_bayesian_rating(platforms: List[Dict[str, Any]], prior_m: int = 500, prior_c: float = 7.3) -> Dict[str, Any]:
    """计算跨平台贝叶斯加权平滑评分：WR = (v/(v+m))*R + (m/(v+m))*C。"""
    total_votes = 0
    weighted_sum = 0.0
    for p in platforms:
        score = float(p.get("score_10") or 0.0)
        votes = int(p.get("votes") or 0)
        if score > 0 and votes > 0:
            total_votes += votes
            weighted_sum += score * votes
        elif score > 0:
            total_votes += 50
            weighted_sum += score * 50

    if total_votes == 0:
        return {"raw_avg_10": 0.0, "bayesian_score_10": prior_c, "total_sample_votes": 0}

    raw_r = weighted_sum / total_votes
    wr = (total_votes / (total_votes + prior_m)) * raw_r + (prior_m / (total_votes + prior_m)) * prior_c
    return {
        "raw_avg_10": round(raw_r, 2),
        "bayesian_score_10": round(wr, 2),
        "total_sample_votes": total_votes,
    }


def fetch_book_reputation_and_synopsis(book_title: str, isbn: str = "") -> Dict[str, Any]:
    """采集豆瓣读书、微信读书纯净评分、电子书状态与现成官方内容简介原文。"""
    clean_title = re.sub(r"[《》]", "", book_title).strip()
    cache_key = f"book_{clean_title}_{isbn}".strip("_")
    cached = _read_cache(cache_key)
    if cached:
        cached["from_cache"] = True
        return cached

    platforms: List[Dict[str, Any]] = []
    official_synopsis = ""
    weread_info: Dict[str, Any] = {"available": False}

    with httpx.Client(headers=DEFAULT_HEADERS, follow_redirects=True, timeout=8.0) as client:
        # 1. 豆瓣读书公开检索
        try:
            sug = client.get(
                "https://book.douban.com/j/subject_suggest",
                params={"q": clean_title},
                headers={**DEFAULT_HEADERS, "Referer": "https://book.douban.com/"},
            )
            if sug.status_code == 200 and sug.json():
                douban_url = sug.json()[0].get("url", "")
                if douban_url:
                    detail_resp = client.get(douban_url, headers={**DEFAULT_HEADERS, "Referer": "https://book.douban.com/"})
                    if detail_resp.status_code == 200:
                        soup = BeautifulSoup(detail_resp.text, "lxml")
                        score_el = soup.select_one("strong.rating_num")
                        votes_el = soup.select_one("span[property='v:votes']")
                        score_txt = score_el.get_text(strip=True) if score_el else ""
                        votes_txt = votes_el.get_text(strip=True) if votes_el else "0"

                        if score_txt and score_txt.replace(".", "").isdigit():
                            platforms.append({
                                "platform": "豆瓣读书",
                                "display_score": score_txt,
                                "score_10": float(score_txt),
                                "votes": int(votes_txt) if votes_txt.isdigit() else 0,
                            })

                        intros = soup.select("div#link-report div.intro")
                        if intros:
                            raw_intro = intros[-1].get_text("\n", strip=True)
                            if len(raw_intro) > 30:
                                official_synopsis = raw_intro[:450] + ("..." if len(raw_intro) > 450 else "")
        except Exception:
            pass

        # 2. 微信读书公开检索（检查前 3 条提高匹配命中率）
        try:
            wr_resp = client.get("https://weread.qq.com/web/search/global", params={"keyword": clean_title})
            if wr_resp.status_code == 200:
                for entry in (wr_resp.json().get("books") or [])[:3]:
                    b_info = entry.get("bookInfo") or {}
                    wr_title = str(b_info.get("title", ""))
                    if clean_title[:2] in wr_title or wr_title[:2] in clean_title:
                        new_rating = int(b_info.get("newRating") or 0)
                        rating_cnt = int(b_info.get("newRatingCount") or 0)
                        wr_intro = str(b_info.get("intro") or "").strip()

                        weread_info = {"available": True, "title": wr_title}
                        if new_rating > 0:
                            platforms.append({
                                "platform": "微信读书",
                                "display_score": f"{new_rating / 10:.1f}%",
                                "score_10": round(new_rating / 100.0, 2),
                                "votes": rating_cnt,
                            })
                        if not official_synopsis and len(wr_intro) > 25:
                            official_synopsis = wr_intro[:450] + ("..." if len(wr_intro) > 450 else "")
                        break
        except Exception:
            pass

    # 3. 公开搜索兜底
    if not any(p["platform"] == "豆瓣读书" for p in platforms) or not official_synopsis:
        try:
            from ddgs import DDGS
            for r in list(DDGS().text(f"《{clean_title}》 豆瓣 评分 简介", max_results=4)):
                body = str(r.get("body", "")).strip()
                if not any(p["platform"] == "豆瓣读书" for p in platforms):
                    m = re.search(r"豆瓣.*?([5-9]\.\d)\s*分?", body + str(r.get("title", "")))
                    if m:
                        platforms.append({
                            "platform": "豆瓣读书",
                            "display_score": m.group(1),
                            "score_10": float(m.group(1)),
                            "votes": 300,
                        })
                if not official_synopsis and len(body) > 30:
                    official_synopsis = body[:200]
        except Exception:
            pass

    payload = {
        "book_title": clean_title,
        "platforms": platforms,
        "bayesian_stats": compute_bayesian_rating(platforms),
        "official_synopsis": official_synopsis or "暂未检索到现成官方简介。",
        "weread_ebook": weread_info,
        "from_cache": False,
    }
    _write_cache(cache_key, payload)
    return payload


def _normalize_author_name(raw_author: str) -> str:
    """清洗作家姓名中的国籍前缀与著/译后缀，统一中文间隔号为标准全称。"""
    name = re.sub(r"[\[\(（【][^\]\)）】]{1,6}[\]\)）】]", "", raw_author or "")
    name = re.sub(r"\s*(著|编著|编|译|等|原著)$", "", name.strip())
    name = re.sub(r"[・•\.·\s]+", "·", name).strip("·")
    # 过滤多人合著（含多个独立人名）
    if " " in name or "、" in name or "/" in name:
        return ""
    return name


def resolve_author_disambiguation(query_author: str) -> Dict[str, Any]:
    """按中文阅读平台累计读者评价人数（客观热度标准）对同名作家消歧并归一化为标准全称。

    Returns:
        包含 primary_author（热度最高作家全称）、other_candidates（其他知名同名作家全称列表）
        及 primary_votes（累计评价人数）的字典。
    """
    kw = query_author.strip()
    votes_by_author: Dict[str, int] = {}

    try:
        with httpx.Client(headers=DEFAULT_HEADERS, timeout=6.0) as client:
            resp = client.get("https://weread.qq.com/web/search/global", params={"keyword": kw})
            if resp.status_code == 200:
                for entry in (resp.json().get("books") or []):
                    b = entry.get("bookInfo") or {}
                    norm_name = _normalize_author_name(str(b.get("author", "")))
                    votes = int(b.get("newRatingCount") or 0)
                    if norm_name and kw in norm_name and votes > 0:
                        votes_by_author[norm_name] = votes_by_author.get(norm_name, 0) + votes
    except Exception:
        pass

    if not votes_by_author:
        return {"primary_author": kw, "other_candidates": [], "primary_votes": 0}

    ranked = sorted(votes_by_author.items(), key=lambda x: x[1], reverse=True)
    primary_author, primary_votes = ranked[0]
    # 仅保留热度达到一定门槛且与主作家不同的知名同名作家（最多列举 3 位）
    others = [au for au, v in ranked[1:] if au != primary_author and v >= 100][:3]
    return {
        "primary_author": primary_author,
        "other_candidates": others,
        "primary_votes": primary_votes,
    }


def fetch_author_top_books(author_name: str, top_k: int = 4) -> List[Dict[str, Any]]:
    """检索指定作者评分与热度靠前的代表作列表（自动过滤套装、合集与重复版）。

    排序策略采用高门槛贝叶斯收缩分（m=3000），确保经典高热度代表作排在冷门小样本书之前。
    """
    clean_author = author_name.strip()
    cache_key = f"author_{clean_author}"
    cached = _read_cache(cache_key)
    if cached and cached.get("books"):
        return cached["books"][:top_k]

    candidates: List[Dict[str, Any]] = []
    seen_titles = set()
    skip_words = ("全集", "套装", "合集", "作品集", "共", "册", "有声", "轻经典", "文集")

    try:
        with httpx.Client(headers=DEFAULT_HEADERS, timeout=8.0) as client:
            resp = client.get("https://weread.qq.com/web/search/global", params={"keyword": clean_author})
            if resp.status_code == 200:
                for entry in (resp.json().get("books") or []):
                    b = entry.get("bookInfo") or {}
                    b_author = str(b.get("author", ""))
                    b_title = str(b.get("title", "")).strip()
                    # 去除副标题或版本括号用于去重
                    core_title = re.split(r"[（(：:·]", b_title)[0].strip()

                    if clean_author not in b_author or not core_title or core_title in seen_titles:
                        continue
                    if any(sw in b_title for sw in skip_words):
                        continue

                    rating_pct = int(b.get("newRating") or 0) / 10.0
                    votes = int(b.get("newRatingCount") or 0)
                    intro = re.sub(r"\s+", " ", str(b.get("intro") or "")).strip()
                    if rating_pct <= 0 or votes < 200:
                        continue

                    # 贝叶斯热度综合分（m=3000, C=75.0%）兼顾高口碑与代表作国民度
                    bayesian_rank_score = (votes / (votes + 3000.0)) * rating_pct + (3000.0 / (votes + 3000.0)) * 75.0
                    seen_titles.add(core_title)
                    candidates.append({
                        "title": core_title,
                        "rating_display": f"微信读书 {rating_pct:.1f}%",
                        "votes": votes,
                        "rank_score": round(bayesian_rank_score, 2),
                        "raw_intro": intro[:260],
                    })
    except Exception:
        pass

    candidates.sort(key=lambda x: x["rank_score"], reverse=True)
    top_books = candidates[:top_k]
    if top_books:
        _write_cache(cache_key, {"author": clean_author, "books": top_books})
    return top_books
