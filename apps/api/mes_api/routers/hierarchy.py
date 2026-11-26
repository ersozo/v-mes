"""ISA-95 hiyerarşisi (fabrika → alan → hat → makine) ve makine PLC konfigürasyonu.

Tekil makine, is_standalone işaretli tek makineli hattır (ekranda hat seviyesi gizlenir)."""

from __future__ import annotations

import json
import logging
import re
from typing import Annotated, Literal

import pymssql
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from mes_api import crud
from mes_api.db import execute, fetch_all, fetch_one
from mes_api.deps import any_user, can_configure, get_db
from mes_api.plc import TagDefinition, check_required_roles, find_overlapping_tags, validate_tag_list
from mes_api.security import TokenUser
from mes_api.types import UtcDatetime

router = APIRouter(prefix="/api", tags=["hierarchy"])
log = logging.getLogger("mes_api.hierarchy")

SLUG = r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$"
Slug = Annotated[str, Field(pattern=SLUG)]
Name = Annotated[str, Field(min_length=1, max_length=100)]
HOST = r"^[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$"


# --- Fabrikalar ------------------------------------------------------------------

class SiteIn(BaseModel):
    slug: Slug
    name: Name
    sort_order: int = 0


class SitePatch(BaseModel):
    slug: Slug | None = None
    name: Name | None = None
    sort_order: int | None = None


class SiteOut(SiteIn):
    id: int


_SITE_COLS = "id, slug, name, sort_order"


def resolve_site(conn: pymssql.Connection, site_id: int | None) -> int:
    """Verilen fabrika (yoksa 404); verilmemişse kurulumdaki tek fabrika (birden çoksa 422)."""
    if site_id is not None:
        crud.get_or_404(conn, "sites", site_id, "id", "Fabrika")
        return site_id
    rows = fetch_all(conn, "SELECT id FROM dbo.sites")
    if len(rows) != 1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Fabrika seçin (site_id)")
    return int(rows[0]["id"])


@router.get("/sites", response_model=list[SiteOut], dependencies=[Depends(any_user)])
def list_sites(conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    return fetch_all(conn, f"SELECT {_SITE_COLS} FROM dbo.sites ORDER BY sort_order, id")


@router.post("/sites", response_model=SiteOut, status_code=201, dependencies=[Depends(can_configure)])
def create_site(body: SiteIn, conn: pymssql.Connection = Depends(get_db)) -> dict:
    new_id = crud.insert(conn, "sites", body.model_dump())
    conn.commit()
    return crud.get_or_404(conn, "sites", new_id, _SITE_COLS, "Fabrika")


@router.patch("/sites/{site_id}", response_model=SiteOut, dependencies=[Depends(can_configure)])
def update_site(site_id: int, body: SitePatch, conn: pymssql.Connection = Depends(get_db)) -> dict:
    crud.get_or_404(conn, "sites", site_id, "id", "Fabrika")
    crud.update(conn, "sites", site_id, body.model_dump(exclude_unset=True, exclude_none=True))
    conn.commit()
    return crud.get_or_404(conn, "sites", site_id, _SITE_COLS, "Fabrika")


@router.delete("/sites/{site_id}", status_code=204, dependencies=[Depends(can_configure)])
def delete_site(site_id: int, conn: pymssql.Connection = Depends(get_db)) -> Response:
    """Alanı, vardiyası veya çalışma düzeni olan fabrika silinemez (409); son fabrika silinemez."""
    crud.get_or_404(conn, "sites", site_id, "id", "Fabrika")
    if fetch_one(conn, "SELECT COUNT(*) AS n FROM dbo.sites")["n"] == 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "Kurulumdaki son fabrika silinemez")
    crud.delete(conn, "sites", site_id, "Fabrika")
    conn.commit()
    return Response(status_code=204)


# --- Alanlar ------------------------------------------------------------------

class AreaIn(BaseModel):
    """Alanın fabrikası sonradan değiştirilemez (vardiyalar ve planlar fabrikaya bağlıdır).
    slug kurulum içinde benzersizdir (UNS topic'inde fabrika yoktur; ör. b1-montaj, b2-montaj)."""

    site_id: int | None = Field(default=None, description="tek fabrikalı kurulumda boş bırakılabilir")
    slug: Slug
    name: Name
    sort_order: int = 0


