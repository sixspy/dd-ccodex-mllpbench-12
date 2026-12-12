"""落册状态码。"""

from __future__ import annotations

IN_TRANSIT = "in_transit"
LANDED = "landed"
REJECTED = "rejected"
ARCHIVED = "archived"
ACKED = "acked"
NACKED = "nacked"
BATCH_PENDING = "batch_pending"
# 切口 12：批控账本状态（甲路径：半截批流整批连坐，不进落地主表）
BATCH_COMPLETE = "batch_complete"      # 齐套批，已放行落册
BATCH_REJECTED = "batch_rejected"      # 半截批流，整批作废、拒收廊留证

STATUS_LABELS = {
    IN_TRANSIT: "在途",
    LANDED: "已落地",
    REJECTED: "拒收廊",
    ARCHIVED: "已归档",
    ACKED: "已签收",
    NACKED: "拒签",
    BATCH_PENDING: "批暂存",
    BATCH_COMPLETE: "批齐套",
    BATCH_REJECTED: "批连坐作废",
}

# 批控灯态（批聚凑齐面 / 入站状态栏同源）
BATCH_LIGHT_LABELS = {
    "green": "齐套绿灯",
    "red": "残缺红灯",
    "amber": "杂字节黄灯",
}