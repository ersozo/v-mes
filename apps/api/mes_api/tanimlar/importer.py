"""Tanım dosyasını doğrular ve boş bir kuruluma tek işlemde yazar.

Sıra: dosya biçimi (Pydantic; API ile aynı alan kuralları) → kayıtlar arası kurallar (benzersizlik, referanslar,
tekil makine, zorunlu tag rolleri, plan çakışmaları) → kurulumun boş olması → yazım. Bir hata varsa hiçbir şey yazılmaz.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import pymssql
from pydantic import ValidationError

from mes_api import crud
from mes_api.db import execute
from mes_api.plc import check_required_roles
from mes_api.routers.hierarchy import _save_plc
from mes_api.routers.planning import _insert_version, _save_pattern_shifts
from mes_api.tanimlar.export import has_definitions
from mes_api.tanimlar.model import FORMAT, MACHINE_FORMAT, VERSION, TanimDosyasi

BLOCKING_LABELS = {
    "areas": "alan", "edges": "edge", "shifts": "vardiya", "work_patterns": "çalışma düzeni",
    "products": "ürün", "downtime_reasons": "duruş nedeni", "machines": "makine",
    "utility_prices": "birim fiyat",
}


@dataclass
class ImportReport:
    valid: bool = False
    errors: list[str] = field(default_factory=list)
    # İçe aktarmayı engelleyen mevcut kayıtlar (kurulum boş değil)
    blocking: dict[str, int] = field(default_factory=dict)
    summary: dict[str, int] = field(default_factory=dict)
    applied: bool = False

    def as_dict(self) -> dict:
        return {"valid": self.valid, "errors": self.errors, "blocking": self.blocking, "summary": self.summary, "applied": self.applied}


# --- Dosyayı okuma ----------------------------------------------------------------

_KEY_FIELDS = ("code", "slug", "name", "pattern", "machine")


def _label(raw: Any, loc: tuple) -> str:
    """Pydantic hata yolunu okunur hale getirir: liste indeksi yerine kaydın kodu/adı (ör. sites[buzdolabi].areas[mekanik-1])."""
    out, node = "", raw
    for step in loc:
        if isinstance(step, int):
            item = node[step] if isinstance(node, list) and 0 <= step < len(node) else None
            key = next((item[k] for k in _KEY_FIELDS
                        if isinstance(item, dict) and isinstance(item.get(k), (str, int)) and not isinstance(item.get(k), bool)), None)
            out += f"[{key if key is not None else step}]"
            node = item
        else:
            out += ("." if out else "") + str(step)
            node = node.get(step) if isinstance(node, dict) else None
    return out


def parse(raw: str | bytes | dict) -> tuple[TanimDosyasi | None, list[str]]:
    if isinstance(raw, (str, bytes)):
        try:
            raw = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            return None, [f"Dosya geçerli bir JSON değil: {e}"]
    if not isinstance(raw, dict):
        return None, ["Dosya bir JSON nesnesi olmalı"]
    if raw.get("format") == MACHINE_FORMAT:
        return None, ["Bu bir makine dosyası; PLC konfigüratöründe makinenin ayarlarından yükleyin"]
    if raw.get("format") != FORMAT:
        return None, [f'Dosya bir V-MES tanım dosyası değil ("format": "{FORMAT}" bekleniyor)']
    if raw.get("version") != VERSION:
        return None, [f"Desteklenmeyen dosya sürümü: {raw.get('version')!r} (bu sürüm {VERSION} okur)"]
    try:
        return TanimDosyasi.model_validate(raw), []
    except ValidationError as exc:
        return None, [f"{_label(raw, e['loc'])}: {e['msg'].removeprefix('Value error, ')}" for e in exc.errors(include_url=False)]


# --- Kayıtlar arası kurallar --------------------------------------------------------------

def _dups(values: list) -> list:
    return sorted(v for v, n in Counter(values).items() if n > 1)


def check(doc: TanimDosyasi) -> list[str]:
    errors: list[str] = []
    err = errors.append

    edge_codes = [e.code for e in doc.edges]
    for c in _dups(edge_codes):
        err(f'edge "{c}" birden fazla kez tanımlı')
    if sum(e.kind == "local" for e in doc.edges) > 1:
        err("en fazla bir yerel edge (sunucudaki Node-RED) olabilir")

    reasons = {r.code: r for r in doc.downtime_reasons}
    for c in _dups([r.code for r in doc.downtime_reasons]):
        err(f'duruş nedeni "{c}" birden fazla kez tanımlı')
    for r in doc.downtime_reasons:
        if r.parent is None:
            continue
        if r.parent not in reasons:
            err(f'duruş nedeni "{r.code}": üst neden "{r.parent}" dosyada yok')
            continue
        seen, cur = {r.code}, r.parent
        while cur is not None and cur in reasons:
            if cur in seen:
                err(f'duruş nedeni "{r.code}": üst neden zinciri döngü oluşturuyor')
                break
            seen.add(cur)
            cur = reasons[cur].parent

    for s in _dups([s.slug for s in doc.sites]):
        err(f'fabrika "{s}" birden fazla kez tanımlı')
    areas = [a for s in doc.sites for a in s.areas]
    for a in _dups([a.slug for a in areas]):
        err(f'alan kısa adı "{a}" birden fazla kez kullanılmış (kurulum içinde benzersiz olmalı)')
    machines = [m for a in areas for l in a.lines for m in l.machines]
    machine_codes = {m.code for m in machines}
    for c in _dups([m.code for m in machines]):
        err(f'makine kodu "{c}" birden fazla kez kullanılmış (kurulum içinde benzersiz olmalı)')

    for site in doc.sites:
        where = f'fabrika "{site.slug}"'
        shift_names = {sh.name for sh in site.shifts}
        for n in _dups([sh.name for sh in site.shifts]):
            err(f'{where}: vardiya "{n}" birden fazla kez tanımlı')
        for sh in site.shifts:
            if _dups([str(v.valid_from) for v in sh.versions]):
                err(f'{where}, vardiya "{sh.name}": aynı geçerlilik başlangıcıyla birden fazla sürüm var')
        pattern_names = {p.name for p in site.work_patterns}
        for n in _dups([p.name for p in site.work_patterns]):
            err(f'{where}: çalışma düzeni "{n}" birden fazla kez tanımlı')
        for p in site.work_patterns:
            for sn in sorted(set(p.shifts) - shift_names):
                err(f'{where}, çalışma düzeni "{p.name}": vardiya "{sn}" bu fabrikada yok')

        for area in site.areas:
            for n in _dups([l.slug for l in area.lines]):
                err(f'alan "{area.slug}": hat kısa adı "{n}" birden fazla kez kullanılmış')
            for line in area.lines:
                lw = f'alan "{area.slug}", hat "{line.slug}"'
                if line.is_standalone and len(line.machines) > 1:
                    err(f"{lw}: tekil makine hattında en fazla bir makine olabilir ({len(line.machines)} makine var)")
                plans = sorted(line.plans, key=lambda p: p.start_date)
                for p in plans:
                    if p.pattern not in pattern_names:
                        err(f'{lw}: plandaki çalışma düzeni "{p.pattern}" bu fabrikada yok')
                    if p.end_date is not None and p.end_date < p.start_date:
                        err(f"{lw}: plan bitişi ({p.end_date}) başlangıçtan ({p.start_date}) önce")
                for a, b in zip(plans, plans[1:]):
                    if a.end_date is None or a.end_date >= b.start_date:
                        err(f"{lw}: plan aralıkları çakışıyor ({a.start_date} ve {b.start_date} başlangıçlı kayıtlar)")
                for m in line.machines:
                    mw = f'makine "{m.code}"'
                    if m.plc is not None:
                        if m.plc.edge not in edge_codes:
                            err(f'{mw}: edge "{m.plc.edge}" dosyada yok')
                        for msg in check_required_roles(m.plc.tags, m.state_source, m.scrap_source):
                            err(f"{mw}: {msg}")
                    for c in _dups([f.code for f in m.fault_codes]):
                        err(f"{mw}: arıza kodu {c} birden fazla kez var")
                    for b in _dups([f.bit_address for f in m.fault_codes if f.bit_address]):
                        err(f"{mw}: {b} bit adresi birden fazla koda atanmış")
                    for f in m.fault_codes:
                        if f.reason is not None and f.reason not in reasons:
                            err(f'{mw}: arıza kodu {f.code} için duruş nedeni "{f.reason}" dosyada yok')

    for c in _dups([p.code for p in doc.products]):
        err(f'ürün "{c}" birden fazla kez tanımlı')
    for p in doc.products:
        for mc in _dups([r.machine for r in p.rates]):
            err(f'ürün "{p.code}": makine "{mc}" için birden fazla çevrim süresi var')
        for r in p.rates:
            if r.machine not in machine_codes:
                err(f'ürün "{p.code}": makine "{r.machine}" dosyada yok')
    return errors


def summarize(doc: TanimDosyasi) -> dict[str, int]:
    areas = [a for s in doc.sites for a in s.areas]
    lines = [l for a in areas for l in a.lines]
    machines = [m for l in lines for m in l.machines]
    return {
        "sites": len(doc.sites), "areas": len(areas), "lines": len(lines), "machines": len(machines),
        "tags": sum(len(m.plc.tags) for m in machines if m.plc), "fault_codes": sum(len(m.fault_codes) for m in machines),
        "edges": len(doc.edges), "shifts": sum(len(s.shifts) for s in doc.sites),
        "work_patterns": sum(len(s.work_patterns) for s in doc.sites), "plans": sum(len(l.plans) for l in lines),
        "downtime_reasons": len(doc.downtime_reasons), "products": len(doc.products),
    }


# --- Yazım ----------------------------------------------------------------------

def apply(conn: pymssql.Connection, doc: TanimDosyasi, user_id: int | None) -> None:
    """Doğrulanmış dosyayı yazar; commit etmez (çağıran karar verir)."""
    if doc.settings is not None:
        for key, value in doc.settings.model_dump().items():
            execute(conn, """
                MERGE dbo.plant_settings AS t USING (SELECT %(k)s AS [key]) AS s ON t.[key] = s.[key]
                WHEN MATCHED THEN UPDATE SET value = %(v)s, updated_at = SYSUTCDATETIME()
                WHEN NOT MATCHED THEN INSERT ([key], value) VALUES (%(k)s, %(v)s);""", {"k": key, "v": str(value)})

    # Boş kurulumda yalnızca migration'ın açtığı boş fabrika(lar) vardır; dosyadakiler onların yerine geçer
    execute(conn, "DELETE FROM dbo.sites")

    edge_ids = {e.code: crud.insert(conn, "edges", e.model_dump()) for e in doc.edges}

    reason_ids = {r.code: crud.insert(conn, "downtime_reasons", r.model_dump(exclude={"parent"})) for r in doc.downtime_reasons}
    for r in doc.downtime_reasons:
        if r.parent is not None:
            crud.update(conn, "downtime_reasons", reason_ids[r.code], {"parent_id": reason_ids[r.parent]})

    machine_ids: dict[str, int] = {}
    for site in doc.sites:
        site_id = crud.insert(conn, "sites", {"slug": site.slug, "name": site.name, "sort_order": site.sort_order})
        shift_ids = {}
        for sh in site.shifts:
            shift_ids[sh.name] = crud.insert(conn, "shifts", {"site_id": site_id, "name": sh.name})
            for v in sh.versions:
                _insert_version(conn, shift_ids[sh.name], v.valid_from, v)
        pattern_ids = {}
        for p in site.work_patterns:
            pattern_ids[p.name] = crud.insert(conn, "work_patterns", {"site_id": site_id, "name": p.name, "sort_order": p.sort_order})
            _save_pattern_shifts(conn, pattern_ids[p.name], sorted({shift_ids[n] for n in p.shifts}))
        for area in site.areas:
            area_id = crud.insert(conn, "areas", {"site_id": site_id, "slug": area.slug, "name": area.name, "sort_order": area.sort_order})
            for line in area.lines:
                line_id = crud.insert(conn, "lines", {"area_id": area_id, **line.model_dump(include={"slug", "name", "sort_order", "is_standalone"})})
                for p in line.plans:
                    execute(conn, "INSERT INTO dbo.line_plans (line_id, pattern_id, start_date, end_date, created_by) VALUES (%s, %s, %s, %s, %s)",
                            (line_id, pattern_ids[p.pattern], p.start_date, p.end_date, user_id))
                for m in line.machines:
                    machine_ids[m.code] = mid = crud.insert(conn, "machines", {"line_id": line_id, **m.model_dump(exclude={"plc", "fault_codes"})})
                    if m.plc is not None:
                        _save_plc(conn, mid, m.plc.model_copy(update={"edge_id": edge_ids[m.plc.edge]}), user_id)
                    for f in m.fault_codes:
                        execute(conn, """INSERT INTO dbo.machine_fault_codes
                                         (machine_id, code, plc_text, plc_group, bit_address, reason_id, counts_as_stop, updated_by)
                                         VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                                (mid, f.code, f.plc_text, f.plc_group, f.bit_address, reason_ids.get(f.reason) if f.reason else None,
                                 f.counts_as_stop, user_id))

    for p in doc.products:
        product_id = crud.insert(conn, "products", p.model_dump(include={"code", "name", "is_active"}))
        for r in p.rates:
            execute(conn, "INSERT INTO dbo.product_machine_rates (product_id, machine_id, ideal_cycle_seconds) VALUES (%s, %s, %s)",
                    (product_id, machine_ids[r.machine], str(r.ideal_cycle_seconds)))


def import_definitions(conn: pymssql.Connection, raw: str | bytes | dict, user_id: int | None, dry_run: bool = True) -> ImportReport:
    """dry_run: yalnızca doğrular ve özet döner. Aksi halde geçerliyse yazar ve commit eder."""
    report = ImportReport()
    doc, report.errors = parse(raw)
    if doc is None:
        return report
    report.summary = summarize(doc)
    report.errors = check(doc)
    report.blocking = has_definitions(conn)
    report.valid = not report.errors and not report.blocking
    if report.valid and not dry_run:
        try:
            apply(conn, doc, user_id)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        report.applied = True
    return report


def blocking_message(blocking: dict[str, int]) -> str:
    items = ", ".join(f"{n} {BLOCKING_LABELS.get(k, k)}" for k, n in blocking.items())
    return f"Kurulum boş değil ({items}). Tanım dosyası yalnızca boş bir kuruluma içe aktarılır (KURULUM-UBUNTU §8.3)."
