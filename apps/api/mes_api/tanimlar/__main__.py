"""Sunucuda tanım dosyası işlemleri (giriş gerektirmez; veritabanı ayarları ortamdan okunur).

    python -m mes_api.tanimlar export [--out DOSYA]        # varsayılan: stdout
    python -m mes_api.tanimlar import DOSYA [--dry-run]

Çıkış kodu: 0 başarılı, 1 dosya hatalı, 2 kurulum boş değil.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from mes_api.db import connect
from mes_api.settings import DbSettings
from mes_api.tanimlar.export import dump, export_definitions
from mes_api.tanimlar.importer import blocking_message, import_definitions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m mes_api.tanimlar", description="V-MES tanım dosyası")
    sub = parser.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export", help="tanımları JSON olarak dışa aktar")
    ex.add_argument("--out", type=Path, help="dosya (varsayılan: standart çıktı)")
    im = sub.add_parser("import", help="tanım dosyasını boş kuruluma içe aktar")
    im.add_argument("file", type=Path)
    im.add_argument("--dry-run", action="store_true", help="yalnızca doğrula, yazma")
    args = parser.parse_args(argv)

    with connect(DbSettings.from_env()) as conn:
        if args.cmd == "export":
            text = dump(export_definitions(conn))
            if args.out:
                args.out.write_text(text, encoding="utf-8")
                print(f"yazıldı: {args.out}", file=sys.stderr)
            else:
                sys.stdout.write(text)
            return 0

        report = import_definitions(conn, args.file.read_bytes(), user_id=None, dry_run=args.dry_run)
    print(json.dumps(report.summary, ensure_ascii=False), file=sys.stderr)
    for e in report.errors:
        print(f"HATA: {e}", file=sys.stderr)
    if report.errors:
        return 1
    if report.blocking:
        print(f"HATA: {blocking_message(report.blocking)}", file=sys.stderr)
        return 2
    print("içe aktarıldı" if report.applied else "dosya geçerli (--dry-run: yazılmadı)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
