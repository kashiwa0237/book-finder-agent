---
name: cn-library-opac-scout
description: 根据动态识别的城市路由至对应公共图书馆 Interlib OPAC 系统，实时检索面向公众开放的主要省/市/区级图书馆在架馆藏、索书号及国家标准编目元数据（13位ISBN、作者、出版社、官方定价）。
---

# 中国公共图书馆 OPAC 动态路由检索技能

## 核心流程
1. **编目与定价锚定**：调用 `lookup_book_catalog_meta(query)` 获取标准书名、13 位 ISBN 与官方定价 `list_price`。
2. **动态城市路由与场馆净化**：调用 `search_library_by_city(query, detected_city)` 匹配对应城市 OPAC，源头过滤非公开内部网点、社区微型书屋及不可外借书库。
