"""TIA Portal DB tablosundan (Excel dışa aktarımı, DB editöründen kopyala-yapıştır veya yazdırılmış PDF) tag adayları çıkarır.

Sütun düzeni dosyadan dosyaya değiştiği için sütunlar başlık adına değil İÇERİĞE göre tanınır:
    ofset   : "892.1" biçimi (optimize edilmemiş DB'de TIA'nın gösterdiği bayt.bit)
    tip     : TIA veri tipi (Bool, Int, UInt, DInt, Real, Struct, Array[..] of ..., String ...)
    ad      : satırdaki diğer ilk metin
Struct satırları (ör. "MakinaIstasyonData[2]") ardından gelen alanlara ad öneki olur.
Tipi boş bırakılmış ve bit ofseti 0'dan farklı satırlar Bool kabul edilir (ve işaretlenir).

Çıktı yalnızca ÖNERİDİR: kullanıcı satırları seçer, ad ve rol atar; asıl doğrulama mes_api.plc ile yapılır.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import asdict, dataclass

from mes_api.plc import MAX_ARRAY_LENGTH

MAX_ROWS = 5000
MAX_BYTES = 2 * 1024 * 1024

# TIA tipi → node-red-contrib-s7 tipi (None = desteklenmiyor, nedeniyle)
_TYPE_MAP: dict[str, str | None] = {
    "bool": "X",
    "byte": "BYTE", "usint": "BYTE",
    "int": "INT",
    "word": "WORD", "uint": "WORD",
    "dint": "DINT",
    "dword": "DWORD", "udint": "DWORD",
    "real": "REAL",
    "lreal": "LREAL",   # akışta 8 baytlık dizi olarak okunup çözülür (flows/generator.py)
}
_UNSUPPORTED: dict[str, str] = {
    "sint": "8 bit işaretli tamsayı desteklenmiyor",
    "lint": "64 bit tamsayı desteklenmiyor", "ulint": "64 bit tamsayı desteklenmiyor", "lword": "64 bit desteklenmiyor",
    "char": "metin desteklenmiyor", "wchar": "metin desteklenmiyor",
    "time": "Time desteklenmiyor", "date": "Date desteklenmiyor", "tod": "Time_Of_Day desteklenmiyor",
    "time_of_day": "Time_Of_Day desteklenmiyor", "dtl": "DTL desteklenmiyor", "date_and_time": "Date_And_Time desteklenmiyor",
    "s5time": "S5Time desteklenmiyor",
}
_OFFSET_RE = re.compile(r"^(\d{1,5})\.([0-7])$")
_DB_RE = re.compile(r"^%?db\s*(\d{1,5})(?:\b|\.|$)", re.IGNORECASE)
_ARRAY_RE = re.compile(r"^array\s*\[.*\]\s*of\s+(.+)$", re.IGNORECASE)
_ARRAY_BOUNDS_RE = re.compile(r"^array\s*\[\s*(-?\d+)\s*\.\.\s*(-?\d+)\s*\]", re.IGNORECASE)
_STRING_RE = re.compile(r"^w?string(\s*\[\d+\])?$", re.IGNORECASE)
_HEADER_WORDS = {"static", "input", "output", "inout", "temp", "constant", "name", "ad", "data type", "datatype", "offset", "ofset", "type"}


@dataclass
class ImportRow:
    line: int                  # kaynak satır numarası (1'den)
    path: str                  # TIA yolu, ör. MakinaIstasyonData[2].girisSensoru
    name: str                  # önerilen tag adı
    tia_type: str | None
    offset: str
    address: str | None        # ör. DB200,X902.0 (desteklenmiyorsa None)
    supported: bool
    note: str | None = None
    suggested_role: str = "process"
    suggested_station: int | None = None   # dizi elemanındaki koşu biti → istasyon numarası


def _translit(text: str) -> str:
    text = text.replace("ı", "i").replace("İ", "I")
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def suggest_name(path: str) -> str:
    """'MakinaIstasyonData[2].girisSensoru' → 'makina_istasyon_data_2_giris_sensoru' (tag adı kuralına uygun)."""
    s = _translit(path)
    s = re.sub(r"\[(\d+)\]", r"_\1", s)
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower()
    if not s or not s[0].isalpha():
        s = "t_" + s
    return s[:64].rstrip("_")


# Sayaç rollerine uygun tipler (plc.py _ROLE_TYPES ile aynı); LReal sayaçlar sahada yaygın
_COUNTER_TYPES = ("WORD", "DWORD", "DINT", "LREAL")


def _suggest_role(name: str, s7_type: str | None) -> str:
    n = name.lower()
    # Hurda önce: "HurdaAdet" hem "hurda" hem "adet" içerir
    if s7_type in _COUNTER_TYPES and re.search(r"hurda|fire|scrap|reject|(^|[_.])nok([_.]|$)|red_?adet|ret_?adet", n):
        return "scrap_count_candidate"
    if s7_type in _COUNTER_TYPES and re.search(r"sayac|sayici|counter|count|adet|toplam", n):
        return "total_count_candidate"
    if s7_type == "X" and re.search(r"kosu|calis|run|auto|otomatik", n):
        return "running_candidate"
    if s7_type in ("BYTE", "INT", "WORD", "DINT") and re.search(r"ariza|hata|fault|alarm|error|err_?code", n):
        return "fault_code_candidate"
    return "process"


def _suggest_station(path: str, role: str) -> int | None:
    """'MakinaIstasyonData[3].kosuBiti' → 3 (yalnızca koşu/çalışıyor biti adaylarında)."""
    if role != "running_candidate":
        return None
    m = re.search(r"\[(\d+)\]\.[^.\[\]]+$", path)
    return int(m.group(1)) if m and 1 <= int(m.group(1)) <= 99 else None


def _classify(cells: list[str]) -> tuple[str | None, str | None, str | None]:
    """(ad, tip, ofset) — içerik bazlı."""
    offset = next((c for c in cells if _OFFSET_RE.match(c)), None)
    type_cell = None
    for c in cells:
        lc = c.lower()
        if lc in _TYPE_MAP or lc in _UNSUPPORTED or lc == "struct" or _ARRAY_RE.match(c) or _STRING_RE.match(c):
            type_cell = c
            break
    name = next((c for c in cells if c not in (offset, type_cell) and not _DB_RE.match(c) and c.lower() not in _HEADER_WORDS
                 and not re.match(r"^[\d.,\-+eE]+$", c) and c.lower() not in ("true", "false")), None)
    return name, type_cell, offset


def _entries_from_rows(rows: list[list[object]]) -> tuple[list[tuple[int, str, str | None, str]], int | None]:
    """Tablo satırları (Excel/CSV/yapıştırma) → (satır no, TIA yolu, tip, ofset) + dosyada bulunan DB numarası."""
    detected_db = None
    entries: list[tuple[int, str, str | None, str]] = []
    prefix: str | None = None
    for i, raw in enumerate(rows[:MAX_ROWS], start=1):
        cells = [str(c).strip() for c in raw if c is not None and str(c).strip() != ""]
        if not cells:
            continue
        if detected_db is None:
            m = next((_DB_RE.match(c) for c in cells if _DB_RE.match(c)), None)
            if m:
                detected_db = int(m.group(1))
        name, tia_type, offset = _classify(cells)
        if not name or not offset:
            continue   # başlık / boş / açıklama satırı
        if (tia_type or "").lower() == "struct":
            prefix = name
            continue
        path = f"{prefix}.{name}" if prefix and not name.startswith(prefix) and not _ARRAY_RE.match(tia_type or "") else name
        entries.append((i, path, tia_type, offset))
    return entries, detected_db


def _word_array_row(line: int, path: str, tia_type: str, offset: str, db: int | None) -> ImportRow:
    """Tek boyutlu Word/Int dizisi → alarm bitleri tag'i (DB10,WORD0.32). Alarm dizileri genelde böyle tutulur."""
    bounds = _ARRAY_BOUNDS_RE.match(tia_type)
    off = _OFFSET_RE.match(offset)
    if not bounds or "," in tia_type.split("]")[0] or not off:
        return ImportRow(line, path, suggest_name(path), tia_type, offset, None, False,
                         "Dizi sınırları okunamadı (çok boyutlu veya sabitli dizi); elemanları ayrı satırlar olarak dışa aktarın")
    count = int(bounds.group(2)) - int(bounds.group(1)) + 1
    byte, bit = (int(x) for x in off.groups())
    if count < 1 or count > MAX_ARRAY_LENGTH or bit != 0:
        return ImportRow(line, path, suggest_name(path), tia_type, offset, None, False,
                         f"Dizi en fazla {MAX_ARRAY_LENGTH} elemanlı olabilir")
    s7 = "INT" if _ARRAY_RE.match(tia_type).group(1).strip().lower() == "int" else "WORD"  # type: ignore[union-attr]
    address = None if db is None else f"DB{db},{s7}{byte}" + (f".{count}" if count > 1 else "")
    return ImportRow(line, path, suggest_name(path), tia_type, offset, address, address is not None,
                     None if db else "DB numarası bulunamadı — içe aktarma ekranında girin", "alarm_bits_candidate")


