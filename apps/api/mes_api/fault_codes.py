"""PLC arıza kodu / alarm listesi: dosyadan okuma ve mevcut listeyle birleştirme (ARCHITECTURE §14.2).

Saf mantık; veritabanına dokunmaz. Kaynaklar:
- WinCC "HMI alarms → Discrete alarms" dışa aktarımı (ID, Alarm text [dil], Class, Trigger tag, Trigger bit …)
- V-MES'in kendi Excel çıktısı (Kod, Metin, Grup, Bit adresi, Duruş nedeni, Duruşa sayılır) — düzenlenip geri yüklenir
- Aynı sütunlarla CSV veya yapıştırılmış metin

Tetik tag'i + bit, makinenin aynı adlı "alarm_bits" tag'inin adresiyle mutlak bit adresine çevrilir.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from mes_api.plc import AddressError, parse_s7_address, word_bit_to_byte_bit
from mes_api.plc_import import _translit, suggest_name

MAX_CODES = 5000
TEXT_MAX = 400
GROUP_MAX = 64
INT_MIN, INT_MAX = -(2**31), 2**31 - 1

# Başlık eşleme: normalize edilmiş başlık (küçük harf, Türkçe karakterler sadeleştirilmiş, yalnızca harf/rakam/boşluk)
_HEADERS: dict[str, tuple[str, ...]] = {
    "code": ("id", "kod", "code", "alarm id", "alarm no", "alarm number", "number", "no", "ariza kodu"),
    "group": ("grup", "class", "alarm class", "sinif", "group"),   # WinCC: "Class" dolu, "Group" çoğu zaman boş
    "trigger_tag": ("trigger tag", "tetik tag", "tetik tagi"),
    "trigger_bit": ("trigger bit", "tetik biti", "tetik bit"),
    "bit_address": ("bit adresi", "bit address", "adres", "address"),
    "reason": ("durus nedeni", "neden", "reason", "downtime reason"),
    "counts_as_stop": ("durusa sayilir", "counts as stop", "durus sayilir"),
}
_TEXT_PREFIXES = ("alarm text", "metin", "text", "aciklama", "alarm metni", "message", "mesaj")
_NO_VALUE = {"", "<no value>", "<kein wert>", "none", "null"}
_FIELD_REF_RE = re.compile(r"\[?\s*<field\b[^>]*/>\s*\]?", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(r"^[A-Za-z0-9_]+\[\d+\]:?$")      # WinCC'nin boş yer tutucusu: "ST05[025]:"
_TRUE = {"evet", "e", "1", "true", "yes", "y", "x", "ja", "doğru", "dogru"}
_FALSE = {"hayır", "hayir", "h", "0", "false", "no", "n", "nein", "yanlış", "yanlis", "-"}


def _norm_header(v: object) -> str:
    s = _translit(str(v or "")).lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\[\]\- ]+", " ", s)).strip()


def _cell(v: object) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return None if s.lower() in _NO_VALUE else s


def clean_text(v: object) -> str | None:
    """WinCC metnini sadeleştirir: canlı değer alanları atılır; boş veya yer tutucu ise None."""
    s = _cell(v)
    if s is None:
        return None
    s = re.sub(r"\s+", " ", _FIELD_REF_RE.sub(" ", s)).strip()
    if not s or _PLACEHOLDER_RE.match(s):
        return None
    return s[:TEXT_MAX]


def _int(v: object) -> int | None:
    s = _cell(v)
    if s is None:
        return None
    try:
        f = float(s.replace(",", "."))
    except ValueError:
        return None
    return int(f) if f.is_integer() else None


def _bool(v: object) -> bool | None:
    s = _cell(v)
    if s is None:
        return None
    s = s.lower()
    return True if s in _TRUE else False if s in _FALSE else None


def _alias_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", suggest_name(name))


@dataclass
class Columns:
    code: int
    text: int | None = None
    group: int | None = None
    trigger_tag: int | None = None
    trigger_bit: int | None = None
    bit_address: int | None = None
    reason: int | None = None
    counts_as_stop: int | None = None


def find_columns(rows: list[list[object]]) -> tuple[int, Columns] | None:
    """İlk 20 satırda kod + metin (veya kod + tetik) sütunları olan başlık satırını bulur."""
    for i, row in enumerate(rows[:20]):
        heads = [_norm_header(v) for v in row]
        found: dict[str, int] = {}
        for key, aliases in _HEADERS.items():
            for alias in aliases:          # takma adların sırası önceliktir (ör. grup: Class, Group'tan önce)
                idx = next((j for j, h in enumerate(heads) if h == alias), None)
                if idx is not None:
                    found[key] = idx
                    break
        texts = [j for j, h in enumerate(heads) if h.startswith(_TEXT_PREFIXES)]
        text = next((j for j in texts if "tr-tr" in heads[j] or "[tr" in heads[j]), texts[0] if texts else None)
        if "code" in found and (text is not None or "trigger_tag" in found or "bit_address" in found):
            return i, Columns(text=text, **found)
    return None


@dataclass
class ImportedCode:
    code: int
    plc_text: str | None
    plc_group: str | None
    bit_address: str | None
    reason_id: int | None
    counts_as_stop: bool | None   # None = dosyada belirtilmemiş
    has_reason: bool               # dosyada neden hücresi dolu mu (boş = mevcut neden korunur)
    line: int


@dataclass
class ParseResult:
    rows: list[ImportedCode] = field(default_factory=list)
    skipped: int = 0
    warnings: list[str] = field(default_factory=list)
    unresolved_tags: dict[str, int] = field(default_factory=dict)


def parse_code_rows(rows: list[list[object]], alarm_tags: dict[str, tuple[int, int, int]],
                    reasons: dict[str, int]) -> ParseResult:
    """Satırlardan kod listesi.

    alarm_tags: makinenin alarm_bits tag'leri, ad → (DB, başlangıç baytı, word sayısı)
    reasons: duruş nedeni kodu/adı (küçük harf) → id
    """
    out = ParseResult()
    header = find_columns(rows)
    if header is None:
        out.warnings.append("Başlık satırı bulunamadı: en az kod (ID/Kod) ve metin (Alarm text/Metin) sütunları gerekli")
        return out
    hi, cols = header
    tags = {_alias_key(name): v for name, v in alarm_tags.items()}
    bad_reasons: dict[str, int] = {}
    bad_codes = 0

    def get(row: list[object], idx: int | None) -> object:
        return row[idx] if idx is not None and idx < len(row) else None

    for n, row in enumerate(rows[hi + 1:], start=hi + 2):
        if not any(_cell(v) for v in row):
            continue
        code = _int(get(row, cols.code))
        if code is None or code == 0 or not INT_MIN <= code <= INT_MAX:
            bad_codes += 1
            continue
        text = clean_text(get(row, cols.text))
        reason_cell = _cell(get(row, cols.reason))
        reason_id = None
        if reason_cell:
            reason_id = reasons.get(reason_cell.lower())
            if reason_id is None:
                bad_reasons[reason_cell] = bad_reasons.get(reason_cell, 0) + 1
        if text is None and reason_id is None:
            out.skipped += 1      # metni olmayan yer tutucu satır (WinCC listesinde çoğunluk)
            continue

        bit_address = None
        if (raw := _cell(get(row, cols.bit_address))) is not None:
            try:
                a = parse_s7_address(raw)
                if a.type == "X":
                    bit_address = a.format()
                else:
                    out.warnings.append(f"{n}. satır: bit adresi X tipinde olmalı (ör. DB10,X0.0): {raw}")
            except AddressError as e:
                out.warnings.append(f"{n}. satır: {e}")
        elif (tag := _cell(get(row, cols.trigger_tag))) is not None:
            bit = _int(get(row, cols.trigger_bit))
            target = tags.get(_alias_key(tag))
            if target is None or bit is None:
                out.unresolved_tags[tag] = out.unresolved_tags.get(tag, 0) + 1
            else:
                db, start, words = target
                if not 0 <= bit < words * 16:
                    out.warnings.append(f"{n}. satır: {tag} tag'i {words} word; {bit}. bit bu aralıkta değil")
                else:
                    pos = word_bit_to_byte_bit(start, bit)
                    bit_address = f"DB{db},X{pos // 8}.{pos % 8}"

        group = _cell(get(row, cols.group))
        out.rows.append(ImportedCode(
            code=code, plc_text=text, plc_group=group[:GROUP_MAX] if group else None, bit_address=bit_address,
            reason_id=reason_id, counts_as_stop=_bool(get(row, cols.counts_as_stop)), has_reason=reason_id is not None, line=n,
        ))

    if bad_codes:
        out.warnings.append(f"{bad_codes} satırda kod sayı değil veya 0; atlandı")
    for name, cnt in sorted(bad_reasons.items()):
        out.warnings.append(f'"{name}" adında duruş nedeni yok ({cnt} satır); bu satırların nedeni boş bırakıldı')
    for tag, cnt in sorted(out.unresolved_tags.items()):
        out.warnings.append(
            f'Tetik tag\'i "{tag}" makinede "alarm_bits" tag\'i olarak tanımlı değil ({cnt} alarm): metinler alındı, '
            f'bit adresi boş. Tag\'i ekleyip dosyayı yeniden yükleyin.')
    return out


def merge(existing: list[dict], parsed: ParseResult) -> dict:
    """Dosyadaki kodları mevcut listeyle birleştirir.

    - Yeni kod eklenir (neden dosyadan, duruşa sayılır varsayılan evet).
    - Mevcut kodun metni/grubu/bit adresi dosyada doluysa güncellenir; nedeni yalnızca dosyada neden doluysa,
      "duruşa sayılır" yalnızca dosyada belirtilmişse değişir.
    - Dosyada olmayan mevcut kodlar korunur.
    Dönüş: {"codes": [...], "summary": {...}, "warnings": [...]}
    """
    by_code = {int(c["code"]): dict(c) for c in existing}
    warnings = list(parsed.warnings)
    added = updated = unchanged = 0
    seen: dict[int, int] = {}
    for r in parsed.rows:
        if r.code in seen:
            warnings.append(f"Kod {r.code} dosyada birden fazla kez var ({seen[r.code]}. ve {r.line}. satır); sonuncusu alındı")
        seen[r.code] = r.line
        cur = by_code.get(r.code)
        if cur is None:
            by_code[r.code] = {"code": r.code, "plc_text": r.plc_text, "plc_group": r.plc_group, "bit_address": r.bit_address,
                               "reason_id": r.reason_id, "counts_as_stop": True if r.counts_as_stop is None else r.counts_as_stop}
            added += 1
            continue
        new = dict(cur)
        for key, val in (("plc_text", r.plc_text), ("plc_group", r.plc_group), ("bit_address", r.bit_address)):
            if val is not None:
                new[key] = val
        if r.has_reason:
            new["reason_id"] = r.reason_id
        if r.counts_as_stop is not None:
            new["counts_as_stop"] = r.counts_as_stop
        if new != cur:
            updated += 1
            by_code[r.code] = new
        else:
            unchanged += 1

    # Bir bit tek bir koda ait olabilir: çakışmada dosyadan gelen değil, önce gelen (küçük kod) korunur
    codes = sorted(by_code.values(), key=lambda c: c["code"])
    owner: dict[str, int] = {}
    for c in codes:
        a = c.get("bit_address")
        if not a:
            continue
        if a in owner:
            warnings.append(f"{a} adresi hem {owner[a]} hem {c['code']} koduna atanmış; {c['code']} kodunun bit adresi boşaltıldı")
            c["bit_address"] = None
        else:
            owner[a] = c["code"]
    if len(codes) > MAX_CODES:
        warnings.append(f"Liste {MAX_CODES} koddan uzun olamaz ({len(codes)})")
    return {
        "codes": codes,
        "summary": {"added": added, "updated": updated, "unchanged": unchanged, "skipped": parsed.skipped,
                    "total": len(codes), "without_bit": sum(1 for c in codes if not c.get("bit_address"))},
        "warnings": warnings,
        "unresolved_tags": parsed.unresolved_tags,
    }
