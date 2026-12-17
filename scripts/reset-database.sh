#!/bin/sh
# Veritabanını KALICI olarak siler (boş veritabanıyla yeniden kurulum için; KURULUM-UBUNTU.md §8.3).
# Önce yedek alın (scripts/backup.sh). Silmeden önce veritabanı adının yazılması istenir.
# Silmeden önce tanımlar ./tanimlar/ altına dışa aktarılır (içe aktarma: Yönetim → Tanım dosyası);
# dışa aktarma başarısız olursa silinmez (SKIP_EXPORT=1 ile atlanabilir).
# Ardından: mes run --rm db-migrate && mes up -d --build
set -eu
cd "$(dirname "$0")/.."
TARGET_DB="${DB:-}"
set -a; . ./.env; set +a
# Hedef veritabanı: DB=... ile seçilebilir (varsayılan .env içindeki MSSQL_DB)
DB="${TARGET_DB:-${MSSQL_DB:-MES_DB}}"

printf "'%s' veritabanı ve içindeki bütün veri kalıcı olarak silinecek.\nOnaylamak için veritabanının adını yazın: " "$DB"
read -r answer
if [ "$answer" != "$DB" ]; then
  echo "Vazgeçildi; hiçbir şey silinmedi."
  exit 1
fi

# Tanımları dışa aktar (API konteyneri .env'deki veritabanını okur)
if [ "${SKIP_EXPORT:-0}" != "1" ]; then
  if [ "$DB" != "${MSSQL_DB:-MES_DB}" ]; then
    echo "Not: '$DB' .env'deki veritabanı değil; tanımlar dışa aktarılmadı."
  else
    mkdir -p tanimlar
    OUT="tanimlar/vmes-tanimlar-${DB}-$(date +%Y%m%d-%H%M%S).json"
    if docker compose exec -T api python -m mes_api.tanimlar export > "$OUT.tmp"; then
      mv "$OUT.tmp" "$OUT"
      echo "Tanımlar dışa aktarıldı: $OUT"
    else
      rm -f "$OUT.tmp"
      echo "Tanımlar dışa aktarılamadı (api çalışıyor mu?); hiçbir şey silinmedi. Yine de silmek için: SKIP_EXPORT=1 $0" >&2
      exit 1
    fi
  fi
fi

# Veritabanına yazan servisleri durdur (bağlantılar kapansın)
docker compose stop api ingestion
docker compose exec -T mssql /opt/mssql-tools18/bin/sqlcmd -C -b -S localhost -U sa -P "$MSSQL_SA_PASSWORD" \
  -Q "IF DB_ID(N'$DB') IS NOT NULL BEGIN ALTER DATABASE [$DB] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE [$DB]; END"
echo "'$DB' silindi. Şimdi: mes run --rm db-migrate && mes up -d --build"
