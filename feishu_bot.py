"""飞书机器人 WebSocket 长连接服务入口。

支持以下交互能力：
1. 发送原生手机位置：持久化保存坐标并秒回确认；
2. 发送书名：异步运行四路并发多智能体，推送 Card Schema 2.0 蓝色全渠道购借看板；
3. 发送作家名：自动分流至轻量分支，推送 Card Schema 2.0 青绿色高分代表作推荐卡（仅评分与简介）；
4. 0 Token 个人想读清单与日志指令：`收藏 书名` / `删除 书名` / `/书单` / `/日志`。
"""

import json
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

import lark_oapi as lark
from lark_oapi.api.im.v1 import (
    CreateMessageRequest,
    CreateMessageRequestBody,
    P2ImMessageReceiveV1,
)

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from book_agent.configuration import AgentConfig
from book_agent.graph import build_book_finder_graph
from book_agent.logger import format_log_summary_text, record_agent_run
from book_agent.nodes import compact_commute_text
from book_agent.wishlist import add_to_wishlist, format_wishlist_text, remove_from_wishlist

cfg = AgentConfig()
if not cfg.is_feishu_configured():
    raise ValueError("尚未在 .env 中配置有效的 FEISHU_APP_ID 和 FEISHU_APP_SECRET")

lark_client = lark.Client.builder().app_id(cfg.feishu_app_id).app_secret(cfg.feishu_app_secret).build()
book_graph = build_book_finder_graph()

USER_LOC_FILE = PROJECT_ROOT / "data" / "feishu_user_locations.json"
USER_LOC_FILE.parent.mkdir(parents=True, exist_ok=True)
PROCESSED_MSG_IDS = set()


