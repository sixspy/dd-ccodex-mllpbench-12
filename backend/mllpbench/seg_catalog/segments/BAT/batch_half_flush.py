"""切口 12 · 段型 BAT · batch_half_flush（已接线 · 甲路径回滚批）。

落账口径（全院唯一，半途不得换口）：同一批 MLLP 多帧封包流中只要末帧
缺失结束定界字节 ``0x1C 0x0D`` 形成半截批流，整批全部连坐作废——正式
落地册零增、绝不提前落槽；半截残帧剥离进拒收廊持久化留证，批控账本
（batch_ledger）与入站状态栏、落地主表三处同源，齐套才点绿灯。

接线位置：
- ``mllpbench.framing.batch_gate.judge_batch``：批齐套闸门
- ``mllpbench.ingest.pipeline.IngestPipeline.ingest_batch``：原子落账
- ``mllpbench.store.repos.BatchRepo``：批控账本持久化
"""
from __future__ import annotations

CUT_ID = 12
SEG_TYPE = "BAT"
SLUG = "batch_half_flush"
TITLE = "批缓冲半落库"
SYMPTOM = "批尾未到仍升正式册"
H3_AXIS = "回滚批 vs 半批廊"
POLICY = "rollback_batch"  # 甲路径：整批连坐作废，落地册零增


def wired() -> bool:
    return True


def fault_card() -> dict:
    return {
        "cut_id": CUT_ID,
        "seg_type": SEG_TYPE,
        "slug": SLUG,
        "title": TITLE,
        "symptom": SYMPTOM,
        "h3_axis": H3_AXIS,
        "wired": wired(),
        "policy": POLICY,
    }
