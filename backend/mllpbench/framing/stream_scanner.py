"""字节流上连续切 MLLP 帧。"""

from __future__ import annotations

from dataclasses import dataclass, field

from mllpbench.framing.constants import CR, EB, SB
from mllpbench.framing.mllp_codec import MllpFrame, MllpFrameError, unwrap_single

# 流扫描收尾状态
TAIL_CLEAN = "clean"            # 全部字节均构成完整帧，无尾缀
TAIL_TRUNCATED = "truncated"    # 尾段已出现 SB 但缺 0x1C 0x0D（半截批流）
TAIL_NOISE = "noise"            # 帧间残留不含 SB 的杂字节


@dataclass
class ScanStats:
    frames: int = 0
    bytes_consumed: int = 0
    skipped_leading: int = 0
    double_eb_hits: int = 0


@dataclass
class StreamScanResult:
    frames: list[MllpFrame] = field(default_factory=list)
    leftover: bytes = b""
    stats: ScanStats = field(default_factory=ScanStats)
    issues: list[str] = field(default_factory=list)
    tail_status: str = TAIL_CLEAN

    @property
    def is_half_batch(self) -> bool:
        """尾段为缺结束定界的半截帧：整批按甲路径连坐作废。"""
        return self.tail_status == TAIL_TRUNCATED


def scan_stream(blob: bytes, *, max_frames: int = 32) -> StreamScanResult:
    """扫描字节块，抽取尽可能多的完整帧。

    收尾分三类：``clean``（无尾缀）、``truncated``（尾段含 SB 但缺
    0x1C 0x0D 结束定界，即半截批流）、``noise``（不含 SB 的杂字节）。
    """
    result = StreamScanResult()
    cursor = 0
    buf = blob
    while cursor < len(buf) and len(result.frames) < max_frames:
        chunk = buf[cursor:]
        if SB not in chunk:
            result.leftover = chunk
            break
        lead = chunk.index(SB)
        if lead > 0:
            result.stats.skipped_leading += lead
            result.issues.append(f"skipped_{lead}_bytes_before_sb")
            cursor += lead
            chunk = buf[cursor:]
        try:
            frame, rest = unwrap_single(chunk)
        except MllpFrameError as err:
            result.issues.append(str(err))
            result.leftover = chunk
            break
        result.frames.append(frame)
        result.stats.frames += 1
        consumed = len(chunk) - len(rest)
        result.stats.bytes_consumed += consumed
        cursor += consumed
        if rest.startswith(bytes([EB])):
            result.stats.double_eb_hits += 1
            result.issues.append("double_eb_hint")
    if cursor < len(buf) and not result.leftover:
        result.leftover = buf[cursor:]
    result.tail_status = _classify_tail(result.leftover)
    # 末帧有 0x1C 却缺紧随的 0x0D：结束定界两字节不全，同样是半截批流
    if result.tail_status == TAIL_CLEAN and buf.endswith(bytes([EB])):
        result.tail_status = TAIL_TRUNCATED
        result.leftover = buf[-1:]
    if result.tail_status == TAIL_TRUNCATED and "half_batch_missing_eb_cr" not in result.issues:
        result.issues.append("half_batch_missing_eb_cr")
    return result


def _classify_tail(leftover: bytes) -> str:
    if not leftover:
        return TAIL_CLEAN
    if SB in leftover:
        return TAIL_TRUNCATED
    return TAIL_NOISE


def peek_frame_count(blob: bytes) -> int:
    return len(scan_stream(blob, max_frames=64).frames)