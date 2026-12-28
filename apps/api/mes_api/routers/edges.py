"""Edge cihazları: PLC'leri okuyan Node-RED örnekleri (ARCHITECTURE §7, §14.1).

- hubbox: makinenin yanındaki HUBBOX içindeki Node-RED (eski makineler, izole makine ağı)
- local : sunucudaki Node-RED; PLC'leri fabrika ağından doğrudan okur. Kurulumda en fazla bir tane; adresi sabittir.
"""

from __future__ import annotations

from typing import Annotated, Literal

import pymssql
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field, model_validator
from starlette.concurrency import run_in_threadpool

from mes_api import crud
from mes_api.db import fetch_all
from mes_api.deps import any_user, can_configure, get_db
from mes_api.flows import service
from mes_api.flows.repository import EdgeRow
from mes_api.settings import local_nodered_url
from mes_api.types import UtcDatetime

router = APIRouter(prefix="/api/edges", tags=["edges"])

Code = Annotated[str, Field(pattern=r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")]
Url = Annotated[str, Field(pattern=r"^https?://[A-Za-z0-9.\-]+(:\d{1,5})?(/.*)?$", max_length=300)]


Kind = Literal["hubbox", "local"]


class EdgeIn(BaseModel):
    code: Code
    name: Annotated[str, Field(min_length=1, max_length=100)]
    kind: Kind = "hubbox"
    # local'de verilmez: sunucudaki Node-RED'in adresi (LOCAL_NODERED_URL) kullanılır
    nodered_url: Url | None = None
    is_active: bool = True
    notes: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _url_by_kind(self) -> EdgeIn:
        if self.kind == "local":
            self.nodered_url = local_nodered_url()
        elif not self.nodered_url:
            raise ValueError("HUBBOX edge'i için Node-RED adresi gerekli")
        return self


class EdgePatch(BaseModel):
    """Kod ve tür değiştirilemez: kod heartbeat topic'inde ve sekme kimliklerinde, tür MQTT bağlantısında kullanılır."""

    name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    nodered_url: Url | None = None
    is_active: bool | None = None
    notes: str | None = Field(default=None, max_length=500)


class EdgeOut(BaseModel):
    id: int
    code: str
    name: str
    kind: Kind
    nodered_url: str
    is_active: bool
    notes: str | None
    created_at: UtcDatetime
    machine_count: int
    meter_count: int
    machines: list[str]


_SELECT = """
SELECT e.id, e.code, e.name, e.kind, e.nodered_url, e.is_active, e.notes, e.created_at,
       (SELECT COUNT(*) FROM dbo.machine_plc_configs c WHERE c.edge_id = e.id) AS machine_count,
       (SELECT COUNT(*) FROM dbo.energy_meters em WHERE em.edge_id = e.id) AS meter_count,
       ISNULL((SELECT STRING_AGG(m.code, ',') WITHIN GROUP (ORDER BY m.code)
               FROM dbo.machine_plc_configs c JOIN dbo.machines m ON m.id = c.machine_id WHERE c.edge_id = e.id), '') AS machines
FROM dbo.edges e
"""


def _out(row: dict) -> dict:
    return {**row, "machines": [m for m in row["machines"].split(",") if m]}


def _get(conn: pymssql.Connection, edge_id: int) -> dict:
    rows = fetch_all(conn, _SELECT + " WHERE e.id = %s", (edge_id,))
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Edge bulunamadı")
    return _out(rows[0])


@router.get("", response_model=list[EdgeOut], dependencies=[Depends(any_user)])
def list_edges(conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    return [_out(r) for r in fetch_all(conn, _SELECT + " ORDER BY e.code")]


@router.post("", response_model=EdgeOut, status_code=201, dependencies=[Depends(can_configure)])
def create_edge(body: EdgeIn, conn: pymssql.Connection = Depends(get_db)) -> dict:
    if body.kind == "local" and fetch_all(conn, "SELECT id FROM dbo.edges WHERE kind = 'local'"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Sunucudaki Node-RED için zaten bir yerel edge tanımlı; makineleri ona atayın")
    new_id = crud.insert(conn, "edges", body.model_dump())
    conn.commit()
    return _get(conn, new_id)


@router.patch("/{edge_id}", response_model=EdgeOut, dependencies=[Depends(can_configure)])
def update_edge(edge_id: int, body: EdgePatch, conn: pymssql.Connection = Depends(get_db)) -> dict:
    current = _get(conn, edge_id)
    if current["kind"] == "local" and body.nodered_url is not None and body.nodered_url.rstrip("/") != current["nodered_url"].rstrip("/"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Yerel edge'in adresi sabittir (sunucudaki Node-RED)")
    crud.update(conn, "edges", edge_id, body.model_dump(exclude_unset=True, exclude_none=True))
    conn.commit()
    return _get(conn, edge_id)


@router.delete("/{edge_id}", status_code=204, dependencies=[Depends(can_configure)])
def delete_edge(edge_id: int, conn: pymssql.Connection = Depends(get_db)) -> Response:
    """Makine atanmış edge silinemez (409); önce makineleri başka edge'e taşıyın veya edge'i pasifleştirin."""
    crud.delete(conn, "edges", edge_id, "Edge")
    conn.commit()
    return Response(status_code=204)


@router.post("/{edge_id}/check", dependencies=[Depends(can_configure)])
async def check(edge_id: int, conn: pymssql.Connection = Depends(get_db)) -> dict:
    """Edge'deki Node-RED'i inceler (salt okunur): erişim, sürümler, S7 paketi, mevcut sekmeler."""
    row = await run_in_threadpool(_get, conn, edge_id)
    edge = EdgeRow(id=row["id"], code=row["code"], name=row["name"], nodered_url=row["nodered_url"], is_active=row["is_active"], kind=row["kind"])
    return await run_in_threadpool(service.check_edge, edge)
