"""接收管线：MLLP 解帧 → HL7 扫描 → 路由 → 落册。"""

from __future__ import annotations

import json
import threading
import uuid
from dataclasses import dataclass, field

from mllpbench.framing.batch_gate import (
    BATCH_HALF_FLUSH,
    LIGHT_GREEN,
    BatchVerdict,
    judge_batch,
    split_half_frame,
)
from mllpbench.framing.mllp_codec import MllpFrameError, unwrap_lenient, wrap_hl7_body
from mllpbench.framing.stream_scanner import scan_stream
from mllpbench.hl7.scanner import Hl7ScanError, scan_message
from mllpbench.hl7.validators import (
    validate_ack_code,
    validate_obr_chain,
    validate_pid_registered,
    validate_structure,
    validate_version,
)
from mllpbench.ledger.book import LandingBook
from mllpbench.ledger.status_codes import (
    BATCH_COMPLETE,
    BATCH_REJECTED,
    IN_TRANSIT,
    LANDED,
    REJECTED,
)
from mllpbench.router.engine import RouterEngine
from mllpbench.settings import QUEUE_HARD_LIMIT, QUEUE_SOFT_LIMIT
from mllpbench.store.repos import (
    BatchRepo,
    PatientRepo,
    QueueStatsRepo,
    RejectRepo,
    dumps_issues,
)

# 半截批流并发涌入时的进程内串行闸门（SQLite 单连接之外的第二道保险）
_BATCH_LOCK = threading.RLock()


@dataclass
class IngestReport:
    frames: int = 0
    message_id: int | None = None
    control_id: str = ""
    status: str = ""
    issues: list[str] = field(default_factory=list)
    route_profile: str = ""
    next_hop: str = ""


@dataclass
class BatchIngestResult:
    """批灌入结果：闸门判定 + 逐帧报告（连坐时 reports 必为空）。"""

    batch_key: str
    releasable: bool
    light: str
    reason: str
    complete: bool
    frame_count: int
    expected_frames: int
    landed_delta: int
    reports: list[IngestReport] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    reject_id: int | None = None
    half_frame_hex: str = ""


