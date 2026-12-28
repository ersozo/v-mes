"""Kayıtlı makinelerden Node-RED akışı üretir.

Çıktı, Node-RED'in düz akış listesi biçimindedir (sekmeler + düğümler). Yönetilen tüm
öğelerin ID'leri deterministiktir; aynı girdi her zaman aynı JSON'ı üretir. Böylece
``Node-RED-Deployment-Type: flows`` ile deploy edildiğinde yalnızca değişen hatların
sekmeleri yeniden başlar.

Yönetilen sekmeler:
    mes-edge-{edge_id}   heartbeat (edge'in makinesi olan her fabrika için bir mesaj)
    mes-line-{line_id}   hattaki her makine için S7 okuma → normalize → MQTT
    mes-energy-{site_id} fabrikanın enerji analizörleri (PLC'deki DB_Energy → MQTT)

UNS topic'leri (ARCHITECTURE §4): ``{site}/{area}/{machine}/telemetry|status`` ve
``{site}/_edge/{edge_id}/heartbeat``, ``{site}/_meter/{meter}/telemetry|status``. Hat topic'te yer almaz; sekmeler yine hat başınadır.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from mes_api.energy import Layout, meter_addresses
from mes_api.plc import parse_s7_address

PAYLOAD_VERSION = 1
MANAGED_PREFIX = "mes-"
HEARTBEAT_SECONDS = 10

# "env" modunda MQTT bağlantı bilgileri Node-RED konteynerinin ortam değişkenlerinden okunur
# (bizim compose'daki Node-RED). Ortam değişkenlerini yönetemediğimiz edge'lerde (ör. HUBBOX
# içindeki Node-RED) "inline" mod kullanılır: değerler akışa yazılır; şifre Node-RED'in
# şifreli credential deposunda saklanır, akış JSON'ında görünmez.
MQTT_HOST_REF = "${MQTT_HOST}"
MQTT_CA_REF = "${MQTT_CA_FILE}"
MQTT_USER_REF = "${MQTT_USER}"
MQTT_PASSWORD_REF = "${MQTT_PASSWORD}"


@dataclass(frozen=True)
class TagSpec:
    name: str
    address: str
    role: str = "process"


@dataclass(frozen=True)
class MachineSpec:
    code: str
    name: str
    edge: str                 # makineyi okuyan edge'in kodu (heartbeat topic'indeki edge_id)
    host: str
    port: int
    rack: int
    slot: int
    poll_ms: int
    tags: tuple[TagSpec, ...]


@dataclass(frozen=True)
class LineSpec:
    id: int
    site_slug: str
    area_slug: str
    slug: str
    name: str
    machines: tuple[MachineSpec, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class MeterSpec:
    """Enerji analizörü: PLC'deki DB_Energy.Meter[index] veya Energy Suite yapısı."""

    code: str
    name: str
    site_id: int
    site_slug: str
    site_name: str
    edge: str
    host: str
    port: int
    rack: int
    slot: int
    poll_ms: int
    db_number: int
    meter_index: int
    db_offset: int = 0
    layout: Layout = "vmes"
    energy_unit: str | None = None
    power_unit: str | None = None
    status_ok: int | None = None
    energy_address: str | None = None

    @property
    def tags(self) -> tuple[TagSpec, ...]:
        return tuple(TagSpec(name, address) for name, address in meter_addresses(
            self.db_number, self.meter_index, self.db_offset, self.layout, self.energy_address))


def node_id(*parts: object) -> str:
    """Kararlı 16 haneli onaltılık düğüm ID'si (Node-RED biçimine uygun)."""
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:16]


def line_tab_id(line_id: int) -> str:
    return f"{MANAGED_PREFIX}line-{line_id}"


def edge_tab_id(edge_id: str) -> str:
    return f"{MANAGED_PREFIX}edge-{edge_id}"


def energy_tab_id(site_id: int) -> str:
    return f"{MANAGED_PREFIX}energy-{site_id}"


def is_managed(node: dict) -> bool:
    """Düğüm (veya sekme) MES tarafından mı yönetiliyor?"""
    return str(node.get("id", "")).startswith(MANAGED_PREFIX) or str(node.get("z", "")).startswith(MANAGED_PREFIX)