class AreaPatch(BaseModel):
    slug: Slug | None = None
    name: Name | None = None
    sort_order: int | None = None


class AreaOut(AreaIn):
    id: int
    site_id: int


_AREA_COLS = "id, site_id, slug, name, sort_order"


@router.get("/areas", response_model=list[AreaOut], dependencies=[Depends(any_user)])
def list_areas(conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    return fetch_all(conn, f"SELECT {_AREA_COLS} FROM dbo.areas ORDER BY sort_order, name")


@router.post("/areas", response_model=AreaOut, status_code=201, dependencies=[Depends(can_configure)])
def create_area(body: AreaIn, conn: pymssql.Connection = Depends(get_db)) -> dict:
    new_id = crud.insert(conn, "areas", {**body.model_dump(), "site_id": resolve_site(conn, body.site_id)})
    conn.commit()
    return crud.get_or_404(conn, "areas", new_id, _AREA_COLS, "Alan")


@router.patch("/areas/{area_id}", response_model=AreaOut, dependencies=[Depends(can_configure)])
def update_area(area_id: int, body: AreaPatch, conn: pymssql.Connection = Depends(get_db)) -> dict:
    crud.get_or_404(conn, "areas", area_id, "id", "Alan")
    crud.update(conn, "areas", area_id, body.model_dump(exclude_unset=True, exclude_none=True))
    conn.commit()
    return crud.get_or_404(conn, "areas", area_id, _AREA_COLS, "Alan")


@router.delete("/areas/{area_id}", status_code=204, dependencies=[Depends(can_configure)])
def delete_area(area_id: int, conn: pymssql.Connection = Depends(get_db)) -> Response:
    crud.delete(conn, "areas", area_id, "Alan")
    conn.commit()
    return Response(status_code=204)


# --- Hatlar -------------------------------------------------------------------

class LineIn(BaseModel):
    """is_standalone: tekil makine (en fazla bir makine; ekranda hat seviyesi gizlenir)."""

    area_id: int
    slug: Slug
    name: Name
    sort_order: int = 0
    is_standalone: bool = False


class LinePatch(BaseModel):
    """Hat yalnızca aynı fabrikanın alanlarına taşınabilir (planı fabrikanın çalışma düzenlerine bağlıdır)."""

    area_id: int | None = None
    slug: Slug | None = None
    name: Name | None = None
    sort_order: int | None = None
    is_standalone: bool | None = None


class LineOut(LineIn):
    id: int


_LINE_COLS = "id, area_id, slug, name, sort_order, is_standalone"


def _area_site(conn: pymssql.Connection, area_id: int) -> int:
    row = fetch_one(conn, "SELECT site_id FROM dbo.areas WHERE id = %s", (area_id,))
    if row is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Alan bulunamadı")
    return int(row["site_id"])


def _check_standalone_capacity(conn: pymssql.Connection, line_id: int, machine_id: int | None = None) -> None:
    """Tekil makine hattında makinenin kendisinden başka makine olamaz."""
    row = fetch_one(conn, """SELECT l.is_standalone, (SELECT COUNT(*) FROM dbo.machines m WHERE m.line_id = l.id AND m.id <> ISNULL(%s, 0)) AS others
                             FROM dbo.lines l WHERE l.id = %s""", (machine_id, line_id))
    if row and row["is_standalone"] and row["others"] > 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Tekil makine hattına ikinci bir makine eklenemez")


@router.get("/lines", response_model=list[LineOut], dependencies=[Depends(any_user)])
def list_lines(area_id: int | None = None, conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    if area_id is None:
        return fetch_all(conn, f"SELECT {_LINE_COLS} FROM dbo.lines ORDER BY sort_order, name")
    return fetch_all(conn, f"SELECT {_LINE_COLS} FROM dbo.lines WHERE area_id = %s ORDER BY sort_order, name", (area_id,))


@router.post("/lines", response_model=LineOut, status_code=201, dependencies=[Depends(can_configure)])
def create_line(body: LineIn, conn: pymssql.Connection = Depends(get_db)) -> dict:
    new_id = crud.insert(conn, "lines", body.model_dump())
    conn.commit()
    return crud.get_or_404(conn, "lines", new_id, _LINE_COLS, "Hat")


@router.patch("/lines/{line_id}", response_model=LineOut, dependencies=[Depends(can_configure)])
def update_line(line_id: int, body: LinePatch, conn: pymssql.Connection = Depends(get_db)) -> dict:
    current = crud.get_or_404(conn, "lines", line_id, "id, area_id", "Hat")
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if "area_id" in changes and _area_site(conn, changes["area_id"]) != _area_site(conn, current["area_id"]):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Hat başka bir fabrikanın alanına taşınamaz")
    if changes.get("is_standalone"):
        count = fetch_one(conn, "SELECT COUNT(*) AS n FROM dbo.machines WHERE line_id = %s", (line_id,))["n"]
        if count > 1:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Hatta {count} makine var; tekil makine hattında en fazla bir makine olabilir")
    crud.update(conn, "lines", line_id, changes)
    conn.commit()
    return crud.get_or_404(conn, "lines", line_id, _LINE_COLS, "Hat")


@router.delete("/lines/{line_id}", status_code=204, dependencies=[Depends(can_configure)])
def delete_line(line_id: int, conn: pymssql.Connection = Depends(get_db)) -> Response:
    crud.delete(conn, "lines", line_id, "Hat")
    conn.commit()
    return Response(status_code=204)


# --- Makineler ------------------------------------------------------------------

StateSource = Literal["tag", "counter"]
ScrapSource = Literal["plc", "manual"]


class PlcConfigIn(BaseModel):
    protocol: Literal["s7"] = "s7"
    # PLC'yi okuyan edge (makinenin HUBBOX'ı veya sunucudaki yerel edge). Boşsa ve tek aktif edge varsa o atanır.
    edge_id: int | None = None
    host: str = Field(max_length=253, description="IP adresi veya ana bilgisayar adı; port ve şema (http://) yazılmaz")
    port: int = Field(default=102, ge=1, le=65535)
    rack: int = Field(default=0, ge=0, le=7)
    slot: int = Field(default=1, ge=0, le=31)
    poll_ms: int = Field(default=1000, ge=100, le=60000)
    tags: list[TagDefinition]

    @field_validator("host")
    @classmethod
    def _host(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("PLC adresini girin (ör. 192.168.10.1)")
        if not re.fullmatch(HOST, v):
            hint = " Port ayrı alana yazılır." if ":" in v else ""
            raise ValueError(f'PLC adresi "{v}" geçerli değil: yalnızca IP adresi veya ana bilgisayar adı yazın (ör. 192.168.10.1).{hint}')
        return v

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[TagDefinition]) -> list[TagDefinition]:
        return validate_tag_list(v)


class PlcConfigOut(PlcConfigIn):
    edge_code: str
    updated_at: UtcDatetime
    updated_by: int | None
    warnings: list[str] = []


class MachineIn(BaseModel):
    line_id: int
    code: Slug
    name: Name
    is_active: bool = True
    state_source: StateSource = "tag"
    counter_idle_seconds: int = Field(default=120, ge=5, le=3600)
    scrap_source: ScrapSource = "manual"
    sort_order: int = 0
    plc: PlcConfigIn | None = None


class MachinePatch(BaseModel):
    """Makine kodu (UNS kimliği) sonradan değiştirilemez.

    plc verilirse makine ayarlarıyla birlikte, tek işlemde kaydedilir ve zorunlu roller yeni tag listesine göre
    doğrulanır (ör. durum kaynağı "tag"e çevrilirken "running" tag'i aynı kayıtta ekleniyorsa).
    """

    model_config = ConfigDict(extra="forbid")

    line_id: int | None = None
    name: Name | None = None
    is_active: bool | None = None
    state_source: StateSource | None = None
    counter_idle_seconds: int | None = Field(default=None, ge=5, le=3600)
    scrap_source: ScrapSource | None = None
    sort_order: int | None = None
    plc: PlcConfigIn | None = None


class MachineOut(BaseModel):
    id: int
    line_id: int
    code: str
    name: str
    is_active: bool
    state_source: StateSource
    counter_idle_seconds: int
    scrap_source: ScrapSource
    sort_order: int
    has_plc_config: bool
    edge_id: int | None = None
    tag_count: int


class MachineDetail(MachineOut):
    plc: PlcConfigOut | None


_MACHINE_SELECT = """
SELECT m.id, m.line_id, m.code, m.name, m.is_active, m.state_source, m.counter_idle_seconds, m.scrap_source, m.sort_order,
       CAST(CASE WHEN c.machine_id IS NULL THEN 0 ELSE 1 END AS bit) AS has_plc_config, c.edge_id,
       ISNULL((SELECT COUNT(*) FROM OPENJSON(c.tags_json)), 0) AS tag_count
FROM dbo.machines m LEFT JOIN dbo.machine_plc_configs c ON c.machine_id = m.id
"""


def _machine(conn: pymssql.Connection, machine_id: int) -> dict:
    row = fetch_one(conn, _MACHINE_SELECT + " WHERE m.id = %s", (machine_id,))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Makine bulunamadı")
    return row


def _plc(conn: pymssql.Connection, machine_id: int) -> dict | None:
    row = fetch_one(
        conn,
        """SELECT c.protocol, c.edge_id, e.code AS edge_code, c.host, c.port, c.rack, c.slot, c.poll_ms, c.tags_json, c.updated_at, c.updated_by
           FROM dbo.machine_plc_configs c JOIN dbo.edges e ON e.id = c.edge_id WHERE c.machine_id = %s""",
        (machine_id,),
    )
    if row is None:
        return None
    tags = [TagDefinition(**t) for t in json.loads(row.pop("tags_json"))]
    overlaps = find_overlapping_tags(tags)
    return {**row, "tags": tags, "warnings": [f'"{a}" ve "{b}" aynı PLC belleğini okuyor' for a, b in overlaps]}


def _require_roles(tags: list[TagDefinition], state_source: str, scrap_source: str) -> None:
    errors = check_required_roles(tags, state_source, scrap_source)
    if errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, " ".join(errors))


def _resolve_edge(conn: pymssql.Connection, edge_id: int | None) -> int:
    if edge_id is not None:
        row = fetch_one(conn, "SELECT id FROM dbo.edges WHERE id = %s", (edge_id,))
        if row is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Seçilen edge bulunamadı")
        return edge_id
    active = fetch_all(conn, "SELECT id FROM dbo.edges WHERE is_active = 1")
    if len(active) == 1:
        return int(active[0]["id"])
    raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                        "PLC'yi okuyacak edge'i (HUBBOX veya sunucu) seçin" if active else "Önce bir edge (HUBBOX veya sunucu) tanımlayın")