class IngestPipeline:
    def __init__(self, store) -> None:
        self.store = store
        self.book = LandingBook(store)
        self.patients = PatientRepo(store)
        self.rejects = RejectRepo(store)
        self.batches = BatchRepo(store)
        self.queue = QueueStatsRepo(store)
        self.router = RouterEngine()

    def ingest_bytes(
        self,
        blob: bytes,
        *,
        source_facility: str = "LAB",
        batch_key: str | None = None,
        expected_frames: int | None = None,
    ) -> list[IngestReport]:
        """兼容旧入口：内部一律走批控闸门（甲路径唯一口径）。"""
        return self.ingest_batch(
            blob,
            source_facility=source_facility,
            batch_key=batch_key,
            expected_frames=expected_frames,
        ).reports

    def ingest_batch(
        self,
        blob: bytes,
        *,
        source_facility: str = "LAB",
        batch_key: str | None = None,
        expected_frames: int | None = None,
    ) -> BatchIngestResult:
        """MLLP 多帧批封包原子落账。

        甲路径：末帧缺 0x1C 0x0D 的半截批流，闸门在任何落地册写入之前
        判红，整批连坐作废（落地册零增），残帧入拒收廊持久化留证。
        """
        key = batch_key or f"BAT-{uuid.uuid4().hex[:12]}"
        with _BATCH_LOCK:
            verdict = judge_batch(blob, batch_key=key, expected_frames=expected_frames)

            if not verdict.releasable:
                return self._reject_whole_batch(blob, verdict)

            reports: list[IngestReport] = []
            landed_ids: list[int] = []
            scan = scan_stream(blob)
            for frame in scan.frames:
                rep = self.ingest_text(frame.text(), source_facility=source_facility)
                reports.append(rep)
                if rep.message_id is not None and rep.status == LANDED:
                    landed_ids.append(rep.message_id)

            self.batches.upsert(
                {
                    "batch_key": key,
                    "status": BATCH_COMPLETE,
                    "light": verdict.light,
                    "reason": verdict.reason,
                    "expected_frames": verdict.expected_frames,
                    "frame_count": verdict.frame_count,
                    "byte_size": len(blob),
                    "leftover_bytes": verdict.leftover_bytes,
                    "landed_message_ids": json.dumps(landed_ids),
                    "half_frame_hex": "",
                    "issues_json": dumps_issues(verdict.issues),
                }
            )
            return BatchIngestResult(
                batch_key=key,
                releasable=True,
                light=verdict.light,
                reason=verdict.reason,
                complete=verdict.complete,
                frame_count=verdict.frame_count,
                expected_frames=verdict.expected_frames,
                landed_delta=len(landed_ids),
                reports=reports,
                issues=list(verdict.issues),
            )

    def _reject_whole_batch(self, blob: bytes, verdict: BatchVerdict) -> BatchIngestResult:
        """整批连坐：落地册零写入，残帧剥离进拒收廊，批控账本记红灯。"""
        half_frame = split_half_frame(blob)
        detail = json.dumps(
            {
                "batch_key": verdict.batch_key,
                "reason": verdict.reason,
                "frame_count": verdict.frame_count,
                "expected_frames": verdict.expected_frames,
                "leftover_bytes": verdict.leftover_bytes,
                "half_frame_hex": verdict.half_frame_hex or half_frame.hex(" "),
                "issues": verdict.issues,
            },
            ensure_ascii=False,
        )
        reject_id = self.rejects.add(verdict.batch_key, BATCH_HALF_FLUSH, detail)
        self.batches.upsert(
            {
                "batch_key": verdict.batch_key,
                "status": BATCH_REJECTED,
                "light": verdict.light,
                "reason": verdict.reason,
                "expected_frames": verdict.expected_frames,
                "frame_count": verdict.frame_count,
                "byte_size": len(blob),
                "leftover_bytes": verdict.leftover_bytes,
                "landed_message_ids": "[]",
                "half_frame_hex": verdict.half_frame_hex or half_frame.hex(" "),
                "issues_json": dumps_issues(verdict.issues),
            }
        )
        return BatchIngestResult(
            batch_key=verdict.batch_key,
            releasable=False,
            light=verdict.light,
            reason=verdict.reason,
            complete=False,
            frame_count=verdict.frame_count,
            expected_frames=verdict.expected_frames,
            landed_delta=0,
            reports=[],
            issues=list(verdict.issues),
            reject_id=reject_id,
            half_frame_hex=verdict.half_frame_hex or half_frame.hex(" "),
        )

    def ingest_text(self, text: str, *, source_facility: str = "LAB") -> IngestReport:
        report = IngestReport()
        try:
            msg = scan_message(text)
        except Hl7ScanError as err:
            report.issues.append(str(err))
            self.rejects.add("", "hl7_scan", str(err))
            report.status = REJECTED
            return report
        control_id = msg.control_id()
        report.control_id = control_id
        report.issues.extend(msg.issues)
        report.issues.extend(validate_structure(msg))
        report.issues.extend(validate_version(msg))
        report.issues.extend(validate_pid_registered(msg, self.patients.all_ids()))
        report.issues.extend(validate_obr_chain(msg))
        decision = self.router.decide(msg, source_facility=source_facility)
        report.route_profile = decision.profile_code
        report.next_hop = decision.next_hop
        report.issues.extend(decision.issues)
        depth = self.book.messages.count_in_transit()
        self.queue.bump_depth(depth + 1)
        if depth >= QUEUE_SOFT_LIMIT:
            report.issues.append("quota_soft")
        if depth >= QUEUE_HARD_LIMIT:
            report.issues.append("quota_hard")
        status = IN_TRANSIT if decision.accepted else REJECTED
        if decision.accepted and not report.issues:
            status = LANDED
        message_id = self.book.record_inbound(
            control_id=control_id or f"anon-{len(text)}",
            message_type=msg.message_type(),
            payload_text=text,
            route_profile=decision.profile_code,
            status=status,
            issues_json=dumps_issues(report.issues),
        )
        report.message_id = message_id
        report.status = status
        if status == REJECTED:
            self.rejects.add(control_id, "route_or_validate", json.dumps(report.issues, ensure_ascii=False))
        return report

    def ingest_ack_only(self, text: str) -> IngestReport:
        report = IngestReport()
        try:
            msg = scan_message(text)
        except Hl7ScanError as err:
            report.issues.append(str(err))
            return report
        msa = msg.segment("MSA")
        if msa is None:
            report.issues.append("ack_without_msa")
        else:
            code = msa.fields[1] if len(msa.fields) > 1 else ""
            report.issues.extend(validate_ack_code(code))
        control_id = msg.control_id()
        report.control_id = control_id
        parent = self.book.by_control(control_id)
        if parent is None:
            report.issues.append("ack_without_msg")
        return report

    def wrap_preview(self, text: str) -> dict:
        try:
            raw = wrap_hl7_body(text)
        except MllpFrameError as err:
            return {"ok": False, "error": str(err)}
        frame, rest, warnings = unwrap_lenient(raw)
        return {
            "ok": True,
            "byte_length": len(raw),
            "warnings": warnings,
            "rest_length": len(rest),
            "frame_bytes": len(frame.payload) if frame else 0,
        }