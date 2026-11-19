#!/bin/sh
# Veritabanını KALICI olarak siler (boş veritabanıyla yeniden kurulum için; ör. aşama 8 geçişi, KURULUM-UBUNTU.md §8.1).
# Önce yedek alın (scripts/backup.sh). Silmeden önce veritabanı adının yazılması istenir.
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

# Veritabanına yazan servisleri durdur (bağlantılar kapansın)
docker compose stop api ingestion
docker compose exec -T mssql /opt/mssql-tools18/bin/sqlcmd -C -b -S localhost -U sa -P "$MSSQL_SA_PASSWORD" \
  -Q "IF DB_ID(N'$DB') IS NOT NULL BEGIN ALTER DATABASE [$DB] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE [$DB]; END"
echo "'$DB' silindi. Şimdi: mes run --rm db-migrate && mes up -d --build"