def _save_plc(conn: pymssql.Connection, machine_id: int, cfg: PlcConfigIn, user_id: int) -> None:
    params = {
        "m": machine_id, "edge": _resolve_edge(conn, cfg.edge_id), "protocol": cfg.protocol, "host": cfg.host, "port": cfg.port, "rack": cfg.rack,
        "slot": cfg.slot, "poll_ms": cfg.poll_ms, "user": user_id,
        "tags": json.dumps([t.model_dump(exclude_none=True) for t in cfg.tags], ensure_ascii=False),
    }
    execute(conn, """
        MERGE dbo.machine_plc_configs AS tgt
        USING (SELECT %(m)s AS machine_id) AS src ON tgt.machine_id = src.machine_id
        WHEN MATCHED THEN UPDATE SET edge_id = %(edge)s, protocol = %(protocol)s, host = %(host)s, port = %(port)s, rack = %(rack)s, slot = %(slot)s,
             poll_ms = %(poll_ms)s, tags_json = %(tags)s, updated_at = SYSUTCDATETIME(), updated_by = %(user)s
        WHEN NOT MATCHED THEN INSERT (machine_id, edge_id, protocol, host, port, rack, slot, poll_ms, tags_json, updated_by)
             VALUES (%(m)s, %(edge)s, %(protocol)s, %(host)s, %(port)s, %(rack)s, %(slot)s, %(poll_ms)s, %(tags)s, %(user)s);""", params)


