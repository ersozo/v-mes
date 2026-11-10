#!/bin/sh
# Kurulum öncesi internet erişimi kontrolü: DNS, TCP bağlantısı, HTTP cevabı ve TLS sertifikasını veren kurum.
# Sistemde hiçbir şeyi değiştirmez. Proxy varsa ortam değişkeniyle verin:
#   sh scripts/check-internet.sh
#   https_proxy=http://proxy.fabrika.local:8080 http_proxy=http://proxy.fabrika.local:8080 sh scripts/check-internet.sh
set -u
TIMEOUT="${TIMEOUT:-8}"
FAIL=0

# ad|adres — kurulumun ihtiyaç duyduğu hedefler
TARGETS='Ubuntu paketleri|http://archive.ubuntu.com/ubuntu/
Ubuntu security|http://security.ubuntu.com/ubuntu/
Docker paketleri|https://download.docker.com/linux/ubuntu/gpg
Docker Hub registry|https://registry-1.docker.io/v2/
Docker Hub auth|https://auth.docker.io/token
Docker Hub katmanlar|https://production.cloudflare.docker.com/
MCR (MS SQL)|https://mcr.microsoft.com/v2/
PyPI|https://pypi.org/simple/pip/
PyPI dosyalar|https://files.pythonhosted.org/
npm (pnpm, Node-RED)|https://registry.npmjs.org/
GitHub (kod)|https://github.com/'

echo "=== Proxy ayarları ==="
env | grep -i '_proxy=' || echo "ortamda yok"
grep -i proxy /etc/environment 2>/dev/null || echo "/etc/environment: yok"
grep -ri proxy /etc/apt/apt.conf /etc/apt/apt.conf.d/ 2>/dev/null || echo "apt: yok"
cat /etc/systemd/system/docker.service.d/*.conf 2>/dev/null | grep -i proxy || echo "docker: yok"

echo
echo "=== Saat ==="
echo "Senkron: $(timedatectl show -p NTPSynchronized --value 2>/dev/null)"
echo "NTP sunucusu: $(timedatectl show-timesync -p ServerName --value 2>/dev/null || echo '?')"

echo
echo "=== Erişim (zaman aşımı ${TIMEOUT} sn) ==="
printf '%-22s %-16s %s\n' "HEDEF" "IPv4" "SONUÇ"
while IFS='|' read -r name url; do
  host=$(echo "$url" | sed -E 's#^[a-z]+://([^/:]+).*#\1#')
  ip=$(getent ahostsv4 "$host" | awk 'NR==1{print $1}')
  out=$(curl -4 -sS -v -o /dev/null -m "$TIMEOUT" --connect-timeout "$TIMEOUT" \
    -w 'CODE=%{http_code} CONNECT=%{time_connect}\n' "$url" 2>&1)
  rc=$?
  code=$(echo "$out" | sed -n 's/^CODE=\([0-9]*\).*/\1/p')
  connect=$(echo "$out" | sed -n 's/.*CONNECT=\([0-9.]*\).*/\1/p')
  issuer=$(echo "$out" | sed -n 's/^\* *issuer: *//p' | head -1)
  err=$(echo "$out" | grep '^curl:' | tail -1)
  case "$rc" in
    0)
      if [ "$code" = "407" ]; then res="HATA: proxy kimlik doğrulaması istiyor (407)"
      else res="OK (HTTP $code)"; fi ;;
    5)  res="HATA: proxy adresi çözülemedi" ;;
    6)  res="HATA: DNS çözülemedi" ;;
    7)  res="HATA: bağlantı reddedildi" ;;
    28)
      if awk "BEGIN{exit !(${connect:-0} > 0)}"; then
        res="HATA: bağlandı ama cevap yok (araya giren cihaz; proxy gerekebilir)"
      else
        res="HATA: bağlantı zaman aşımı (firewall paketleri düşürüyor)"
      fi ;;
    35) res="HATA: TLS el sıkışması başarısız" ;;
    60) res="HATA: sertifika doğrulanamadı (SSL inspection? kurumsal CA gerekir)" ;;
    *)  res="HATA: ${err:-curl çıkış kodu $rc}" ;;
  esac
  case "$res" in OK*) ;; *) FAIL=1 ;; esac
  printf '%-22s %-16s %s\n' "$name" "${ip:--}" "$res"
  [ -n "$issuer" ] && printf '%-22s %-16s   sertifika: %s\n' "" "" "$issuer"
done <<EOF
$TARGETS
EOF

echo
if [ "$FAIL" = 0 ]; then
  echo "Tüm hedeflere erişim var. 'sertifika' satırlarında kurumun adı görünüyorsa SSL inspection vardır."
else
  echo "Erişilemeyen hedefler var. Sunucu IP'si: $(hostname -I | awk '{print $1}') — IT'ye bu listeyle iletin."
fi
exit "$FAIL"
