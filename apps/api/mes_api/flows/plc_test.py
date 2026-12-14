"""PLC bağlantı testi (ARCHITECTURE §7.1, §14.1): edge'in Node-RED'i üzerinden tek seferlik okuma.

Akış: edge'e geçici bir ``mes-test-…`` sekmesi dağıtılır. Sekmede, makinenin bağlantı ayarları ve tag'leriyle
aynı ``s7 endpoint`` / ``s7 in`` düğümleri bulunur ve sonuçlar sekmenin flow context'ine yazılır:

    values  son okunan değerler (tag adı → değer)
    status  S7 bağlantı durumu ("green:online", "yellow:connecting", "red:offline")
    errors  son hatalar (catch düğümü; endpoint hataları da buraya düşer)

API context'i Admin API'den (``GET /context/flow/{sekme}``) okur, sonra sekmeyi kaldırır. Yalnızca test sekmesi
başlatılıp durdurulur; diğer hatların okuması kesilmez. Kaldırma başarısız olursa sekme bir sonraki normal
dağıtımda silinir (``mes-`` önekli, yönetilen sekme) ve sonraki test eski test sekmelerini temizler.

Gözlemler (node-red-contrib-s7 3.1, dev Node-RED ile doğrulandı):
- Ulaşılamayan IP'de durum uzun süre "connecting" kalır; nodes7 10 sn sonra "Timeout connecting to the
  transport" verir. Böyle bir sekmeyi durdurmak Node-RED'in kapanma zaman aşımı (15 sn) kadar sürer.
- Geçersiz bir adres bütün okumayı düşürür: "Error returned from request of Area [132] DB [1] Addr [60000]
  Len [4]: "Invalid address"" (yalnızca ilk hatalı adres bildirilir).
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from mes_api.flows.generator import MANAGED_PREFIX, MachineSpec, TagSpec, lreal_tags, _tab_of, lreal_js, node_id, s7_endpoint
from mes_api.flows.nodered import FlowConflictError, NodeRedAdmin

TEST_PREFIX = f"{MANAGED_PREFIX}test-"
CYCLE_MS = 500
WAIT_SECONDS = 12.0          # nodes7'nin bağlantı zaman aşımı (10 sn) görülebilsin
POLL_SECONDS = 0.5
STALE_SECONDS = 120          # bundan eski test sekmeleri (yarıda kalmış test) silinir
DEPLOY_RETRIES = 3

_edge_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _edge_lock(edge_code: str) -> threading.Lock:
    """Aynı edge'de testler sırayla çalışır (rev çakışmalarını ve PLC'ye fazla bağlantıyı önler)."""
    with _locks_guard:
        return _edge_locks.setdefault(edge_code, threading.Lock())


def is_test_node(node: dict) -> bool:
    return _tab_of(node).startswith(TEST_PREFIX)


def test_tab_id(now: float | None = None) -> str:
    return f"{TEST_PREFIX}{int(now if now is not None else time.time())}-{secrets.token_hex(3)}"


def _tab_age(tab: str, now: float) -> float | None:
    m = re.match(rf"{re.escape(TEST_PREFIX)}(\d+)-", tab)
    return now - int(m.group(1)) if m else None


def _func(tab: str, key: str, name: str, code: str, y: int) -> dict:
    return {"id": node_id(tab, key), "type": "function", "z": tab, "name": name, "func": code, "outputs": 1,
            "timeout": 0, "noerr": 0, "initialize": "", "finalize": "", "libs": [], "x": 420, "y": y, "wires": [[]]}


def build_test_flow(tab: str, machine: MachineSpec) -> list[dict]:
    """Geçici test sekmesi. Endpoint, akış üreticiyle aynı ayarları kullanır (yalnızca döngü süresi kısa)."""
    spec = MachineSpec(**{**machine.__dict__, "poll_ms": CYCLE_MS})
    ep, s7in = node_id(tab, "endpoint"), node_id(tab, "s7in")
    store, st_fn, err_fn = node_id(tab, "store"), node_id(tab, "status-fn"), node_id(tab, "error-fn")
    nodes = [
        {"id": tab, "type": "tab", "label": f"MES · Bağlantı testi ({machine.host}) — geçici", "disabled": False,
         "info": "V-MES PLC bağlantı testi. Test bitince otomatik silinir; kalmışsa silinebilir."},
        s7_endpoint(ep, tab, f"test @ {machine.host}:{machine.port}", spec),
        {"id": s7in, "type": "s7 in", "z": tab, "name": "test okuma", "endpoint": ep, "mode": "all", "variable": "",
         "diff": False, "x": 140, "y": 60, "wires": [[store]]},
        # LREAL bayt dizileri normal akıştaki gibi çözülür: test, MES'in göreceği değeri gösterir
        _func(tab, "store", "değerler",
              lreal_js(lreal_tags(machine)) + "flow.set('values', msg.payload);\nreturn null;", 60),
        {"id": node_id(tab, "status"), "type": "status", "z": tab, "name": "", "scope": [s7in], "x": 140, "y": 120, "wires": [[st_fn]]},
        _func(tab, "status-fn", "durum", "const s = msg.status || {};\nflow.set('status', (s.fill || '') + ':' + (s.text || ''));\nreturn null;", 120),
        {"id": node_id(tab, "catch"), "type": "catch", "z": tab, "name": "", "scope": None, "uncaught": False,
         "x": 140, "y": 180, "wires": [[err_fn]]},
        _func(tab, "error-fn", "hatalar",
              "const e = flow.get('errors') || [];\nconst m = String((msg.error && msg.error.message) || msg.error || '').slice(0, 300);\n"
              "if (!e.includes(m)) e.push(m);\nflow.set('errors', e.slice(-5));\nreturn null;", 180),
    ]
    return nodes   # function düğümlerinin çıkışı boş: sonuçlar yalnızca context'e yazılır


# --- Context ------------------------------------------------------------------------

def _decode(entry: dict | None) -> object:
    """Admin API context değeri: {"msg": <JSON metni veya düz metin>, "format": "Object" | "string[n]" | ...}."""
    if not entry:
        return None
    raw, fmt = entry.get("msg"), str(entry.get("format", ""))
    if fmt.startswith("string"):
        return raw
    try:
        return json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return raw


@dataclass
class Observation:
    values: dict | None = None
    status: str | None = None
    errors: list[str] | None = None

    @classmethod
    def from_context(cls, ctx: dict) -> Observation:
        values = _decode(ctx.get("values"))
        errors = _decode(ctx.get("errors"))
        status = _decode(ctx.get("status"))
        return cls(values=values if isinstance(values, dict) else None,
                   status=status if isinstance(status, str) else None,
                   errors=[str(e) for e in errors] if isinstance(errors, list) else None)


# --- Teşhis -------------------------------------------------------------------------

_ADDR_ERR = re.compile(r"DB \[(\d+)\] Addr \[(\d+)\]")
_TAG_ADDR = re.compile(r"^DB(\d+),[A-Z]+(\d+)")


def _tags_at(tags: tuple[TagSpec, ...], db: int, offset: int) -> list[str]:
    out = []
    for t in tags:
        m = _TAG_ADDR.match(t.address)
        if m and int(m.group(1)) == db and int(m.group(2)) == offset:
            out.append(t.name)
    return out


def diagnose(errors: list[str], status: str | None, got_values: bool, tags: tuple[TagSpec, ...]) -> tuple[str, str] | None:
    """(kod, açıklama). Kodlar: unreachable, refused, no_route, putget, address, type, timeout, unknown."""
    if got_values and not errors:
        return None
    text = " | ".join(errors)
    m = _ADDR_ERR.search(text)
    where = ""
    if m:
        db, off = int(m.group(1)), int(m.group(2))
        names = _tags_at(tags, db, off)
        where = f" (DB{db}, bayt {off}" + (f": {', '.join(names)}" if names else "") + ")"
    if re.search(r"not allowed|access not allowed|not implemented on the module|Function not available", text, re.I):
        return "putget", ("PLC okumaya izin vermedi" + where + ". CPU ayarlarında \"Permit access with PUT/GET communication\" "
                          "açık olmalı; erişim koruması (parola/erişim seviyesi) okumayı engellemiyor olmalı.")
    if re.search(r"Object does not exist", text, re.I):
        return "address", f"DB bulunamadı{where}. DB numarasını ve DB'nin PLC'ye yüklendiğini kontrol edin."
    if re.search(r"Invalid address", text, re.I):
        return "address", (f"Geçersiz adres{where}: adres DB boyutunu aşıyor olabilir ya da DB'de \"Optimized block access\" açık "
                           "(mutlak adresleme için kapalı olmalı). İlk hatalı adres bildirilir; düzeltip tekrar test edin.")
    if re.search(r"Data type (not supported|inconsistent)", text, re.I):
        return "type", f"Veri tipi PLC'deki tanımla uyuşmuyor{where}."
    if re.search(r"ECONNREFUSED", text):
        return "refused", ("PLC'nin IP'sine ulaşıldı ama bağlantı reddedildi: bu IP'de S7 servisi (TCP 102) yok ya da port farklı. "
                           "IP'yi ve portu kontrol edin.")
    if re.search(r"EHOSTUNREACH|ENETUNREACH", text):
        return "no_route", "Edge'den PLC'nin ağına yol yok (EHOSTUNREACH). IP'yi ve ağ yönlendirmesini kontrol edin."
    if re.search(r"Request timeout", text, re.I):
        return "timeout", "PLC'ye bağlanıldı ama okuma isteğine yanıt gelmedi. PLC yükünü ve rack/slot ayarını kontrol edin."
    if re.search(r"Timeout connecting", text, re.I) or (not got_values and (status or "").endswith(":connecting")):
        return "unreachable", ("PLC'ye bağlanılamadı (zaman aşımı). IP adresi, rack/slot ve ağ erişimi kontrol edilmeli: "
                               "doğrudan erişimde sunucudan PLC'ye TCP 102 izni (IT), HUBBOX'ta makine ağı bağlantısı.")
    if not got_values and not errors:
        return "unknown", "Süre içinde ne değer ne hata alındı. Edge'in Node-RED günlüklerine bakın."
    return "unknown", f"Okuma hatası: {errors[-1] if errors else status}"


# --- Çalıştırma ---------------------------------------------------------------------

def _deploy(nr: NodeRedAdmin, change: Callable[[list[dict]], list[dict]]) -> None:
    """Güncel akışı okuyup ``change`` ile değiştirerek dağıtır; araya başka deploy girerse tekrar dener."""
    for attempt in range(DEPLOY_RETRIES):
        flows, rev = nr.get_flows()
        try:
            nr.deploy_flows(change(flows), rev)
            return
        except FlowConflictError:
            if attempt == DEPLOY_RETRIES - 1:
                raise


def run_test(nr: NodeRedAdmin, edge_code: str, machine: MachineSpec, *, wait: float = WAIT_SECONDS,
             sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic,
             now: Callable[[], float] = time.time) -> dict:
    """Testi çalıştırır ve sonucu döner. Node-RED'e ulaşılamazsa NodeRedError yükselir."""
    tab = test_tab_id(now())
    nodes = build_test_flow(tab, machine)
    started = clock()

    def add(flows: list[dict]) -> list[dict]:
        t = now()
        stale = {(_tab_of(n)) for n in flows if is_test_node(n) and (_tab_age(_tab_of(n), t) or 0) > STALE_SECONDS}
        return [n for n in flows if _tab_of(n) not in stale] + nodes

    def remove(flows: list[dict]) -> list[dict]:
        return [n for n in flows if _tab_of(n) != tab]

    obs = Observation()
    with _edge_lock(edge_code):
        _deploy(nr, add)
        cleanup_error = None
        try:
            deadline = clock() + wait
            while clock() < deadline:
                sleep(POLL_SECONDS)
                obs = Observation.from_context(nr.get_flow_context(tab))
                if obs.values is not None:
                    break
                # Kesin hatalar (adres, izin, ret) beklemeden bildirilir; bağlantı zaman aşımı bekleme süresi içinde gelir
                if obs.errors and not any("Timeout connecting" in e for e in obs.errors) and clock() - started > 2:
                    break
        finally:
            try:
                _deploy(nr, remove)
            except Exception as exc:   # sekme sonraki dağıtımda / testte temizlenir
                cleanup_error = str(exc)

    values = obs.values or {}
    errors = obs.errors or []
    tags = [{"name": t.name, "address": t.address, "value": values.get(t.name), "read": t.name in values} for t in machine.tags]
    diag = diagnose(errors, obs.status, obs.values is not None, machine.tags)
    return {
        "ok": obs.values is not None and diag is None,
        "edge": edge_code,
        "host": machine.host,
        "port": machine.port,
        "connected": obs.values is not None or (obs.status or "").startswith("green"),
        "status": obs.status,
        "duration_ms": int((clock() - started) * 1000),
        "tags": tags,
        "errors": errors,
        "diagnosis": {"code": diag[0], "message": diag[1]} if diag else None,
        "cleanup_error": cleanup_error,
    }