@router.get("/machines", response_model=list[MachineOut], dependencies=[Depends(any_user)])
def list_machines(line_id: int | None = None, active: bool | None = Query(default=None),
                  conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    where, params = [], []
    if line_id is not None:
        where.append("m.line_id = %s")
        params.append(line_id)
    if active is not None:
        where.append("m.is_active = %s")
        params.append(active)
    sql = _MACHINE_SELECT + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY m.sort_order, m.code"
    return fetch_all(conn, sql, tuple(params))


@router.get("/machines/{machine_id}", response_model=MachineDetail, dependencies=[Depends(any_user)])
def get_machine(machine_id: int, conn: pymssql.Connection = Depends(get_db)) -> dict:
    return {**_machine(conn, machine_id), "plc": _plc(conn, machine_id)}


@router.post("/machines", response_model=MachineDetail, status_code=201)
def create_machine(body: MachineIn, user: TokenUser = Depends(can_configure), conn: pymssql.Connection = Depends(get_db)) -> dict:
    if body.plc:
        _require_roles(body.plc.tags, body.state_source, body.scrap_source)
    _check_standalone_capacity(conn, body.line_id)
    machine_id = crud.insert(conn, "machines", body.model_dump(exclude={"plc"}))
    if body.plc:
        _save_plc(conn, machine_id, body.plc, user.id)
    conn.commit()
    return get_machine(machine_id, conn)


@router.patch("/machines/{machine_id}", response_model=MachineDetail)
def update_machine(machine_id: int, body: MachinePatch, user: TokenUser = Depends(can_configure),
                   conn: pymssql.Connection = Depends(get_db)) -> dict:
    current = _machine(conn, machine_id)
    changes = body.model_dump(exclude_unset=True, exclude_none=True, exclude={"plc"})
    # Roller, kayıttan SONRAKİ tag listesine ve kaynaklara göre doğrulanır (yeni plc verildiyse o, yoksa kayıtlı olan)
    tags = body.plc.tags if body.plc else (plc["tags"] if (plc := _plc(conn, machine_id)) else None)
    if tags is not None and (body.plc or "state_source" in changes or "scrap_source" in changes):
        _require_roles(tags, changes.get("state_source", current["state_source"]),
                       changes.get("scrap_source", current["scrap_source"]))
    if "line_id" in changes:
        _check_standalone_capacity(conn, changes["line_id"], machine_id)
    crud.update(conn, "machines", machine_id, changes, touch_updated_at=True)
    if body.plc:
        _save_plc(conn, machine_id, body.plc, user.id)
    conn.commit()
    return get_machine(machine_id, conn)


class MachineUsage(BaseModel):
    """Makineye bağlı kayıtlar. has_history: üretim verisi var (silinemez, pasifleştirilir; yönetici verisiyle silebilir)."""

    state_intervals: int
    counter_minutes: int
    telemetry: int
    downtimes: int
    scrap_entries: int
    orders: int
    first_ts: UtcDatetime | None
    last_ts: UtcDatetime | None
    has_history: bool
    is_active: bool
    # Pasifleştirildikten sonra ingestion'ın makine listesini yenilemesi için beklenen süre (sn); 0 → verisiyle silinebilir
    purge_wait_seconds: int


PURGE_WAIT_SECONDS = 60   # ingestion kayıt yenileme aralığının (REGISTRY_REFRESH_MS, 30 sn) iki katı


def _usage(conn: pymssql.Connection, machine_id: int) -> dict:
    row = fetch_one(conn, """
        SELECT (SELECT COUNT(*) FROM dbo.machine_state_intervals WHERE machine_id = %(m)s) AS state_intervals,
               (SELECT COUNT(*) FROM dbo.counter_deltas_1m WHERE machine_id = %(m)s) AS counter_minutes,
               (SELECT COUNT_BIG(*) FROM dbo.machine_telemetry WHERE machine_id = %(m)s) AS telemetry,
               (SELECT COUNT(*) FROM dbo.downtime_logs WHERE machine_id = %(m)s) AS downtimes,
               (SELECT COUNT(*) FROM dbo.manual_scrap_entries WHERE machine_id = %(m)s) AS scrap_entries,
               (SELECT COUNT(*) FROM dbo.production_orders WHERE machine_id = %(m)s) AS orders,
               (SELECT MIN(start_ts) FROM dbo.machine_state_intervals WHERE machine_id = %(m)s) AS first_ts,
               (SELECT MAX(ISNULL(end_ts, start_ts)) FROM dbo.machine_state_intervals WHERE machine_id = %(m)s) AS last_ts,
               m.is_active,
               CASE WHEN m.is_active = 1 THEN %(wait)s
                    ELSE CASE WHEN DATEDIFF(second, m.updated_at, SYSUTCDATETIME()) >= %(wait)s THEN 0
                              ELSE %(wait)s - DATEDIFF(second, m.updated_at, SYSUTCDATETIME()) END END AS purge_wait_seconds
        FROM dbo.machines m WHERE m.id = %(m)s""", {"m": machine_id, "wait": PURGE_WAIT_SECONDS})
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Makine bulunamadı")
    row["has_history"] = bool(row["state_intervals"] or row["counter_minutes"] or row["telemetry"] or row["downtimes"] or row["scrap_entries"])
    return row


@router.get("/machines/{machine_id}/usage", response_model=MachineUsage, dependencies=[Depends(can_configure)])
def machine_usage(machine_id: int, conn: pymssql.Connection = Depends(get_db)) -> dict:
    return _usage(conn, machine_id)


@router.delete("/machines/{machine_id}", status_code=204)
def delete_machine(machine_id: int, purge: bool = False, confirm_code: str | None = None,
                   user: TokenUser = Depends(can_configure), conn: pymssql.Connection = Depends(get_db)) -> Response:
    """Üretim geçmişi veya iş emri olan makine silinemez (409); bunun yerine is_active=false yapın.

    purge=true (yalnızca yönetici): hatalı yaratılmış makineyi bütün verisiyle (durumlar, sayaçlar, telemetri, duruşlar,
    hurda, iş emirleri) siler. Geri alınamaz. confirm_code makine kodu olmalı; makine en az PURGE_WAIT_SECONDS önce
    pasifleştirilmiş olmalı (ingestion yazmayı bırakmış olsun).
    """
    m = _machine(conn, machine_id)
    usage = _usage(conn, machine_id)
    if not purge:
        if usage["has_history"]:
            raise HTTPException(status.HTTP_409_CONFLICT, "Makinenin üretim geçmişi var; silmek yerine pasifleştirin")
        if usage["orders"]:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                f"Makineye ait {usage['orders']} iş emri var; silmek yerine pasifleştirin (yönetici iş emirleriyle birlikte silebilir)")
    else:
        if user.role != "admin":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Makineyi verisiyle silme yetkisi yalnızca yöneticidedir")
        if confirm_code != m["code"]:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Onay için makine kodunu yazın")
        if usage["is_active"]:
            raise HTTPException(status.HTTP_409_CONFLICT, "Verisiyle silmeden önce makineyi pasifleştirin (veri yazımı durur)")
        if usage["purge_wait_seconds"] > 0:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                f"Makine yeni pasifleştirildi; veri yazımının durması için {usage['purge_wait_seconds']} sn daha bekleyin")
        params = {"m": machine_id}
        orders = "SELECT id FROM dbo.production_orders WHERE machine_id = %(m)s"
        for sql in (
            f"DELETE FROM dbo.manual_scrap_entries WHERE machine_id = %(m)s OR production_order_id IN ({orders})",
            f"DELETE FROM dbo.production_order_runs WHERE machine_id = %(m)s OR production_order_id IN ({orders})",
            "DELETE FROM dbo.production_orders WHERE machine_id = %(m)s",
            "DELETE FROM dbo.downtime_logs WHERE machine_id = %(m)s",
            "DELETE FROM dbo.machine_state_intervals WHERE machine_id = %(m)s",
            "DELETE FROM dbo.counter_deltas_1m WHERE machine_id = %(m)s",
            "DELETE FROM dbo.machine_telemetry WHERE machine_id = %(m)s",
        ):
            execute(conn, sql, params)
        log.warning("makine verisiyle silindi: %s (id %s) — %s, silen: %s", m["code"], machine_id,
                    {k: usage[k] for k in ("state_intervals", "counter_minutes", "telemetry", "downtimes", "scrap_entries", "orders")}, user.username)
    execute(conn, "DELETE FROM dbo.counter_state WHERE machine_id = %s", (machine_id,))
    crud.delete(conn, "machines", machine_id, "Makine")
    conn.commit()
    return Response(status_code=204)


