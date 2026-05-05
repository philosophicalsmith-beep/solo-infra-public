"""NetWeave 关系管理公开接口。

当前只暴露 MVP 所需的三类能力：
1. 联系人基础 CRUD（当前先落 create/list）
2. 互动记录写入与读取
3. 关系维护到期摘要
"""

from services.netweave.store import (
    archive_contact,
    create_contact,
    get_contact,
    init_netweave_tables,
    list_contacts,
    list_follow_up_queue,
    list_interactions,
    record_interaction,
    summarize_maintenance_due,
    update_contact,
)

__all__ = [
    "create_contact",
    "get_contact",
    "init_netweave_tables",
    "archive_contact",
    "list_contacts",
    "list_follow_up_queue",
    "list_interactions",
    "record_interaction",
    "summarize_maintenance_due",
    "update_contact",
]