def _js(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


@dataclass(frozen=True)
class MqttOptions:
    """Edge'in broker'a bağlantısı.

    mode="env"    : host/kullanıcı/şifre/CA Node-RED ortam değişkenlerinden (${MQTT_HOST} …)
    mode="inline" : host/kullanıcı/şifre/CA yolu doğrudan akışa yazılır (ortamı yönetilemeyen edge)
    Edge sahada, broker merkezdeyse TLS (8883) önerilir.
    """

    tls: bool = False
    port: int = 1883
    mode: str = "env"
    host: str | None = None
    user: str | None = None
    password: str | None = field(default=None, repr=False)
    ca_file: str | None = None
    # Şifre değişikliğinin fark hesabında görünmesi için (credentials Node-RED'den okunamaz);
    # HMAC ile üretilir, şifreyi açığa çıkarmaz.
    secret: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.mode not in ("env", "inline"):
            raise ValueError("MQTT modu 'env' veya 'inline' olmalı")
        if self.mode == "inline" and not (self.host and self.user and self.password):
            raise ValueError("HUBBOX edge'leri için FLOW_MQTT_HOST, FLOW_MQTT_USER ve FLOW_MQTT_PASSWORD gerekli")
        if self.mode == "inline" and self.tls and not self.ca_file:
            raise ValueError("inline modda TLS için edge üzerindeki CA dosyası yolu (FLOW_MQTT_CA_FILE) gerekli")

    def credential_fingerprint(self) -> str | None:
        if self.mode != "inline":
            return None
        import hmac

        key = (self.secret or "vmes").encode()
        return hmac.new(key, f"{self.user}\0{self.password}".encode(), hashlib.sha256).hexdigest()[:16]


def _tls_config(tab: str, mqtt: MqttOptions) -> dict:
    return {
        "id": node_id(tab, "tls"),
        "type": "tls-config",
        "z": tab,
        "name": "MES broker CA",
        "cert": "",
        "key": "",
        "ca": mqtt.ca_file if mqtt.mode == "inline" else MQTT_CA_REF,
        "certname": "",
        "keyname": "",
        "caname": "",
        "servername": "",
        "verifyservercert": True,
        "alpnprotocol": "",
    }


def _broker(tab: str, client_id: str, label: str, mqtt: MqttOptions = MqttOptions()) -> list[dict]:
    nodes = [_tls_config(tab, mqtt)] if mqtt.tls else []
    inline = mqtt.mode == "inline"
    nodes.append({
        "id": node_id(tab, "broker"),
        "type": "mqtt-broker",
        "z": tab,
        "name": label,
        "broker": mqtt.host if inline else MQTT_HOST_REF,
        "port": str(mqtt.port),
        "clientid": client_id,
        "autoConnect": True,
        "usetls": mqtt.tls,
        **({"tls": node_id(tab, "tls")} if mqtt.tls else {}),
        "protocolVersion": "4",
        "keepalive": "30",
        "cleansession": True,
        "autoUnsubscribe": True,
        "birthTopic": "",
        "closeTopic": "",
        "willTopic": "",
        **({"mesCredentialFingerprint": mqtt.credential_fingerprint()} if inline else {}),
        "credentials": {"user": mqtt.user, "password": mqtt.password} if inline else {"user": MQTT_USER_REF, "password": MQTT_PASSWORD_REF},
    })
    return nodes


def _mqtt_out(tab: str, broker_id: str, y: int) -> dict:
    return {
        "id": node_id(tab, "mqtt-out"),
        "type": "mqtt out",
        "z": tab,
        "name": "EMQX",
        "topic": "",       # msg.topic kullanılır
        "qos": "1",
        "retain": "",      # msg.retain kullanılır (status mesajları retained)
        "broker": broker_id,
        "x": 900,
        "y": y,
        "wires": [],
    }


def _online_key(status_topic: str) -> str:
    """Son yayınlanan çevrimiçi durumu (flow context; deploy'da korunur, Node-RED yeniden başlayınca silinir).

    Anahtar status topic'ini içerir: topic değişirse (ör. alan kısa adı) ilk okumada yeni topic'e retained
    status yeniden yayınlanır; aksi halde eski değer korunduğu için yeni topic'te retained mesaj oluşmazdı.
    """
    return f"online:{status_topic}"


def _alarm_tags(machine: MachineSpec) -> list[dict]:
    """Alarm biti tag'leri: ad, DB, başlangıç baytı (ARCHITECTURE §14.2)."""
    out = []
    for t in machine.tags:
        if t.role != "alarm_bits":
            continue
        a = parse_s7_address(t.address)
        out.append({"name": t.name, "db": a.db, "offset": a.offset})
    return out


def _alarm_js(alarm_tags: list[dict]) -> tuple[str, str, str]:
    """Normalize fonksiyonuna eklenen alarm çözme parçaları: (hazırlık, tag filtresi, payload alanı).

    Alarm word'leri ``tags`` içinde gönderilmez; aktif bitler DB → ``bayt*8 + bit`` listesi olarak ``alarms``
    alanında gider. Siemens word'ünde yüksek bayt önce gelir: word i'nin k. biti, k < 8 ise bir sonraki bayttadır.
    Bir alarm tag'i okunamadıysa (değer dizi/sayı değil) alan hiç gönderilmez: durum bilinmiyor sayılır.
    """
    if not alarm_tags:
        return "", "", ""
    prep = f"""const ALARM_TAGS = {_js(alarm_tags)};
let alarms = {{}};
for (const a of ALARM_TAGS) {{
    let words = (msg.payload || {{}})[a.name];
    if (typeof words === "number") words = [words];
    if (!Array.isArray(words) || !words.every((w) => typeof w === "number" && Number.isFinite(w))) {{ alarms = null; break; }}
    const bits = alarms[a.db] || (alarms[a.db] = []);
    words.forEach((w, i) => {{
        w &= 0xffff;
        for (let k = 0; w !== 0 && k < 16; k++) {{
            if (w & (1 << k)) bits.push((a.offset + 2 * i + (k < 8 ? 1 : 0)) * 8 + (k % 8));
        }}
    }});
}}
"""
    skip = "    if (ALARM_TAGS.some((a) => a.name === k)) continue;\n"
    field_ = "\nif (alarms) out[0].payload.alarms = alarms;"
    return prep, skip, field_


COUNTER_ROLES = frozenset({"total_count", "scrap_count"})


def lreal_tags(machine: MachineSpec) -> list[dict]:
    """LREAL tag'leri: sürücü 8 baytlık dizi verir, normalize fonksiyonu sayıya çevirir. Sayaçlar yuvarlanır."""
    return [
        {"name": t.name, "round": t.role in COUNTER_ROLES}
        for t in machine.tags
        if parse_s7_address(t.address).type == "LREAL"
    ]


def lreal_js(lreal_tags: list[dict]) -> str:
    """``payload`` içindeki LREAL bayt dizilerini (big-endian IEEE 754 double) sayıya çeviren JS parçası.

    8 geçerli bayt gelmezse ya da sonuç sonlu değilse değer silinir (okunamadı sayılır). Sayaç rollerinde değer en
    yakın tam sayıya yuvarlanır (ingestion tam sayı bekler; LREAL 2^53'e kadar tam sayıları kayıpsız tutar).
    Çözülmüş kopya ``msg.payload``'a yazılır; sonraki kod değişmez. LREAL'i olmayan makinelerde boş döner, böylece
    akışları (ve dağıtım farkı) değişmez. Test sekmesi (plc_test) de aynı parçayı kullanır.
    """
    if not lreal_tags:
        return ""
    return f"""const LREAL_TAGS = {_js(lreal_tags)};
const payload = Object.assign({{}}, msg.payload || {{}});
for (const t of LREAL_TAGS) {{
    const b = payload[t.name];
    let v;
    if (Array.isArray(b) && b.length === 8 && b.every((x) => Number.isInteger(x) && x >= 0 && x <= 255)) {{
        v = new DataView(Uint8Array.from(b).buffer).getFloat64(0, false);
        if (t.round) v = Math.round(v);
    }}
    if (typeof v === "number" && Number.isFinite(v)) payload[t.name] = v;
    else delete payload[t.name];
}}
msg.payload = payload;
"""


def _normalize_func(machine: MachineSpec, topic: str, status_topic: str) -> str:
    prep, skip, field_ = _alarm_js(_alarm_tags(machine))
    return f"""// Otomatik üretildi — elle düzenlemeyin (MES akış üreticisi).
{lreal_js(lreal_tags(machine))}{prep}const tags = {{}};
for (const [k, v] of Object.entries(msg.payload || {{}})) {{
{skip}    if ((typeof v === "number" && Number.isFinite(v)) || typeof v === "boolean") tags[k] = v;
}}
if (Object.keys(tags).length === 0) return null;
const ts = new Date().toISOString();
const out = [{{
    topic: {_js(topic)},
    qos: 1,
    retain: false,
    payload: {{ v: {PAYLOAD_VERSION}, machine_code: {_js(machine.code)}, ts, tags }},
}}];{field_}
// Veri okunabiliyorsa PLC çevrimiçidir. İlk okumada (veya kesinti sonrası) retained status yayınla:
// S7 düğümünün ilk durum olayı akış başlarken kaçabildiği için yalnızca status düğümüne güvenilmez.
if (flow.get({_js(_online_key(status_topic))}) !== true) {{
    flow.set({_js(_online_key(status_topic))}, true);
    out.push({{ topic: {_js(status_topic)}, qos: 1, retain: true,
        payload: {{ v: {PAYLOAD_VERSION}, machine_code: {_js(machine.code)}, ts, online: true }} }});
}}
return [out];
"""


def _status_func(machine: MachineSpec | MeterSpec, topic: str, code_key: str = "machine_code") -> str:
    return f"""// Otomatik üretildi — S7 bağlantı durumunu retained status mesajına çevirir.
const s = msg.status || {{}};
let online;
if (s.fill === "green") online = true;
else if (s.fill === "red" || (s.fill === "yellow" && s.text !== "connecting")) online = false;
else return null;
if (flow.get({_js(_online_key(topic))}) === online) return null;
flow.set({_js(_online_key(topic))}, online);
const payload = {{ v: {PAYLOAD_VERSION}, {code_key}: {_js(machine.code)}, ts: new Date().toISOString(), online }};
if (!online) payload.error = String(s.text || "offline");
return {{ topic: {_js(topic)}, qos: 1, retain: true, payload }};
"""


_METER_VALUES_JS = """const values = {};
for (const [k, v] of Object.entries(msg.payload || {})) {
    if ((typeof v === "number" && Number.isFinite(v)) || typeof v === "boolean") values[k] = v;
}
"""


def _energy_suite_js(m: MeterSpec) -> str:
    """Energy Suite yapısını DB_Energy alanlarına çevirir.

    Yapıda comm_ok ve update_count yoktur: comm_ok status değerinden, update_count ölçümlerin son değişme zamanından
    üretilir (PLC analizörü okuyamayınca değerler donar). Gerilim ve frekansın hepsi 0 ise ölçüm geçerli sayılmaz.
    """
    lreals = [{"name": t.name, "round": False} for t in m.tags if parse_s7_address(t.address).type == "LREAL"]
    return f"""{lreal_js(lreals)}const STATUS_OK = {_js(m.status_ok)};
const POWER = {1000 if m.power_unit == "kW" else 1};
const ENERGY = {100 if m.energy_unit == "kWh" else 0.1}; // → 0,01 kWh
const values = {{}};
const raw = msg.payload || {{}};
for (const [k, v] of Object.entries(raw)) {{
    if (k === "status" || typeof v !== "number" || !Number.isFinite(v)) continue;
    if (k.startsWith("e_")) {{ if (v >= 0) values[k] = Math.round(v * ENERGY); }}
    else values[k] = /^[pqs]_/.test(k) ? v * POWER : v;
}}
if (typeof raw.status !== "number") return null;
const signature = JSON.stringify(values);
if (context.get("signature") !== signature) {{
    context.set("signature", signature);
    context.set("changed", Date.now());
}}
const alive = Object.entries(values).some(([k, v]) => (k.startsWith("u_") || k === "frequency") && v !== 0);
values.comm_ok = alive && (STATUS_OK === null || raw.status === STATUS_OK);
values.enabled = true;
values.error_code = raw.status;
values.update_count = context.get("changed");
"""


def _meter_func(m: MeterSpec, base: str) -> str:
    online_key = _js(_online_key(f"{base}/status"))
    return f"""// Otomatik üretildi — elle düzenlemeyin (MES akış üreticisi).
{_METER_VALUES_JS if m.layout == "vmes" else _energy_suite_js(m)}if (values.comm_ok === undefined || values.enabled === undefined || values.update_count === undefined) return null;
const ts = new Date().toISOString();
const out = [{{ topic: {_js(base + "/telemetry")}, qos: 1, retain: false,
    payload: {{ v: {PAYLOAD_VERSION}, meter_code: {_js(m.code)}, ts, values }} }}];
if (flow.get({online_key}) !== true) {{
    flow.set({online_key}, true);
    out.push({{ topic: {_js(base + "/status")}, qos: 1, retain: true,
        payload: {{ v: {PAYLOAD_VERSION}, meter_code: {_js(m.code)}, ts, online: true }} }});
}}
return [out];
"""


def s7_endpoint(id_: str, tab: str, name: str, m: MachineSpec | MeterSpec) -> dict:
    """node-red-contrib-s7 bağlantı düğümü (akış üretimi ve bağlantı testi aynı ayarları kullanır)."""
    return {
        "id": id_,
        "type": "s7 endpoint",
        "z": tab,
        "name": name,
        "transport": "iso-on-tcp",
        "address": m.host,
        "port": str(m.port),
        "rack": str(m.rack),
        "slot": str(m.slot),
        "localtsaphi": "01",
        "localtsaplo": "00",
        "remotetsaphi": "01",
        "remotetsaplo": "00",
        "connmode": "rack-slot",
        "adapter": "",
        "busaddr": "2",
        "cycletime": str(m.poll_ms),
        "timeout": str(max(1500, min(m.poll_ms, 10000))),
        # LREAL sürücüde yok: 8 baytlık BYTE dizisi okunur, normalize fonksiyonunda çözülür
        "vartable": [{"addr": parse_s7_address(t.address).driver_address(), "name": t.name} for t in m.tags],
    }


def _machine_nodes(tab: str, line: LineSpec, m: MachineSpec, row: int, mqtt_out_id: str) -> list[dict]:
    base = f"{line.site_slug}/{line.area_slug}/{m.code}"
    return _source_nodes(tab, m, row, mqtt_out_id, _normalize_func(m, f"{base}/telemetry", f"{base}/status"), _status_func(m, f"{base}/status"))


def _source_nodes(tab: str, m: MachineSpec | MeterSpec, row: int, mqtt_out_id: str, normalize: str, status: str) -> list[dict]:
    """Bir PLC kaynağının düğümleri: S7 okuma → normalize → MQTT ve bağlantı durumu → MQTT."""
    y = 60 + row * 120
    endpoint_id = node_id(tab, m.code, "endpoint")
    s7in_id = node_id(tab, m.code, "s7in")
    norm_id = node_id(tab, m.code, "normalize")
    status_id = node_id(tab, m.code, "status")
    status_fn_id = node_id(tab, m.code, "status-fn")
    return [
        s7_endpoint(endpoint_id, tab, f"{m.code} @ {m.host}:{m.port}", m),
        {
            "id": s7in_id,
            "type": "s7 in",
            "z": tab,
            "name": m.name,
            "endpoint": endpoint_id,
            "mode": "all",
            "variable": "",
            # Her döngüde tüm değerler gönderilir (değişmese de): ingestion canlılığı
            # ve sayaç hareketsizliğini bu örneklerden çıkarır.
            "diff": False,
            "x": 160,
            "y": y,
            "wires": [[norm_id]],
        },
        {
            "id": norm_id,
            "type": "function",
            "z": tab,
            "name": f"{m.code} → telemetry",
            "func": normalize,
            "outputs": 1,
            "timeout": 0,
            "noerr": 0,
            "initialize": "",
            "finalize": "",
            "libs": [],
            "x": 520,
            "y": y,
            "wires": [[mqtt_out_id]],
        },
        {
            "id": status_id,
            "type": "status",
            "z": tab,
            "name": f"{m.code} bağlantı",
            "scope": [s7in_id],
            "x": 160,
            "y": y + 50,
            "wires": [[status_fn_id]],
        },
        {
            "id": status_fn_id,
            "type": "function",
            "z": tab,
            "name": f"{m.code} → status",
            "func": status,
            "outputs": 1,
            "timeout": 0,
            "noerr": 0,
            "initialize": "",
            "finalize": "",
            "libs": [],
            "x": 520,
            "y": y + 50,
            "wires": [[mqtt_out_id]],
        },
    ]


def build_line_flow(line: LineSpec, edge_id: str, mqtt: MqttOptions = MqttOptions()) -> list[dict]:
    """Bir hattın, belirtilen edge'e atanmış makineleri için sekme (diğer edge'lerin makineleri hariç)."""
    tab = line_tab_id(line.id)
    machines = [m for m in line.machines if m.edge == edge_id]
    broker_nodes = _broker(tab, f"vmes-{edge_id}-line-{line.id}", f"EMQX ({line.area_slug}/{line.slug})", mqtt)
    mqtt_out = _mqtt_out(tab, broker_nodes[-1]["id"], 60 + max(len(machines) - 1, 0) * 60)
    nodes: list[dict] = [
        {
            "id": tab,
            "type": "tab",
            "label": f"MES · {line.name}",
            "disabled": False,
            "info": f"Otomatik üretildi: {line.area_slug}/{line.slug}. Elle yapılan değişiklikler bir sonraki deploy'da silinir.",
            "env": [],
        },
        *broker_nodes,
        mqtt_out,
    ]
    for row, machine in enumerate(sorted(machines, key=lambda m: m.code)):
        nodes.extend(_machine_nodes(tab, line, machine, row, mqtt_out["id"]))
    return nodes


def build_energy_flow(meters: list[MeterSpec], edge_id: str, mqtt: MqttOptions = MqttOptions()) -> list[dict]:
    """Bir fabrikanın, bu edge'in okuduğu enerji analizörleri (tek sekme)."""
    site_id, site_name = meters[0].site_id, meters[0].site_name
    tab = energy_tab_id(site_id)
    broker_nodes = _broker(tab, f"vmes-{edge_id}-energy-{site_id}", "EMQX (enerji)", mqtt)
    mqtt_out = _mqtt_out(tab, broker_nodes[-1]["id"], 60 + (len(meters) - 1) * 60)
    nodes: list[dict] = [
        {
            "id": tab,
            "type": "tab",
            "label": f"MES · Enerji {site_name}",
            "disabled": False,
            "info": "Otomatik üretildi: enerji analizörleri. Elle yapılan değişiklikler bir sonraki deploy'da silinir.",
            "env": [],
        },
        *broker_nodes,
        mqtt_out,
    ]
    for row, m in enumerate(sorted(meters, key=lambda m: m.code)):
        base = f"{m.site_slug}/_meter/{m.code}"
        nodes.extend(_source_nodes(tab, m, row, mqtt_out["id"], _meter_func(m, base), _status_func(m, f"{base}/status", "meter_code")))
    return nodes


def edge_sites(lines: list[LineSpec], edge_id: str) -> list[str]:
    """Edge'in makinesi olan fabrikalar (heartbeat her biri için ayrı topic'e yayınlanır)."""
    return sorted({l.site_slug for l in lines if any(m.edge == edge_id for m in l.machines)})


def build_edge_flow(edge_id: str, sites: list[str], mqtt: MqttOptions = MqttOptions()) -> list[dict]:
    """Heartbeat sekmesi. Makinesi olmayan edge sinyal yayınlamaz (izlenecek makinesi yoktur)."""
    tab = edge_tab_id(edge_id)
    messages = ", ".join(
        f"{{ topic: {_js(f'{site}/_edge/{edge_id}/heartbeat')}, qos: 0, retain: false, payload: p }}" for site in sites
    )
    broker_nodes = _broker(tab, f"vmes-{edge_id}-edge", "EMQX (edge)", mqtt)
    mqtt_out = _mqtt_out(tab, broker_nodes[-1]["id"], 60)
    inject_id = node_id(tab, "heartbeat-inject")
    fn_id = node_id(tab, "heartbeat-fn")
    return [
        {
            "id": tab,
            "type": "tab",
            "label": f"MES · Edge {edge_id}",
            "disabled": False,
            "info": "Otomatik üretildi: edge canlılık sinyali (heartbeat).",
            "env": [],
        },
        *broker_nodes,
        mqtt_out,
        {
            "id": inject_id,
            "type": "inject",
            "z": tab,
            "name": f"her {HEARTBEAT_SECONDS} sn",
            "props": [],
            "repeat": str(HEARTBEAT_SECONDS),
            "crontab": "",
            "once": True,
            "onceDelay": "1",
            "topic": "",
            "x": 160,
            "y": 60,
            "wires": [[fn_id]],
        },
        {
            "id": fn_id,
            "type": "function",
            "z": tab,
            "name": "heartbeat",
            "func": (
                "// Otomatik üretildi. Edge'in makinesi olan her fabrika için bir mesaj.\n"
                f"const p = {{ v: {PAYLOAD_VERSION}, edge_id: {_js(edge_id)}, ts: new Date().toISOString() }};\n"
                f"return [[{messages}]];\n"
            ),
            "outputs": 1,
            "timeout": 0,
            "noerr": 0,
            "initialize": "",
            "finalize": "",
            "libs": [],
            "x": 520,
            "y": 60,
            "wires": [[mqtt_out["id"]]],
        },
    ]


def build_managed_flows(lines: list[LineSpec], edge_id: str, mqtt: MqttOptions = MqttOptions(),
                        meters: list[MeterSpec] | None = None) -> list[dict]:
    """Belirli bir edge'in yönettiği tüm sekmeler ve düğümler (yalnızca makinesi olan hatlar)."""
    nodes = build_edge_flow(edge_id, edge_sites(lines, edge_id), mqtt)
    for line in sorted(lines, key=lambda l: l.id):
        if any(m.edge == edge_id for m in line.machines):
            nodes.extend(build_line_flow(line, edge_id, mqtt))
    mine = [m for m in meters or [] if m.edge == edge_id]
    for site_id in sorted({m.site_id for m in mine}):
        nodes.extend(build_energy_flow([m for m in mine if m.site_id == site_id], edge_id, mqtt))
    return nodes


def _tab_of(node: dict) -> str:
    return node["id"] if node.get("type") == "tab" else node.get("z", "")


def merge_into_existing(existing: list[dict], managed: list[dict]) -> list[dict]:
    """Mevcut akıştan yönetilen öğeleri çıkarıp yenilerini ekler; kullanıcının sekmelerine dokunmaz.

    İçeriği değişmeyen yönetilen sekmeler için Node-RED'in mevcut düğümleri aynen geri gönderilir.
    Yeni düğümler credentials içerdiğinden, aynı değerlerle bile gönderilse Node-RED onları
    "değişmiş" sayar ve o sekmenin MQTT bağlantısını yeniden kurar.
    """
    unchanged = set(diff_managed(existing, managed).unchanged_tabs)
    kept = [n for n in existing if not is_managed(n) or _tab_of(n) in unchanged]
    return kept + [n for n in managed if _tab_of(n) not in unchanged]


@dataclass(frozen=True)
class FlowDiff:
    added_tabs: list[str]
    removed_tabs: list[str]
    changed_tabs: list[str]
    unchanged_tabs: list[str]

    @property
    def has_changes(self) -> bool:
        return bool(self.added_tabs or self.removed_tabs or self.changed_tabs)

    def as_dict(self) -> dict:
        return {
            "added": self.added_tabs,
            "removed": self.removed_tabs,
            "changed": self.changed_tabs,
            "unchanged": self.unchanged_tabs,
        }


def _normalize_for_compare(node: dict) -> dict:
    # Node-RED GET /flows credentials döndürmez; karşılaştırmada yok sayılır.
    return {k: v for k, v in node.items() if k != "credentials"}


def diff_managed(existing: list[dict], managed: list[dict]) -> FlowDiff:
    def by_tab(nodes: list[dict]) -> dict[str, list[dict]]:
        tabs: dict[str, list[dict]] = {}
        for n in nodes:
            if not is_managed(n):
                continue
            tabs.setdefault(_tab_of(n), []).append(_normalize_for_compare(n))
        return {t: sorted(ns, key=lambda n: n["id"]) for t, ns in tabs.items()}

    old, new = by_tab(existing), by_tab(managed)
    return FlowDiff(
        added_tabs=sorted(set(new) - set(old)),
        removed_tabs=sorted(set(old) - set(new)),
        changed_tabs=sorted(t for t in set(new) & set(old) if old[t] != new[t]),
        unchanged_tabs=sorted(t for t in set(new) & set(old) if old[t] == new[t]),
    )
