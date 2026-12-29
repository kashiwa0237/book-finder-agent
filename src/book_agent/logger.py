"""结构化运行日志落盘与 Token 成本统计模块（JSONL 格式）。"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOG_FILE = PROJECT_ROOT / "logs" / "agent_runs.jsonl"


def record_agent_run(
    user_query: str,
    result_state: Dict[str, Any],
    duration_sec: float,
    status: str = "success",
    error_msg: str = "",
) -> Dict[str, Any]:
    """将单次工作流执行耗时、意图类型与精确 Token 账单追加写入 logs/agent_runs.jsonl。"""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

    token_records = result_state.get("token_records") or []
    prompt_tokens = sum(int(t.get("input_tokens", 0)) for t in token_records)
    completion_tokens = sum(int(t.get("output_tokens", 0)) for t in token_records)
    total_tokens = prompt_tokens + completion_tokens
    est_cost_rmb = round((prompt_tokens * 2.0 + completion_tokens * 3.0) / 1_000_000, 6)

    geo = result_state.get("geo_context") or {}
    meta = result_state.get("book_meta") or {}
    intent = result_state.get("intent", "book")
    target = (
        result_state.get("author_name", "")
        if intent == "author"
        else (meta.get("title") or result_state.get("book_name", ""))
    )

    entry = {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "status": status,
        "intent": intent,
        "user_query": user_query,
        "target": target,
        "city": geo.get("city", ""),
        "duration_sec": round(duration_sec, 2),
        "llm_calls": len(token_records),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "est_cost_rmb": est_cost_rmb,
        "error": error_msg,
    }

    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def load_recent_logs(limit: int = 50) -> List[Dict[str, Any]]:
    """读取最近 limit 条结构化执行日志。"""
    if not LOG_FILE.exists():
        return []
    lines = [ln.strip() for ln in LOG_FILE.read_text(encoding="utf-8").splitlines() if ln.strip()]
    records: List[Dict[str, Any]] = []
    for ln in lines[-limit:]:
        try:
            records.append(json.loads(ln))
        except Exception:
            continue
    return records


def format_log_summary_text(recent_n: int = 5) -> str:
    """生成面向移动端的运行统计与 Token 成本简报文本。"""
    records = load_recent_logs(limit=200)
    if not records:
        return "📋 暂无历史查询日志。"

    total_runs = len(records)
    avg_sec = round(sum(float(r.get("duration_sec", 0)) for r in records) / total_runs, 1)
    total_tok = sum(int(r.get("total_tokens", 0)) for r in records)
    total_rmb = round(sum(float(r.get("est_cost_rmb", 0)) for r in records), 4)

    lines = [
        "📊 寻书 Agent 运行日志与成本简报",
        f"• 累计查询：{total_runs} 次 ｜ 平均耗时：{avg_sec} 秒",
        f"• 累计消耗：{total_tok:,} Tokens ｜ 估算花费：约 ¥{total_rmb}",
        f"\n🕒 最近 {min(recent_n, total_runs)} 条记录：",
    ]
    for r in reversed(records[-recent_n:]):
        icon = "✅" if r.get("status") == "success" else "❌"
        tag = "作家" if r.get("intent") == "author" else "书目"
        lines.append(
            f"{icon} [{r['timestamp'][5:16]}] [{tag}] {r.get('target') or r.get('user_query')}"
            f" · {r.get('duration_sec')}s · {r.get('total_tokens')}tok"
        )
    return "\n".join(lines)
