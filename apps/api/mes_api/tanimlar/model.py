"""Tanım dosyasının biçimi (sürüm 1). Alanlar API modellerinden türetilir; aynı doğrulama kuralları geçerlidir."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

from mes_api.fault_codes import MAX_CODES
from mes_api.routers.definitions import Category, PlantSettings, ReasonColor
from mes_api.routers.edges import EdgeIn
from mes_api.routers.fault_codes import FaultCodeIn
from mes_api.routers.hierarchy import Name, PlcConfigIn, ScrapSource, Slug, StateSource
from mes_api.routers.planning import ShiftTimes, ShortName

FORMAT = "vmes-tanimlar"
MACHINE_FORMAT = "vmes-makine"
VERSION = 1

Code = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,63}$")]
ReasonCode = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")]
# Çevrim süresi dosyada sayı olarak görünür (Decimal JSON'da metne dönüşürdü)
Seconds = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=3), PlainSerializer(float, return_type=float)]


class _Doc(BaseModel):
    # Elle düzenlemede yazım hatası (ör. "slgu") sessizce yok sayılmasın
    model_config = ConfigDict(extra="forbid")


class SettingsDoc(PlantSettings, _Doc):
    maintenance_hour_local: int = Field(default=2, ge=0, le=23)


class EdgeDoc(EdgeIn, _Doc):
    """Yerel edge'in adresi dosyaya yazılmaz: içe aktarılan kurulumun Node-RED adresi (LOCAL_NODERED_URL) kullanılır."""


class ReasonDoc(_Doc):
    code: ReasonCode
    name: Annotated[str, Field(min_length=1, max_length=100)]
    category: Category
    parent: ReasonCode | None = Field(default=None, description="üst nedenin kodu")
    color: ReasonColor | None = None
    is_active: bool = True
    sort_order: int = 0


class ShiftVersionDoc(ShiftTimes, _Doc):
    valid_from: date | None = None


class ShiftDoc(_Doc):
    name: ShortName
    versions: Annotated[list[ShiftVersionDoc], Field(min_length=1)]


class PatternDoc(_Doc):
    name: ShortName
    sort_order: int = 0
    shifts: list[ShortName] = Field(default=[], description="vardiya adları; boş → üretim yok")


class PlanDoc(_Doc):
    pattern: ShortName
    start_date: date
    end_date: date | None = None


class PlcDoc(PlcConfigIn, _Doc):
    """edge_id yerine edge kodu (edge_id dosyada yer almaz)."""

    edge: Annotated[str, Field(pattern=r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")]


class FaultCodeDoc(FaultCodeIn, _Doc):
    """reason_id yerine duruş nedeninin kodu."""

    reason: ReasonCode | None = None


class MachineDoc(_Doc):
    code: Slug
    name: Name
    is_active: bool = True
    state_source: StateSource = "tag"
    counter_idle_seconds: int = Field(default=120, ge=5, le=3600)
    scrap_source: ScrapSource = "manual"
    sort_order: int = 0
    plc: PlcDoc | None = None
    fault_codes: Annotated[list[FaultCodeDoc], Field(max_length=MAX_CODES)] = []


class LineDoc(_Doc):
    slug: Slug
    name: Name
    sort_order: int = 0
    is_standalone: bool = False
    plans: list[PlanDoc] = []
    machines: list[MachineDoc] = []


class AreaDoc(_Doc):
    slug: Slug
    name: Name
    sort_order: int = 0
    lines: list[LineDoc] = []


class SiteDoc(_Doc):
    slug: Slug
    name: Name
    sort_order: int = 0
    shifts: list[ShiftDoc] = []
    work_patterns: list[PatternDoc] = []
    areas: list[AreaDoc] = []


class RateDoc(_Doc):
    machine: Slug
    ideal_cycle_seconds: Seconds


class ProductDoc(_Doc):
    code: Code
    name: Annotated[str, Field(min_length=1, max_length=200)]
    is_active: bool = True
    rates: list[RateDoc] = []


class TanimDosyasi(_Doc):
    format: Literal["vmes-tanimlar"] = FORMAT
    version: Literal[1] = VERSION
    exported_at: datetime | None = None
    settings: SettingsDoc | None = None
    edges: list[EdgeDoc] = []
    downtime_reasons: list[ReasonDoc] = []
    sites: Annotated[list[SiteDoc], Field(min_length=1)]
    products: list[ProductDoc] = []


class MakineDosyasi(_Doc):
    """Tek makinenin PLC konfigürasyonu ve arıza kodu listesi (makine kopyalama)."""

    format: Literal["vmes-makine"] = MACHINE_FORMAT
    version: Literal[1] = VERSION
    exported_at: datetime | None = None
    machine: MachineDoc