@router.get("/machines/{machine_id}/plc", response_model=PlcConfigOut, dependencies=[Depends(any_user)])
def get_plc(machine_id: int, conn: pymssql.Connection = Depends(get_db)) -> dict:
    _machine(conn, machine_id)
    plc = _plc(conn, machine_id)
    if plc is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Makinenin PLC konfigürasyonu yok")
    return plc


@router.put("/machines/{machine_id}/plc", response_model=PlcConfigOut)
def put_plc(machine_id: int, body: PlcConfigIn, user: TokenUser = Depends(can_configure),
            conn: pymssql.Connection = Depends(get_db)) -> dict:
    m = _machine(conn, machine_id)
    _require_roles(body.tags, m["state_source"], m["scrap_source"])
    _save_plc(conn, machine_id, body, user.id)
    conn.commit()
    return get_plc(machine_id, conn)


@router.post("/machines/{machine_id}/plc/validate", dependencies=[Depends(can_configure)])
def validate_plc(machine_id: int, body: dict, conn: pymssql.Connection = Depends(get_db)) -> dict:
    """Kaydetmeden doğrular (konfigüratörde anlık geri bildirim için). Hatalar 200 ile döner."""
    m = _machine(conn, machine_id)
    try:
        cfg = PlcConfigIn(**body)
    except ValidationError as exc:
        return {"valid": False, "errors": [
            {"loc": list(e["loc"]), "msg": e["msg"].removeprefix("Value error, ")} for e in exc.errors(include_url=False)
        ], "warnings": []}
    errors = [{"loc": ["tags"], "msg": msg} for msg in check_required_roles(cfg.tags, m["state_source"], m["scrap_source"])]
    warnings = [f'"{a}" ve "{b}" aynı PLC belleğini okuyor' for a, b in find_overlapping_tags(cfg.tags)]
    return {"valid": not errors, "errors": errors, "warnings": warnings,
            "normalized_tags": [t.model_dump(exclude_none=True) for t in cfg.tags]}


# --- Ağaç ----------------------------------------------------------------------

@router.get("/hierarchy", dependencies=[Depends(any_user)])
def hierarchy(conn: pymssql.Connection = Depends(get_db)) -> list[dict]:
    """Alan → hat → makine ağacı (canlı panel ve konfigüratör için). Alanlar site_id taşır; fabrikalar /api/sites."""
    areas = fetch_all(conn, f"SELECT {_AREA_COLS} FROM dbo.areas ORDER BY sort_order, name")
    lines = fetch_all(conn, f"SELECT {_LINE_COLS} FROM dbo.lines ORDER BY sort_order, name")
    machines = fetch_all(conn, _MACHINE_SELECT + " ORDER BY m.sort_order, m.code")
    by_line: dict[int, list[dict]] = {}
    for m in machines:
        by_line.setdefault(m["line_id"], []).append(m)
    by_area: dict[int, list[dict]] = {}
    for l in lines:
        by_area.setdefault(l["area_id"], []).append({**l, "machines": by_line.get(l["id"], [])})
    return [{**a, "lines": by_area.get(a["id"], [])} for a in areas]