def _load_user_locations() -> Dict[str, Dict[str, str]]:
    if USER_LOC_FILE.exists():
        try:
            return json.loads(USER_LOC_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_user_location(open_id: str, coords: str, name: str) -> None:
    data = _load_user_locations()
    data[open_id] = {"coords": coords, "name": name}
    USER_LOC_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def send_text_to_chat(chat_id: str, text: str) -> None:
    """向指定飞书会话发送纯文本消息。"""
    req = (
        CreateMessageRequest.builder()
        .receive_id_type("chat_id")
        .request_body(
            CreateMessageRequestBody.builder()
            .receive_id(chat_id)
            .msg_type("text")
            .content(json.dumps({"text": text}, ensure_ascii=False))
            .build()
        )
        .build()
    )
    lark_client.im.v1.message.create(req)


def send_card_to_chat(chat_id: str, card_dict: Dict[str, Any]) -> None:
    """向指定飞书会话推送 Card Schema 2.0 交互卡片。"""
    req = (
        CreateMessageRequest.builder()
        .receive_id_type("chat_id")
        .request_body(
            CreateMessageRequestBody.builder()
            .receive_id(chat_id)
            .msg_type("interactive")
            .content(json.dumps(card_dict, ensure_ascii=False))
            .build()
        )
        .build()
    )
    resp = lark_client.im.v1.message.create(req)
    if not resp.success():
        print(f"[WARN] 飞书卡片推送失败: code={resp.code}, msg={resp.msg}")


def build_author_card_v2(result: Dict[str, Any]) -> Dict[str, Any]:
    """构建作家高分代表作推荐卡片（仅含评分与 1~2 句精炼简介，无购买渠道）。"""
    author_res = result.get("author_recommend_result") or {}
    author = author_res.get("author") or result.get("author_name", "目标作家")
    body_md = author_res.get("markdown") or "暂未检索到该作家的热门代表作。"

    return {
        "schema": "2.0",
        "config": {"wide_screen_mode": True},
        "header": {
            "template": "turquoise",
            "title": {"tag": "plain_text", "content": f"✍️ {author} · 热门高分作品推荐"},
        },
        "body": {
            "elements": [
                {"tag": "markdown", "content": body_md},
                {"tag": "hr"},
                {"tag": "markdown", "content": "💡 直接回复其中任意书名，即可查询当地图书馆与全渠道购借方案；发送「收藏 书名」可加入想读清单。"},
            ]
        },
    }


def build_book_card_v2(result: Dict[str, Any]) -> Dict[str, Any]:
    """构建全渠道单书寻书与购借决策卡片（Card Schema 2.0）。"""
    geo = result.get("geo_context") or {}
    meta = result.get("book_meta") or {}
    lib_rep = result.get("library_report") or {}
    off_rep = result.get("offline_report") or {}
    rev_rep = result.get("review_report") or {}
    on_rep = result.get("online_report") or {}
    audit_rep = result.get("audit_utility_report") or {}

    title = meta.get("title") or result.get("book_name", "目标图书")
    author = meta.get("author") or "未知作者"
    publisher = meta.get("publisher") or "未知出版社"
    list_price = meta.get("list_price") or 48.0

    plat_scores = [f"{p['platform']} **{p['display_score']}**" for p in (rev_rep.get("platforms") or [])]
    score_txt = " ｜ ".join(plat_scores) if plat_scores else "暂无公开评分"

    raw_syn = re.sub(r"\s+", " ", str(rev_rep.get("official_synopsis") or "")).strip()
    short_syn = (raw_syn[:150] + "...") if len(raw_syn) > 150 else raw_syn

    intro_md = (
        f"📍 **当前位置**：{geo.get('city', '')}{geo.get('district', '')} · {geo.get('address', '')}\n"
        f"📊 **全网口碑**：{score_txt}\n\n"
        f"📑 **内容梗概**\n{short_syn}"
    )

    nearest_libs = lib_rep.get("nearest_available") or []
    nearby_stores = off_rep.get("nearby_stores") or []
    channel_lines: List[str] = ["**⚡ 全渠道获取方案**"]

    for idx, ch in enumerate(audit_rep.get("ranked_channels") or []):
        tag = "<text_tag color='green'>首选</text_tag>" if idx == 0 else (
            "<text_tag color='turquoise'>推荐</text_tag>" if idx == 1 else (
                "<text_tag color='blue'>可选</text_tag>" if idx == 2 else "<text_tag color='neutral'>备选</text_tag>"
            )
        )
        c_type = ch.get("type", "")
        cost_txt = "**免费 ¥0**" if ch["est_cost_yuan"] == 0 else f"**约 ¥{ch['est_cost_yuan']}**"

        if c_type == "library" and nearest_libs:
            lb = nearest_libs[0]
            line = (
                f"{tag} 🏛️ **图书馆借阅** · {cost_txt}\n"
                f"　↳ {lb['branch_name']} · 在架 {lb['loanable_count']} 本 · 索书号 `{lb['call_no']}`\n"
                f"　↳ 交通：{compact_commute_text(lb)}"
            )
        elif c_type == "offline" and nearby_stores:
            st = nearby_stores[0]
            line = (
                f"{tag} 🏪 **线下书店自提** · {cost_txt}\n"
                f"　↳ {st['name']} · 距你 {st['distance_m']} 米 · 电话 `{st['tel']}`\n"
                f"　↳ 交通：{compact_commute_text(st)}"
            )
        elif c_type == "flash":
            line = f"{tag} 🛵 **同城外卖闪购** · {cost_txt} · 约 40~55 分钟送到家"
        elif c_type == "online":
            line = f"{tag} 📦 **电商正版新书** · {cost_txt} · {on_rep.get('discount_rate', '折扣价')} · {ch['est_time_label']}"
        elif c_type == "ebook":
            line = f"{tag} 📱 **线上电子书** · {cost_txt} · 微信读书已上架，0分钟即刻开读"
        else:
            line = f"{tag} {ch['channel']} · {cost_txt} · {ch['est_time_label']}"
        channel_lines.append(line)

    if not nearest_libs:
        channel_lines.append("<text_tag color='neutral'>暂无在架</text_tag> 🏛️ **图书馆借阅** · 当地主要公共馆当前已借出")

    advice_text = result.get("advisor_advice_text", "").strip()

    return {
        "schema": "2.0",
        "config": {"wide_screen_mode": True},
        "header": {
            "template": "blue",
            "title": {"tag": "plain_text", "content": f"📖 《{title}》寻书与购借看板"},
            "subtitle": {"tag": "plain_text", "content": f"{author} ｜ {publisher} ｜ 官方定价 ¥{list_price}"},
        },
        "body": {
            "elements": [
                {"tag": "markdown", "content": intro_md},
                {"tag": "hr"},
                {"tag": "markdown", "content": "\n\n".join(channel_lines)},
                {"tag": "hr"},
                {"tag": "markdown", "content": f"**🎯 最优方案建议**\n{advice_text}"},
            ]
        },
    }


def _run_agent_in_background(chat_id: str, open_id: str, user_text: str) -> None:
    """后台异步执行 LangGraph 工作流，规避飞书事件回调 3 秒超时重推。"""
    start_ts = time.time()
    result: Dict[str, Any] = {}
    try:
        saved_loc = _load_user_locations().get(open_id)
        phone_coords = saved_loc["coords"] if saved_loc else ""

        send_text_to_chat(chat_id, "🔍 正在查询相关内容，预计需要约 10 秒，请稍候...")

        result = book_graph.invoke({
            "user_query": user_text,
            "raw_location_input": phone_coords,
            "execution_logs": [],
            "token_records": [],
        })

        card = build_author_card_v2(result) if result.get("intent") == "author" else build_book_card_v2(result)
        send_card_to_chat(chat_id, card)

        log_entry = record_agent_run(user_text, result, time.time() - start_ts, status="success")
        print(f"[INFO] 完成[{log_entry['intent']}] {log_entry['target']} | {log_entry['duration_sec']}s | {log_entry['total_tokens']} tokens")
    except Exception as exc:
        record_agent_run(user_text, result, time.time() - start_ts, status="error", error_msg=str(exc))
        send_text_to_chat(chat_id, f"❌ 查询过程遇到异常，请稍后重试：{exc}")


def on_feishu_message(data: P2ImMessageReceiveV1) -> None:
    """飞书接收消息事件（im.v1.message.receive_v1）回调入口。"""
    msg = data.event.message
    msg_id, chat_id, msg_type = msg.message_id, msg.chat_id, msg.message_type
    open_id = data.event.sender.sender_id.open_id

    if msg_id in PROCESSED_MSG_IDS:
        return
    PROCESSED_MSG_IDS.add(msg_id)

    # 1. 接收手机原生位置消息
    if msg_type == "location":
        loc_data = json.loads(msg.content)
        lon, lat = str(loc_data.get("longitude", "")).strip(), str(loc_data.get("latitude", "")).strip()
        name = str(loc_data.get("name", "当前位置")).strip()
        if lon and lat:
            _save_user_location(open_id, f"{lon},{lat}", name)
            print(f"[INFO] 收到位置定位: {name} ({lon},{lat})")
            send_text_to_chat(chat_id, f"📍 已收到你的位置：{name}\n请直接发送你想查询的书名。")
        return

    # 2. 接收文本消息（优先响应 0 Token 书单与日志快捷指令）
    if msg_type == "text":
        raw_text = str(json.loads(msg.content).get("text", "")).strip()
        clean_text = re.sub(r"@_user_\d+\s*", "", raw_text).strip()
        if not clean_text:
            return

        if clean_text in ("/日志", "/统计", "日志", "工作日志"):
            send_text_to_chat(chat_id, format_log_summary_text(recent_n=5))
            return

        if clean_text in ("/书单", "书单", "想读清单", "我的书单"):
            send_text_to_chat(chat_id, format_wishlist_text(open_id))
            return

        if clean_text.startswith(("收藏", "+想读", "加入书单")):
            book_to_add = re.sub(r"^(收藏|\+想读|加入书单)\s*", "", clean_text).strip()
            send_text_to_chat(chat_id, add_to_wishlist(open_id, book_to_add))
            return

        if clean_text.startswith(("删除", "取消收藏", "移出书单")):
            book_to_del = re.sub(r"^(删除|取消收藏|移出书单)\s*", "", clean_text).strip()
            send_text_to_chat(chat_id, remove_from_wishlist(open_id, book_to_del))
            return

        print(f"[INFO] 收到查询请求: {clean_text}")
        threading.Thread(target=_run_agent_in_background, args=(chat_id, open_id, clean_text), daemon=True).start()


def main() -> None:
    event_handler = (
        lark.EventDispatcherHandler.builder("", "")
        .register_p2_im_message_receive_v1(on_feishu_message)
        .build()
    )
    ws_client = lark.ws.Client(
        app_id=cfg.feishu_app_id,
        app_secret=cfg.feishu_app_secret,
        event_handler=event_handler,
        log_level=lark.LogLevel.INFO,
    )
    print("[INFO] 飞书机器人 WebSocket 长连接已启动，等待接收消息...")
    ws_client.start()


if __name__ == "__main__":
    main()
