import argparse
import sqlite3
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Any
from urllib.parse import quote

import uvicorn
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse

from main import configure_storage


PROJECT_ROOT = Path(__file__).resolve().parent
DATABASES = {
    "metadata": PROJECT_ROOT / ".data" / "system" / "databases" / "cognee_db",
    "cache": PROJECT_ROOT / ".data" / "system" / "databases" / "cache.db",
}


def open_readonly_database(database: str) -> sqlite3.Connection:
    path = DATABASES.get(database)
    if path is None:
        raise HTTPException(status_code=404, detail=f"Unknown database: {database}")
    if not path.is_file() or path.stat().st_size == 0:
        raise HTTPException(status_code=404, detail=f"Database is not available yet: {database}")

    connection = sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    return connection


def json_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return f"<binary: {len(value)} bytes>"
    return value


def require_table(connection: sqlite3.Connection, table: str) -> None:
    exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (table,),
    ).fetchone()
    if not exists:
        raise HTTPException(status_code=404, detail=f"Unknown table: {table}")


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_storage()
    import cognee
    from cognee.low_level import setup

    await setup()
    yield


app = FastAPI(title="Cognee local data viewer", lifespan=lifespan)


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "viewer.html")


@app.get("/api/datasets")
async def datasets() -> list[dict[str, Any]]:
    import cognee

    result = await cognee.datasets.list_datasets()
    return [
        {
            "id": str(dataset.id),
            "name": dataset.name,
            "created_at": dataset.created_at.isoformat() if dataset.created_at else None,
            "updated_at": dataset.updated_at.isoformat() if dataset.updated_at else None,
        }
        for dataset in result
    ]


@app.get("/graph", response_class=HTMLResponse)
async def graph(dataset: str, full: bool = False, max_nodes: int = Query(500, ge=1, le=5000)):
    import cognee

    try:
        return await cognee.visualize_graph(
            dataset=dataset,
            full=full,
            max_nodes=max_nodes,
            include_session_events=False,
        )
    except (IndexError, LookupError) as error:
        raise HTTPException(status_code=404, detail=f"Dataset not found: {dataset}") from error
    except RuntimeError as error:
        if "Could not set lock" not in str(error):
            raise
        return HTMLResponse(
            """
            <style>
              body { background:#0b0e14; color:#e7ebf3; font:16px system-ui; padding:40px }
              code { color:#84a7ff }
            </style>
            <h2>The graph database is currently in use</h2>
            <p>Exit the Cognee CLI or other viewer process, then press
            <code>Refresh</code> in the dashboard.</p>
            <p>The SQLite database tab remains available while the graph is locked.</p>
            """,
            status_code=503,
        )


@app.get("/api/databases")
async def databases() -> list[dict[str, Any]]:
    return [
        {
            "name": name,
            "path": str(path.relative_to(PROJECT_ROOT)),
            "available": path.is_file() and path.stat().st_size > 0,
            "size": path.stat().st_size if path.is_file() else 0,
        }
        for name, path in DATABASES.items()
    ]


@app.get("/api/db/{database}/tables")
async def tables(database: str) -> list[dict[str, Any]]:
    with closing(open_readonly_database(database)) as connection:
        rows = connection.execute(
            "SELECT name, type FROM sqlite_master "
            "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        result = []
        for row in rows:
            quoted_name = row["name"].replace('"', '""')
            count = connection.execute(f'SELECT COUNT(*) FROM "{quoted_name}"').fetchone()[0]
            result.append({"name": row["name"], "type": row["type"], "rows": count})
        return result


@app.get("/api/db/{database}/tables/{table}")
async def table_rows(
    database: str,
    table: str,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    with closing(open_readonly_database(database)) as connection:
        require_table(connection, table)
        quoted_name = table.replace('"', '""')
        columns = [dict(row) for row in connection.execute(f'PRAGMA table_info("{quoted_name}")')]
        count = connection.execute(f'SELECT COUNT(*) FROM "{quoted_name}"').fetchone()[0]
        rows = connection.execute(
            f'SELECT * FROM "{quoted_name}" LIMIT ? OFFSET ?', (limit, offset)
        ).fetchall()
        return {
            "table": table,
            "columns": columns,
            "rows": [{key: json_value(value) for key, value in dict(row).items()} for row in rows],
            "total": count,
            "limit": limit,
            "offset": offset,
        }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Read-only Cognee database and graph viewer")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    uvicorn.run(app, host=args.host, port=args.port)