def parse_rows(rows: list[list[object]], db_number: int | None = None) -> dict:
    entries, detected_db = _entries_from_rows(rows)
    warnings = [f"İlk {MAX_ROWS} satır işlendi"] if len(rows) > MAX_ROWS else []
    return parse_entries(entries, db_number, detected_db, warnings)


def parse_entries(entries: list[tuple[int, str, str | None, str]], db_number: int | None, detected_db: int | None,
                  warnings: list[str] | None = None) -> dict:
    """(satır no, TIA yolu, TIA tipi, ofset) listesinden tag önerileri. Struct satırları burada beklenmez."""
    warnings = list(warnings or [])
    out: list[ImportRow] = []
    for i, path, tia_type, offset in entries:
        lt = (tia_type or "").lower()
        if _ARRAY_RE.match(tia_type or ""):
            elem = _ARRAY_RE.match(tia_type or "").group(1).strip().lower()  # type: ignore[union-attr]
            if elem == "struct":
                continue   # elemanları ayrı Struct satırları olarak gelir
            if elem in ("word", "int", "uint"):
                out.append(_word_array_row(i, path, tia_type or "", offset, db_number or detected_db))
                continue
            out.append(ImportRow(i, path, suggest_name(path), tia_type, offset, None, False,
                                 "Dizi: elemanları ayrı satırlar olarak dışa aktarın"))
            continue

        byte, bit = (int(x) for x in _OFFSET_RE.match(offset).groups())  # type: ignore[union-attr]
        note = None
        if not tia_type:
            if bit != 0:
                tia_type, lt, note = "Bool", "bool", "Tip boş; bit ofsetinden Bool varsayıldı — doğrulayın"
            else:
                out.append(ImportRow(i, path, suggest_name(path), None, offset, None, False, "Tip boş; TIA'dan veri tipini kontrol edin"))
                continue

        if _STRING_RE.match(tia_type):
            out.append(ImportRow(i, path, suggest_name(path), tia_type, offset, None, False, "Metin (String) şimdilik okunmuyor"))
            continue
        s7 = _TYPE_MAP.get(lt)
        if s7 is None:
            out.append(ImportRow(i, path, suggest_name(path), tia_type, offset, None, False, _UNSUPPORTED.get(lt, f"Bilinmeyen tip: {tia_type}")))
            continue
        if s7 != "X" and bit != 0:
            out.append(ImportRow(i, path, suggest_name(path), tia_type, offset, None, False, "Bool dışındaki tipte bit ofseti 0 olmalı"))
            continue

        db = db_number or detected_db
        address = None if db is None else (f"DB{db},X{byte}.{bit}" if s7 == "X" else f"DB{db},{s7}{byte}")
        role = _suggest_role(path, s7)
        out.append(ImportRow(i, path, suggest_name(path), tia_type, offset, address, address is not None,
                             note or (None if db else "DB numarası bulunamadı — içe aktarma ekranında girin"),
                             role, _suggest_station(path, role)))

    if not (db_number or detected_db):
        warnings.append("DB numarası dosyada bulunamadı; elle girin")
    names = [r.name for r in out]
    for dup in sorted({n for n in names if names.count(n) > 1}):
        warnings.append(f'"{dup}" adı birden fazla satırda öneriliyor; içe aktarmadan önce yeniden adlandırın')
    if not out:
        warnings.append("Ofseti olan satır bulunamadı. DB optimize edilmiş olabilir (ofset sütunu yok) veya biçim tanınmadı.")
    return {"db_number": db_number or detected_db, "rows": [asdict(r) for r in out], "warnings": warnings}


