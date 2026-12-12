"""仓储层。"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from mllpbench.store.sqlite_store import SqliteStore


class OperatorRepo:
    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    def by_login(self, login: str) -> dict | None:
        return self.store.fetchone("SELECT * FROM operators WHERE login = ?", (login,))


class SessionRepo:
    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    def save(self, token: str, operator_id: int, expires_at: str) -> None:
        self.store.execute(
            "INSERT INTO sessions(token, operator_id, expires_at) VALUES (?,?,?)",
            (token, operator_id, expires_at),
        )

    def get(self, token: str) -> dict | None:
        return self.store.fetchone("SELECT * FROM sessions WHERE token = ?", (token,))

    def delete(self, token: str) -> None:
        self.store.execute("DELETE FROM sessions WHERE token = ?", (token,))


class PatientRepo:
    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    def all_ids(self) -> set[str]:
        rows = self.store.fetchall("SELECT patient_id FROM patients")
        return {str(r["patient_id"]) for r in rows}

    def list(self, limit: int = 100) -> list[dict]:
        return self.store.fetchall("SELECT * FROM patients ORDER BY id LIMIT ?", (limit,))


class MessageRepo:
    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    def insert(self, row: dict) -> int:
        cur = self.store.execute(
            """
            INSERT INTO messages (
                control_id, message_type, payload_text, route_profile,
                status, issues_json, byte_size, created_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                row["control_id"],
                row["message_type"],
                row["payload_text"],
                row["route_profile"],
                row["status"],
                row.get("issues_json", "[]"),
                row.get("byte_size", 0),
                row["created_at"],
                row["updated_at"],
            ),
        )
        return int(cur.lastrowid)

    def update_status(self, message_id: int, status: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        self.store.execute(
            "UPDATE messages SET status = ?, updated_at = ? WHERE id = ?",
            (status, now, message_id),
        )

    def list_by_status(self, status: str, limit: int = 50) -> list[dict]:
        return self.store.fetchall(
            "SELECT * FROM messages WHERE status = ? ORDER BY id DESC LIMIT ?",
            (status, limit),
        )

    def by_control_id(self, control_id: str) -> dict | None:
        return self.store.fetchone(
            "SELECT * FROM messages WHERE control_id = ? ORDER BY id DESC LIMIT 1",
            (control_id,),
        )

    def count_in_transit(self) -> int:
        row = self.store.fetchone(
            "SELECT COUNT(*) AS c FROM messages WHERE status = 'in_transit'"
        )
        return int(row["c"]) if row else 0


class QueueStatsRepo:
    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    def snapshot(self) -> dict:
        row = self.store.fetchone("SELECT * FROM queue_stats WHERE id = 1")
        if row is None:
            return {"depth": 0, "soft_limit": 500, "hard_limit": 800}
        return dict(row)

    def bump_depth(self, depth: int) -> None:
        self.store.execute(
            "INSERT INTO queue_stats(id, depth, soft_limit, hard_limit) VALUES (1,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET depth = excluded.depth",
            (depth, 500, 800),
        )


class RejectRepo:
    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    def add(self, control_id: str, reason: str, detail: str = "") -> int:
        now = datetime.now(timezone.utc).isoformat()
        cur = self.store.execute(
            "INSERT INTO reject_corridor(control_id, reason, detail, created_at) VALUES (?,?,?,?)",
            (control_id, reason, detail, now),
        )
        return int(cur.lastrowid)

    def recent(self, limit: int = 40) -> list[dict]:
        return self.store.fetchall(
            "SELECT * FROM reject_corridor ORDER BY id DESC LIMIT ?",
            (limit,),
        )


class BatchRepo:
    """批控账本：每批 MLLP 多帧封包一行，齐套/连坐同源记账。"""

    def __init__(self, store: SqliteStore) -> None:
        self.store = store

    def upsert(self, row: dict) -> int:
        now = datetime.now(timezone.utc).isoformat()
        existing = self.by_key(row["batch_key"])
        if existing is None:
            cur = self.store.execute(
                """
                INSERT INTO batch_ledger (
                    batch_key, status, light, reason, expected_frames,
                    frame_count, byte_size, leftover_bytes, landed_message_ids,
                    half_frame_hex, issues_json, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    row["batch_key"],
                    row["status"],
                    row["light"],
                    row["reason"],
                    row.get("expected_frames", 0),
                    row.get("frame_count", 0),
                    row.get("byte_size", 0),
                    row.get("leftover_bytes", 0),
                    row.get("landed_message_ids", "[]"),
                    row.get("half_frame_hex", ""),
                    row.get("issues_json", "[]"),
                    now,
                    now,
                ),
            )
            return int(cur.lastrowid)
        self.store.execute(
            """
            UPDATE batch_ledger SET
                status = ?, light = ?, reason = ?, expected_frames = ?,
                frame_count = ?, byte_size = ?, leftover_bytes = ?,
                landed_message_ids = ?, half_frame_hex = ?, issues_json = ?,
                updated_at = ?
            WHERE batch_key = ?
            """,
            (
                row["status"],
                row["light"],
                row["reason"],
                row.get("expected_frames", 0),
                row.get("frame_count", 0),
                row.get("byte_size", 0),
                row.get("leftover_bytes", 0),
                row.get("landed_message_ids", "[]"),
                row.get("half_frame_hex", ""),
                row.get("issues_json", "[]"),
                now,
                row["batch_key"],
            ),
        )
        return int(existing["id"])

    def by_key(self, batch_key: str) -> dict | None:
        return self.store.fetchone(
            "SELECT * FROM batch_ledger WHERE batch_key = ? ORDER BY id DESC LIMIT 1",
            (batch_key,),
        )

    def recent(self, limit: int = 40) -> list[dict]:
        return self.store.fetchall(
            "SELECT * FROM batch_ledger ORDER BY id DESC LIMIT ?",
            (limit,),
        )

    def counts(self) -> dict:
        rows = self.store.fetchall(
            "SELECT status, COUNT(*) AS c FROM batch_ledger GROUP BY status"
        )
        out: dict[str, int] = {}
        for row in rows:
            out[str(row["status"])] = int(row["c"])
        return out

    def any_false_green(self) -> bool:
        """核验假绿：状态非齐套却挂绿灯，即三处不同源。"""
        row = self.store.fetchone(
            """
            SELECT COUNT(*) AS c FROM batch_ledger
            WHERE light = 'green' AND status != 'batch_complete'
            """
        )
        return bool(row and int(row["c"]) > 0)


def dumps_issues(issues: list[str]) -> str:
    return json.dumps(issues, ensure_ascii=False)