"""SQLite and Supabase repositories for Safai Agent complaints (M5, from the PDF hand-in).

The `data` column holds the full Complaint JSON; the other columns are copies used for
filtering and indexes. Objects are always rebuilt with Complaint.model_validate.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import datetime
from functools import lru_cache
from typing import Any, Callable, Protocol

from core.config import get_settings
from core.exceptions import StorageError
from core.schemas import OPEN_STATUSES, Complaint

log = logging.getLogger(__name__)


class ComplaintRepository(Protocol):
    def save(self, complaint: Complaint) -> None: ...
    def get(self, tracking_id: str) -> Complaint | None: ...
    def list(self, limit: int = 500, open_only: bool = False) -> list[Complaint]: ...
    def list_by_phone(self, phone: str) -> list[Complaint]: ...
    def list_in_box(self, min_lat: float, max_lat: float, min_lon: float,
                    max_lon: float, open_only: bool = True) -> list[Complaint]: ...
    def find_by_hash(self, image_sha256: str) -> Complaint | None: ...
    def count_by_phone_since(self, phone: str, since: datetime) -> int: ...
    def exists(self, tracking_id: str) -> bool: ...


def _status_values() -> tuple[str, ...]:
    return tuple(sorted(s.value for s in OPEN_STATUSES))


def _row(complaint: Complaint) -> dict[str, Any]:
    """Index columns shared by both backends."""
    loc = complaint.report.location
    return {
        "tracking_id": complaint.tracking_id,
        "created_at": complaint.created_at.isoformat(),
        "updated_at": complaint.updated_at.isoformat(),
        "status": complaint.status.value,
        "phone": complaint.citizen.phone,
        "district": loc.district if loc else None,
        "lat": loc.lat if loc else None,
        "lon": loc.lon if loc else None,
        "primary_type": complaint.report.primary_type.value,
        "image_sha256": complaint.report.image_sha256,
    }


class SQLiteRepository:
    """Thread-safe local repository.

    On Streamlit Community Cloud SQLite is wiped on every restart: use it for local
    development and tests only. Deploy with Supabase.
    """

    def __init__(self, path: str) -> None:
        self.path = path
        self._lock = threading.Lock()
        try:
            self._conn = sqlite3.connect(path, check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            with self._lock:
                self._conn.execute("PRAGMA journal_mode=WAL")
                self._conn.execute(
                    """CREATE TABLE IF NOT EXISTS complaints (
                        tracking_id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL, status TEXT NOT NULL,
                        phone TEXT NOT NULL, district TEXT, lat REAL, lon REAL,
                        primary_type TEXT, image_sha256 TEXT, data TEXT NOT NULL)"""
                )
                for col in ("status", "phone", "image_sha256", "lat", "lon", "created_at"):
                    self._conn.execute(
                        f"CREATE INDEX IF NOT EXISTS idx_complaints_{col} ON complaints({col})"
                    )
                self._conn.commit()
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def _query(self, sql: str, args: tuple | list = ()) -> list[sqlite3.Row]:
        try:
            with self._lock:
                return self._conn.execute(sql, args).fetchall()
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    @staticmethod
    def _decode(row: sqlite3.Row | None) -> Complaint | None:
        return Complaint.model_validate_json(row["data"]) if row else None

    def save(self, complaint: Complaint) -> None:
        """Insert or update a complaint by tracking ID."""
        r = _row(complaint)
        vals = (*r.values(), complaint.model_dump_json())
        try:
            with self._lock:
                self._conn.execute(
                    """INSERT INTO complaints VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(tracking_id) DO UPDATE SET
                    created_at=excluded.created_at, updated_at=excluded.updated_at,
                    status=excluded.status, phone=excluded.phone, district=excluded.district,
                    lat=excluded.lat, lon=excluded.lon, primary_type=excluded.primary_type,
                    image_sha256=excluded.image_sha256, data=excluded.data""",
                    vals,
                )
                self._conn.commit()
        except sqlite3.Error as exc:
            raise StorageError(str(exc)) from exc

    def get(self, tracking_id: str) -> Complaint | None:
        rows = self._query("SELECT data FROM complaints WHERE tracking_id=?", (tracking_id,))
        return self._decode(rows[0]) if rows else None

    def list(self, limit: int = 500, open_only: bool = False) -> list[Complaint]:
        sql, args = "SELECT data FROM complaints", []
        if open_only:
            sql += " WHERE status IN (?,?,?)"
            args.extend(_status_values())
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(max(0, limit))
        return [self._decode(r) for r in self._query(sql, args)]

    def list_by_phone(self, phone: str) -> list[Complaint]:
        rows = self._query("SELECT data FROM complaints WHERE phone=? ORDER BY created_at DESC", (phone,))
        return [self._decode(r) for r in rows]

    def list_in_box(self, min_lat: float, max_lat: float, min_lon: float,
                    max_lon: float, open_only: bool = True) -> list[Complaint]:
        sql = "SELECT data FROM complaints WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?"
        args: list[object] = [min_lat, max_lat, min_lon, max_lon]
        if open_only:
            sql += " AND status IN (?,?,?)"
            args.extend(_status_values())
        return [self._decode(r) for r in self._query(sql + " ORDER BY created_at DESC", args)]

    def find_by_hash(self, image_sha256: str) -> Complaint | None:
        rows = self._query("SELECT data FROM complaints WHERE image_sha256=? "
                           "ORDER BY created_at DESC LIMIT 1", (image_sha256,))
        return self._decode(rows[0]) if rows else None

    def count_by_phone_since(self, phone: str, since: datetime) -> int:
        rows = self._query("SELECT COUNT(*) AS n FROM complaints WHERE phone=? AND created_at>=?",
                           (phone, since.isoformat()))
        return int(rows[0]["n"])

    def exists(self, tracking_id: str) -> bool:
        return bool(self._query("SELECT 1 FROM complaints WHERE tracking_id=?", (tracking_id,)))


class SupabaseRepository:
    """Supabase implementation using the server-side secret (service role) key."""

    TABLE = "complaints"

    def __init__(self, url: str, key: str, client: Any = None) -> None:
        try:
            if client is None:
                from supabase import create_client

                client = create_client(url, key)
            self.client = client
        except Exception as exc:  # noqa: BLE001
            raise StorageError(str(exc)) from exc

    @property
    def table(self) -> Any:
        return self.client.table(self.TABLE)

    @staticmethod
    def _run(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - wrap every client error
            raise StorageError(str(exc)) from exc

    @staticmethod
    def _decode(row: dict | None) -> Complaint | None:
        return Complaint.model_validate(row["data"]) if row and row.get("data") else None

    def save(self, complaint: Complaint) -> None:
        row = {**_row(complaint), "data": complaint.model_dump(mode="json")}
        self._run(lambda: self.table.upsert(row).execute())

    def get(self, tracking_id: str) -> Complaint | None:
        res = self._run(lambda: self.table.select("data").eq("tracking_id", tracking_id).execute())
        return self._decode(res.data[0]) if res.data else None

    def list(self, limit: int = 500, open_only: bool = False) -> list[Complaint]:
        def query() -> Any:
            q = self.table.select("data")
            if open_only:
                q = q.in_("status", list(_status_values()))
            return q.order("created_at", desc=True).limit(limit).execute()

        return [self._decode(x) for x in self._run(query).data]

    def list_by_phone(self, phone: str) -> list[Complaint]:
        res = self._run(lambda: self.table.select("data").eq("phone", phone)
                        .order("created_at", desc=True).execute())
        return [self._decode(x) for x in res.data]

    def list_in_box(self, min_lat: float, max_lat: float, min_lon: float,
                    max_lon: float, open_only: bool = True) -> list[Complaint]:
        def query() -> Any:
            q = (self.table.select("data").gte("lat", min_lat).lte("lat", max_lat)
                 .gte("lon", min_lon).lte("lon", max_lon))
            if open_only:
                q = q.in_("status", list(_status_values()))
            return q.order("created_at", desc=True).execute()

        return [self._decode(x) for x in self._run(query).data]

    def find_by_hash(self, image_sha256: str) -> Complaint | None:
        res = self._run(lambda: self.table.select("data").eq("image_sha256", image_sha256)
                        .order("created_at", desc=True).limit(1).execute())
        return self._decode(res.data[0]) if res.data else None

    def count_by_phone_since(self, phone: str, since: datetime) -> int:
        res = self._run(lambda: self.table.select("tracking_id", count="exact")
                        .eq("phone", phone).gte("created_at", since.isoformat()).execute())
        return int(res.count or 0)

    def exists(self, tracking_id: str) -> bool:
        res = self._run(lambda: self.table.select("tracking_id").eq("tracking_id", tracking_id)
                        .limit(1).execute())
        return bool(res.data)


@lru_cache(maxsize=1)
def get_repository() -> ComplaintRepository:
    """Configured repository; falls back to SQLite if Supabase cannot start."""
    settings = get_settings()
    if settings.storage_backend == "supabase":
        try:
            return SupabaseRepository(settings.supabase_url or "", settings.supabase_key or "")
        except StorageError as exc:
            log.error("Supabase startup failed; FALLING BACK TO SQLITE (data will not persist "
                      "on Streamlit Cloud): %s", exc.detail)
    return SQLiteRepository(settings.sqlite_path)


def reset_repository_cache() -> None:
    """Clear the cached repository (tests)."""
    get_repository.cache_clear()
