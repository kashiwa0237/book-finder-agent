"""LangGraph 多智能体工作流状态图组装模块（入口双意图分流 + 四路并行 + 条件回环）。"""

from langgraph.graph import END, START, StateGraph
from book_agent.nodes import (
    author_recommend_node,
    book_dispatch_node,
    decision_advisor_node,
    library_scout_node,
    offline_store_node,
    online_channel_node,
    quality_auditor_node,
    resolver_node,
    review_curator_node,
)
from book_agent.state import BookSearchState


def route_after_resolver(state: BookSearchState) -> str:
    """入口意图条件路由：作家检索分流至轻量推荐节点，书目检索进入四路并发看板分支。"""
    return "author_recommend" if state.get("intent") == "author" else "book_dispatch"


def route_after_quality_audit(state: BookSearchState) -> str:
    """质检节点后的条件回环路由：周边无书店时打回放大半径补搜，否则进入终审决策。"""
    return "retry_offline" if state.get("needs_expanded_retry") else "proceed_advisor"


def build_book_finder_graph():
    """构建并编译完整的双意图路由 + 四路并发 + 条件回环多智能体状态图。"""
    builder = StateGraph(BookSearchState)

    builder.add_node("resolver", resolver_node)
    builder.add_node("author_recommend", author_recommend_node)
    builder.add_node("book_dispatch", book_dispatch_node)
    builder.add_node("library_scout", library_scout_node)
    builder.add_node("offline_store", offline_store_node)
    builder.add_node("review_curator", review_curator_node)
    builder.add_node("online_channel", online_channel_node)
    builder.add_node("quality_auditor", quality_auditor_node)
    builder.add_node("decision_advisor", decision_advisor_node)

    builder.add_edge(START, "resolver")

    # 入口双意图条件分流
    builder.add_conditional_edges(
        "resolver",
        route_after_resolver,
        {"author_recommend": "author_recommend", "book_dispatch": "book_dispatch"},
    )
    builder.add_edge("author_recommend", END)

    # 单书查询分支：四路并发分发（Fan-out）与质检汇聚（Fan-in）
    for worker in ("library_scout", "offline_store", "review_curator", "online_channel"):
        builder.add_edge("book_dispatch", worker)
        builder.add_edge(worker, "quality_auditor")

    # 质检条件回环边
    builder.add_conditional_edges(
        "quality_auditor",
        route_after_quality_audit,
        {"retry_offline": "offline_store", "proceed_advisor": "decision_advisor"},
    )
    builder.add_edge("decision_advisor", END)

    return builder.compile()


book_finder_graph = build_book_finder_graph()