def read_xlsx(data: bytes) -> list[list[object]]:
    from openpyxl import load_workbook   # defusedxml kuruluysa openpyxl onu kullanır (XML saldırılarına karşı)

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        rows: list[list[object]] = []
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                rows.append(list(row))
                if len(rows) > MAX_ROWS:
                    return rows
        return rows
    finally:
        wb.close()


def read_text(text: str) -> list[list[object]]:
    """TIA DB editöründen kopyalanan (sekmeyle ayrılmış) veya CSV (; veya ,) metin."""
    sample = text[:2000]
    delim = "\t" if "\t" in sample else ";" if sample.count(";") >= sample.count(",") else ","
    return [list(r) for r in csv.reader(io.StringIO(text), delimiter=delim)][: MAX_ROWS + 1]


# --- TIA Portal "Print → PDF" çıktısı -------------------------------------------------------------------------------
# TIA, DB'yi CSV/Excel olarak dışa aktaramıyor ama yazdırıp PDF'e kaydedebiliyor. pypdf'in "layout" çıkarımı sayfadaki
# yatay konumları korur: sütunlar başlık satırındaki "Name / Data type / Offset / Start value" konumlarından, struct
# hiyerarşisi ad sütunundaki girintiden çıkarılır.

MAX_PDF_PAGES = 200
# Başlık etiketleri TIA arayüz diline göre değişir (İngilizce, Almanca)
_PDF_LABELS = [
    {"name": "Name", "type": "Data type", "offset": "Offset", "start": "Start value"},
    {"name": "Name", "type": "Datentyp", "offset": "Offset", "start": "Startwert"},
]
_PDF_TITLE_DB_RE = re.compile(r"\[DB\s?(\d{1,5})\]")
_PDF_SECTIONS = {"static", "input", "output", "inout", "temp", "constant", "return"}
_COLUMN_SLACK = 3                                  # PDF→metin dönüşümünde sütun başı birkaç karakter sola kayabilir
_SEGMENT_RE = re.compile(r"\S+(?: \S+)*")          # tek boşlukla ayrılmış kelimeler aynı hücredir
_TRAILING_OFFSET_RE = re.compile(r"^(.*\S)\s+(\d{1,5}\.[0-7])$")


