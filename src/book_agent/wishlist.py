"""个人想读清单（Wish List）本地持久化管理模块（0 Token 消耗，按用户 open_id 隔离）。"""

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WISHLIST_FILE = PROJECT_ROOT / "data" / "feishu_wishlists.json"


def _load_all() -> Dict[str, List[Dict[str, str]]]:
    if WISHLIST_FILE.exists():
        try:
            return json.loads(WISHLIST_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_all(data: Dict[str, List[Dict[str, str]]]) -> None:
    WISHLIST_FILE.parent.mkdir(parents=True, exist_ok=True)
    WISHLIST_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def add_to_wishlist(open_id: str, raw_book: str) -> str:
    """将指定书名加入个人想读清单（自动去重）。"""
    title = re.sub(r"[《》]", "", raw_book).strip()
    if not title:
        return "请在「收藏」后面加上书名。"

    data = _load_all()
    user_list = data.get(open_id, [])
    if any(item["title"] == title for item in user_list):
        return f"📌 《{title}》已在你的想读清单中。"

    user_list.append({"title": title, "added_at": datetime.now().strftime("%Y-%m-%d")})
    data[open_id] = user_list
    _save_all(data)
    return f"✅ 已将《{title}》加入想读清单（当前共 {len(user_list)} 本，发送 /书单 可随时查看）。"


def remove_from_wishlist(open_id: str, raw_book: str) -> str:
    """从个人想读清单中移除指定书名。"""
    title = re.sub(r"[《》]", "", raw_book).strip()
    data = _load_all()
    user_list = data.get(open_id, [])
    new_list = [item for item in user_list if item["title"] != title]

    if len(new_list) == len(user_list):
        return f"未在想读清单中找到《{title}》。"

    data[open_id] = new_list
    _save_all(data)
    return f"🗑️ 已将《{title}》从想读清单中移除（剩余 {len(new_list)} 本）。"


def format_wishlist_text(open_id: str) -> str:
    """格式化输出个人想读清单文本。"""
    user_list = _load_all().get(open_id, [])
    if not user_list:
        return "📚 你的想读清单目前为空。\n发送「收藏 书名」即可随时记录想看的书。"

    lines = [f"📚 我的想读清单（共 {len(user_list)} 本）"]
    for idx, item in enumerate(user_list, 1):
        lines.append(f"{idx}. 《{item['title']}》  ({item['added_at']})")
    lines.append("\n直接回复其中任意书名，即可查询借阅与购买方案；发送「删除 书名」可移除。")
    return "\n".join(lines)
