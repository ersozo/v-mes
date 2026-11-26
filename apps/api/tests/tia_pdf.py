"""Testler için küçük PDF üretici: TIA "Print → PDF" çıktısının satır yerleşimini (sabit genişlikli yazıyla) taklit eder."""


# WinAnsi'de olmayan Türkçe harfler boş kodlara glif adıyla eşlenir (ç, ö, ü WinAnsi'de var)
_TR = {"ı": "dotlessi", "İ": "Idotaccent", "ş": "scedilla", "Ş": "Scedilla", "ğ": "gbreve", "Ğ": "Gbreve"}
_TR_CODE = {ch: 0x80 + i for i, ch in enumerate(_TR)}


def _encode(text: str) -> bytes:
    raw = bytes(_TR_CODE[c] if c in _TR_CODE else c.encode("cp1252")[0] for c in text)
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def make_pdf(pages: list[list[str]]) -> bytes:
    """Basit PDF: her satır Courier 8pt, solda hizalı (TIA yazdırma çıktısının yerleşimini taklit eder)."""
    objs: list[bytes] = []

    def add(body: bytes) -> int:
        objs.append(body)
        return len(objs)

    diffs = " ".join(f"{_TR_CODE[c]} /{g}" for c, g in _TR.items()).encode()
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding << /Type /Encoding /BaseEncoding /WinAnsiEncoding /Differences [%s] >> >>" % diffs)
    page_ids = []
    pages_id_placeholder = len(objs) + 1 + 2 * len(pages)
    for lines in pages:
        parts = []
        for i, ln in enumerate(lines):
            esc = _encode(ln)
            parts.append(b"BT /F1 8 Tf 20 %d Td (%s) Tj ET" % (800 - 10 * i, esc))
        stream = b"\n".join(parts)
        c = add(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        page_ids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 842 842] /Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>" % (pages_id_placeholder, font, c)))
    pages_id = add(b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % p for p in page_ids), len(page_ids)))
    assert pages_id == pages_id_placeholder
    cat = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, cat, x)
    return bytes(out)