def _pdf_columns(line: str) -> tuple[dict[str, int] | None, bool]:
    """Başlık satırıysa (sütun konumları, True); ofset sütunu olmayan başlıksa (None, True); değilse (None, False)."""
    for labels in _PDF_LABELS:
        m = re.match(rf"^\s*{labels['name']}\s{{2,}}{labels['type']}\b", line)
        if not m:
            continue
        found = {k: line.find(v, m.start()) for k, v in labels.items()}
        if found["offset"] < 0:
            return None, True
        return {k: v for k, v in found.items() if v >= 0}, True
    return None, False


def _pdf_cells(line: str, cols: dict[str, int]) -> tuple[str, int, str, str] | None:
    """Bir tablo satırı → (ad, ad girintisi, tip, ofset).

    TIA hücre metnini sütunun sol kenarından başlatır: hücre, başlığı hücrenin başlangıcından (küçük kayma payıyla)
    önce başlayan en sağdaki sütuna aittir. Ad sütunundaki girinti struct derinliğini verir.
    """
    order = sorted(cols.items(), key=lambda kv: kv[1])
    cells: dict[str, str] = {}
    indent = None
    for m in _SEGMENT_RE.finditer(line):
        col = order[0][0]
        for c, pos in order:
            if pos <= m.start() + _COLUMN_SLACK:
                col = c
        if col == "name" and indent is None:
            indent = m.start()
        cells[col] = f'{cells[col]} {m.group(0)}' if col in cells else m.group(0)
    name, typ, off = cells.get("name"), cells.get("type", ""), cells.get("offset", "")
    if not off and (m2 := _TRAILING_OFFSET_RE.match(typ)):   # uzun tip ("Array[0..10] of Struct") ofsete dayanmış
        typ, off = m2.group(1), m2.group(2)
    if not name or indent is None:
        return None
    return name, indent, typ, off


