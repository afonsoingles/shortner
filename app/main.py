from __future__ import annotations

import sqlite3
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Annotated
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, HttpUrl


load_dotenv()

API_BEARER_TOKEN = os.getenv("API_BEARER_TOKEN", "change-me")
SQLITE_DB_PATH = Path(os.getenv("SQLITE_DB_PATH", "./data/shortner.db"))


class LinkCreate(BaseModel):
    target_url: HttpUrl
    custom_code: str | None = Field(
        default=None,
        min_length=3,
        max_length=64,
        pattern=r"^[a-zA-Z0-9_-]+$",
    )


class LinkUpdate(BaseModel):
    target_url: HttpUrl | None = None


class LinkRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    short_code: str
    target_url: HttpUrl
    created_at: datetime
    updated_at: datetime
    clicks: int


class LinkRecord:
    def __init__(
        self,
        *,
        id: str,
        short_code: str,
        target_url: str,
        created_at: datetime,
        updated_at: datetime,
        clicks: int,
    ) -> None:
        self.id = id
        self.short_code = short_code
        self.target_url = target_url
        self.created_at = created_at
        self.updated_at = updated_at
        self.clicks = clicks

    def to_read_model(self) -> LinkRead:
        return LinkRead(
            id=self.id,
            short_code=self.short_code,
            target_url=self.target_url,
            created_at=self.created_at,
            updated_at=self.updated_at,
            clicks=self.clicks,
        )

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "LinkRecord":
        return cls(
            id=row["id"],
            short_code=row["short_code"],
            target_url=row["target_url"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            clicks=row["clicks"],
        )


class LinkStore:
    def __init__(self) -> None:
        self._lock = RLock()
        SQLITE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        self._db_path = SQLITE_DB_PATH
        self._initialize_schema()

    def create(self, payload: LinkCreate) -> LinkRecord:
        with self._lock:
            short_code = payload.custom_code or self._generate_code()
            now = datetime.now(timezone.utc)
            record = LinkRecord(
                id=str(uuid4()),
                short_code=short_code,
                target_url=str(payload.target_url),
                created_at=now,
                updated_at=now,
                clicks=0,
            )

            try:
                with self._connection() as connection:
                    connection.execute(
                        """
                        INSERT INTO links (id, short_code, target_url, created_at, updated_at, clicks)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            record.id,
                            record.short_code,
                            record.target_url,
                            record.created_at.isoformat(),
                            record.updated_at.isoformat(),
                            record.clicks,
                        ),
                    )
            except sqlite3.IntegrityError as exc:
                raise ValueError("short_code already exists") from exc

            return record

    def list(self) -> list[LinkRecord]:
        with self._lock:
            with self._connection() as connection:
                rows = connection.execute(
                    "SELECT id, short_code, target_url, created_at, updated_at, clicks FROM links ORDER BY created_at DESC"
                ).fetchall()

            return [LinkRecord.from_row(row) for row in rows]

    def get(self, short_code: str) -> LinkRecord | None:
        with self._lock:
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT id, short_code, target_url, created_at, updated_at, clicks FROM links WHERE short_code = ?",
                    (short_code,),
                ).fetchone()

            return None if row is None else LinkRecord.from_row(row)

    def update(self, short_code: str, payload: LinkUpdate) -> LinkRecord | None:
        with self._lock:
            record = self.get(short_code)
            if record is None:
                return None

            if payload.target_url is None:
                return record

            updated_at = datetime.now(timezone.utc)
            with self._connection() as connection:
                connection.execute(
                    "UPDATE links SET target_url = ?, updated_at = ? WHERE short_code = ?",
                    (str(payload.target_url), updated_at.isoformat(), short_code),
                )

            record.target_url = str(payload.target_url)
            record.updated_at = updated_at
            return record

    def delete(self, short_code: str) -> bool:
        with self._lock:
            with self._connection() as connection:
                cursor = connection.execute("DELETE FROM links WHERE short_code = ?", (short_code,))

            return cursor.rowcount > 0

    def increment_clicks(self, short_code: str) -> LinkRecord | None:
        with self._lock:
            record = self.get(short_code)
            if record is None:
                return None

            updated_at = datetime.now(timezone.utc)
            with self._connection() as connection:
                connection.execute(
                    "UPDATE links SET clicks = clicks + 1, updated_at = ? WHERE short_code = ?",
                    (updated_at.isoformat(), short_code),
                )

            record.clicks += 1
            record.updated_at = updated_at
            return record

    def _generate_code(self) -> str:
        alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        while True:
            candidate = "".join(secrets.choice(alphabet) for _ in range(7))
            if self.get(candidate) is None:
                return candidate

    def _connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize_schema(self) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS links (
                    id TEXT PRIMARY KEY,
                    short_code TEXT NOT NULL UNIQUE,
                    target_url TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    clicks INTEGER NOT NULL DEFAULT 0
                )
                """
            )


store = LinkStore()


def require_token(authorization: Annotated[str | None, Header()] = None) -> None:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")

    provided_token = authorization.removeprefix("Bearer ").strip()
    if not secrets.compare_digest(provided_token, API_BEARER_TOKEN):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid bearer token")


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield


app = FastAPI(title="URL Shortener", version="1.0.0", lifespan=lifespan)


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "URL shortener is running"}


@app.post("/api/links", response_model=LinkRead, dependencies=[Depends(require_token)], status_code=status.HTTP_201_CREATED)
def create_link(payload: LinkCreate) -> LinkRead:
    try:
        record = store.create(payload)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return record.to_read_model()


@app.get("/api/links", response_model=list[LinkRead], dependencies=[Depends(require_token)])
def list_links() -> list[LinkRead]:
    return [record.to_read_model() for record in store.list()]


@app.get("/api/links/{short_code}", response_model=LinkRead, dependencies=[Depends(require_token)])
def get_link(short_code: str) -> LinkRead:
    record = store.get(short_code)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found")

    return record.to_read_model()


@app.put("/api/links/{short_code}", response_model=LinkRead, dependencies=[Depends(require_token)])
def update_link(short_code: str, payload: LinkUpdate) -> LinkRead:
    record = store.update(short_code, payload)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found")

    return record.to_read_model()


@app.delete("/api/links/{short_code}", dependencies=[Depends(require_token)], status_code=status.HTTP_204_NO_CONTENT)
def delete_link(short_code: str) -> Response:
    deleted = store.delete(short_code)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found")

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/{short_code}")
def redirect_short_link(short_code: str) -> RedirectResponse:
    record = store.increment_clicks(short_code)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Link not found")

    return RedirectResponse(url=record.target_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
