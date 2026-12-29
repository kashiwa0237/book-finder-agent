"""LangGraph 多智能体全局共享状态（State Schema）定义模块。"""

import operator
from typing import Annotated, Any, Dict, List, Optional, TypedDict


class GeoContext(TypedDict, total=False):
    """动态识别出的用户地理上下文。"""

    coords: str
    province: str
    city: str
    district: str
    address: str
    locate_method: str


class BookMeta(TypedDict, total=False):
    """目标图书标准编目元数据。"""

    title: str
    author: str
    publisher: str
    isbn: str
    list_price: float


class BookSearchState(TypedDict, total=False):
    """贯穿全流程的共享状态字典，支持“查书看板”与“搜作者荐书”双模式路由。"""

    # 输入与意图分流
    user_query: str
    intent: str                      # "book"（全渠道购借看板）或 "author"（作家高分作品推荐）
    book_name: str
    author_name: str
    author_candidates: List[str]     # 存在同名歧义时识别出的知名同名作家全称列表
    raw_location_input: str
    preference: str

    # 作家推荐分支产出
    author_recommend_result: Dict[str, Any]

    # 单书检索前置锚定产出
    geo_context: Optional[GeoContext]
    book_meta: Optional[BookMeta]

    # 四路并发情报采集产出
    library_report: Dict[str, Any]
    offline_report: Dict[str, Any]
    review_report: Dict[str, Any]
    online_report: Dict[str, Any]

    # 条件回环控制与多属性效用精算产出
    bookstore_radius_m: int
    retry_count: int
    needs_expanded_retry: bool
    audit_utility_report: Dict[str, Any]

    # 终审顾问产出
    advisor_advice_text: str

    # 并发日志与精确 Token 计量归约列表
    execution_logs: Annotated[List[str], operator.add]
    token_records: Annotated[List[Dict[str, int]], operator.add]