def pdf_pages(data: bytes) -> list[str]:
    """PDF sayfalarının yerleşimi korunmuş metni (en fazla MAX_PDF_PAGES + 1 sayfa; fazlası uyarı için)."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    return [p.extract_text(extraction_mode="layout") for p in reader.pages[: MAX_PDF_PAGES + 1]]


def parse_pdf_layout(pages: list[str]) -> tuple[list[tuple[int, str, str | None, str]], int | None, list[str]]:
    """TIA'dan yazdırılmış DB'nin sayfa metinleri → (satır no, TIA yolu, tip, ofset) listesi, DB numarası, uyarılar."""
    warnings: list[str] = []
    if len(pages) > MAX_PDF_PAGES:
        warnings.append(f"İlk {MAX_PDF_PAGES} sayfa işlendi")
    db: int | None = None
    other_dbs: set[int] = set()
    entries: list[tuple[int, str, str | None, str]] = []
    stack: list[tuple[int, str]] = []          # (girinti, yol) — açık struct/dizi/UDT satırları
    cols: dict[str, int] | None = None
    headers = optimized = 0
    line_no = 0
    stop = False
    for page in pages[:MAX_PDF_PAGES]:
        cols = None                             # her sayfada başlık yeniden basılır; konumlar sayfaya göre okunur
        for line in page.splitlines():
            line_no += 1
            if m := _PDF_TITLE_DB_RE.search(line):
                n = int(m.group(1))
                if db is None:
                    db = n
                elif n != db:
                    other_dbs.add(n)
                    stop = True
                    break
            found, is_header = _pdf_columns(line)
            if is_header:
                cols = found
                headers += 1
                optimized += found is None
                continue
            if cols is None or not line.strip():
                continue
            parsed = _pdf_cells(line, cols)
            if parsed is None:
                continue
            name, indent, typ, off = parsed
            if not off and not typ:
                if name.lower() in _PDF_SECTIONS:
                    stack = []
                continue                        # başlığın devamı, bölüm adı, açıklama satırı
            if not _OFFSET_RE.match(off):
                continue
            while stack and stack[-1][0] >= indent:
                stack.pop()
            parent = stack[-1][1] if stack else None
            if parent is None:
                path = name
            elif name.startswith(parent.rsplit(".", 1)[-1] + "["):    # dizi elemanı: Data → Data[1]
                path = f"{parent.rsplit('.', 1)[0]}.{name}" if "." in parent else name
            else:
                path = f"{parent}.{name}"
            lt = typ.lower()
            array = _ARRAY_RE.match(typ)
            if lt == "struct" or typ.startswith('"') or (array and array.group(1).strip().lower() == "struct"):
                stack.append((indent, path))    # alt satırları gelirse bu yolun altına yazılır
                if lt == "struct" or typ.startswith('"'):
                    continue
            elif array:
                stack.append((indent, path))
            entries.append((line_no, path, typ or None, off))
        if stop:
            break
    # Elemanları ayrıca listelenmiş temel tip dizisinin kendisini çıkar ("elemanları ayrı aktarın" notu yanıltıcı olur)
    paths = [e[1] for e in entries]
    entries = [e for e in entries if not (_ARRAY_RE.match(e[2] or "") and any(p.startswith(e[1] + "[") for p in paths))]
    if not headers:
        warnings.append("PDF'te DB tablosu başlığı (Name / Data type / Offset) bulunamadı. DB'yi TIA'da açıp "
                        "Print ile PDF'e kaydettiğinizden emin olun; arayüz dili İngilizce veya Almanca olmalı.")
    elif optimized == headers:
        warnings.append("PDF'teki tabloda Offset sütunu yok: DB optimize edilmiş. TIA'da DB → Properties → Attributes → "
                        "\"Optimized block access\" kapatılıp derlenmeli.")
    if other_dbs:
        warnings.append(f"PDF birden fazla DB içeriyor; yalnızca DB{db} okundu (diğerleri: "
                        + ", ".join(f"DB{n}" for n in sorted(other_dbs)) + "). Her DB'yi ayrı PDF olarak yazdırın.")
    return entries, db, warnings


def parse_pdf(data: bytes, db_number: int | None = None) -> dict:
    entries, detected_db, warnings = parse_pdf_layout(pdf_pages(data))
    return parse_entries(entries, db_number, detected_db, warnings)
