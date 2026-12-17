# V-MES Kurulum Rehberi — Ubuntu Server sanal makine

Bu rehber V-MES'i kurumsal ağdaki bir **Ubuntu Server sanal makinede Docker ile** 7/24 çalışacak şekilde kurar. Genel bilgi ve komutlar için [README](../README.md), mimari için [ARCHITECTURE](../ARCHITECTURE.md), ilk makineyi tanımlamak için [YENI-MAKINE-EKLEME](YENI-MAKINE-EKLEME.md).

> Windows sanal makine üzerinde WSL2 ile kurulum gerekiyorsa: [KURULUM-WSL.md](KURULUM-WSL.md) (iç içe sanallaştırma gerektirir).

---

## İçindekiler

0. [Hazırlık: bilgi ve izin listesi](#0-hazırlık-bilgi-ve-izin-listesi)
1. [Sanal makine gereksinimleri](#1-sanal-makine-gereksinimleri)
2. [Ubuntu ilk ayarlar](#2-ubuntu-ilk-ayarlar)
3. [Docker Engine kurulumu](#3-docker-engine-kurulumu)
4. [Güvenlik duvarı](#4-güvenlik-duvarı)
5. [V-MES kurulumu](#5-v-mes-kurulumu)
6. [HUBBOX bağlantısı ve ilk makine](#6-hubbox-bağlantısı-ve-ilk-makine)
7. [Yedekleme](#7-yedekleme)
8. [Güncellemeler ve yeniden başlatma](#8-güncellemeler-ve-yeniden-başlatma)
9. [Kabul testi (kontrol listesi)](#9-kabul-testi)
10. [Sorun giderme](#10-sorun-giderme)

---

## 0. Hazırlık: bilgi ve izin listesi

Kuruluma başlamadan IT ile şunları netleştirin:

| # | Konu | Ayrıntı |
|---|---|---|
| 1 | Sanal makine | Ubuntu Server 24.04 LTS (bkz. §1) |
| 2 | Sabit IP | Sanal makinenin kurumsal ağdaki IP'si sabit olmalı (HUBBOX'lar MQTT'yi bu adrese gönderir). Bir DNS adı da (ör. `mes.fabrika.local`) önerilir |
| 3 | Gelen erişim → sanal makine | **TCP 443** ve 80 (arayüz; kullanıcılar/tabletler; 80 yalnızca 443'e yönlendirir), **TCP 8883** (HUBBOX'lardan MQTT, TLS), **TCP 22** (SSH; yalnızca yönetici ağından) |
| 4 | Giden erişim sanal makine → HUBBOX'lar | **TCP 1880, HTTPS** (Node-RED Admin API; akış dağıtımı) — her HUBBOX için. Firewall'da uygulama olarak SSL/TLS de izinli olmalı (yalnızca HTTP yetmez) |
| 5 | Kurulum sırasında internet | Docker imajları ve Ubuntu paketleri için (proxy varsa adresi) |
| 6 | Saat | Sanal makine ve **tüm HUBBOX'lar** kurumsal NTP sunucusuna senkron (NTP sunucusunun adresi) |
| 7 | Sertifika | `mes.fabrika.local` (ve/veya IP) için kurumsal CA'dan sunucu sertifikası; yoksa kendinden imzalı (bkz. §5.3) |
| 8 | Yedek hedefi | Günlük veritabanı yedeklerinin kopyalanacağı ağ paylaşımı (adres ve servis hesabı) |

> **MQTT yalnızca TLS (8883) ile.** Üretim katmanı (`docker-compose.prod.yml`) broker'ın şifresiz 1883 portunu dışarı açmaz; HUBBOX'lar 8883'e TLS ile bağlanır ve her HUBBOX'ta CA sertifikası bulunur (bkz. §6.1).

## 1. Sanal makine gereksinimleri

| Kaynak | Öneri | Not |
|---|---|---|
| vCPU | 4 | |
| RAM | 12 GB (16 GB rahat) | MS SQL ~2–4 GB; diğer servisler toplam ~2 GB |
| Disk | 150 GB SSD | Telemetri saklama süresine göre (varsayılan 180 gün) + yedekler |
| İşletim sistemi | Ubuntu Server 24.04 LTS | Masaüstü arayüzü gerekmez; kurulumda **OpenSSH server** seçilsin |

İç içe sanallaştırma **gerekmez**.

## 2. Ubuntu ilk ayarlar

SSH ile bağlanın (`ssh <kullanıcı>@<sunucu-ip>`). Tüm komutlar sunucuda.

### 2.1 Paketler

```bash
sudo apt-get update && sudo apt-get upgrade -y
sudo apt-get install -y ca-certificates curl git make cifs-utils
```

### 2.2 Disk: tüm alanı kullanın

Ubuntu Server kurulumu LVM ile varsayılan olarak diskin **yalnızca bir kısmını** (çoğunlukla 100 GB'a kadar) kök bölüme ayırır. Kontrol edip genişletin:

```bash
df -h /                       # kök bölümün boyutu
sudo vgs                      # "VFree" boş alan gösteriyorsa:
sudo lvextend -r -l +100%FREE /dev/ubuntu-vg/ubuntu-lv
df -h /                       # artık diskin tamamı
```

### 2.3 Saat dilimi ve NTP

```bash
sudo timedatectl set-timezone Europe/Istanbul
sudo sed -i 's/^#\?NTP=.*/NTP=<NTP_SUNUCUSU>/' /etc/systemd/timesyncd.conf   # adresi IT'den alın
sudo systemctl restart systemd-timesyncd
timedatectl                   # "System clock synchronized: yes" görülmeli
```

`<NTP_SUNUCUSU>` yerine kurumsal NTP sunucusunun adresini yazın (IT'den alınır; çoğunlukla domain controller). Birden fazla sunucu boşlukla ayrılır; bu fabrikada: `NTP=10.144.4.21 10.144.4.22`. `timedatectl timesync-status` çıktısında `Server: n/a` görünüyorsa adres çözülemiyor ya da UDP 123 kapalıdır.

Uygulama içi tüm zamanlar UTC tutulur; saat dilimi yalnızca log okumayı kolaylaştırır. Saatin **senkron** olması ise önemlidir: HUBBOX'larla aradaki kayma arayüzde uyarı olarak görünür.

## 3. Docker Engine kurulumu

Önce internet erişimini doğrulayın. Kod henüz sunucuda olmadığından script'i kendi bilgisayarınızdan kopyalayın (`scp scripts/check-internet.sh <kullanıcı>@<sunucu-ip>:~`):

```bash
sh ~/check-internet.sh | tee ~/internet-kontrol.txt
# proxy varsa (küçük harf; curl düz HTTP'de HTTP_PROXY'yi okumaz):
https_proxy=http://proxy.fabrika.local:8080 http_proxy=http://proxy.fabrika.local:8080 sh ~/check-internet.sh
```

Her hedef `OK` olmalı (401/403/404 da erişim var demektir). Erişilemeyen hedefleri çıktıdaki listeyle IT'ye iletin. `sertifika:` satırlarında kurumun adı veya bir firewall ürünü görünüyorsa SSL inspection vardır; kurumsal CA sertifikası gerekir.

[Docker'ın resmi talimatları](https://docs.docker.com/engine/install/ubuntu/) ile (Ubuntu'nun kendi `docker.io` paketi değil; Compose sürümü eski kalır):

```bash
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

sudo systemctl enable --now docker containerd
sudo usermod -aG docker $USER          # oturumu kapatıp yeniden SSH ile bağlanın
docker run --rm hello-world
docker compose version                 # v2.24+ olmalı
```

Docker systemd servisi olarak açılışta kendiliğinden başlar; V-MES konteynerleri `restart: unless-stopped` ile onunla birlikte ayağa kalkar. Ayrıca bir otomatik başlatma ayarı gerekmez.

**Kurumsal proxy varsa** Docker'ın imaj çekebilmesi için (apt için de `/etc/apt/apt.conf.d/95proxy` gerekebilir):

```bash
sudo mkdir -p /etc/systemd/system/docker.service.d
sudo tee /etc/systemd/system/docker.service.d/proxy.conf >/dev/null <<'EOF'
[Service]
Environment="HTTP_PROXY=http://proxy.fabrika.local:8080"
Environment="HTTPS_PROXY=http://proxy.fabrika.local:8080"
Environment="NO_PROXY=localhost,127.0.0.1,10.0.0.0/8,.fabrika.local"
EOF
sudo systemctl daemon-reload && sudo systemctl restart docker
```

## 4. Güvenlik duvarı

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow from 10.146.0.0/16 to any port 22 proto tcp   # SSH: yalnızca yönetici ağı (kendi ağınıza göre)
sudo ufw allow 80,443/tcp                                    # arayüz
sudo ufw allow 8883/tcp                                      # HUBBOX → MQTT (TLS)
sudo ufw enable                                              # SSH kuralını eklemeden açmayın!
sudo ufw status verbose
```

> **Önemli — Docker `ufw`'yu atlar.** Docker'ın dışarı açtığı (publish edilen) portlar `ufw` kurallarından bağımsız olarak erişilebilir olur. V-MES'in üretim katmanı bu yüzden hassas portları zaten yalnızca sunucunun kendisine bağlar: MS SQL (1433), Node-RED editörü (1880) ve EMQX paneli (18083) `127.0.0.1`'de dinler; API ve ingestion hiç dışarı açılmaz. Yukarıdaki `ufw` kuralları SSH'yi ve sunucunun kendi servislerini korur. **`docker-compose.prod.yml`'deki `127.0.0.1:` öneklerini kaldırmayın**; kabul testinde (§9) bu portlara başka bir bilgisayardan erişilemediğini doğrulayın.

Bu sunuculara yönetimsel erişim gerektiğinde SSH tüneli kullanın:

```bash
ssh -L 18083:127.0.0.1:18083 -L 1880:127.0.0.1:1880 <kullanıcı>@<sunucu-ip>
# ardından kendi bilgisayarınızda http://localhost:18083 (EMQX paneli)
```

## 5. V-MES kurulumu

### 5.1 Kodu alın

Depo private olduğundan erişim **HTTPS + fine-grained token** ile yapılır. Kurumsal firewall 443'te yalnızca HTTPS'e izin verir; SSH (22 ve `ssh.github.com:443`) kesilir, bu yüzden deploy key çalışmaz.

GitHub'da token (`https://github.com/settings/personal-access-tokens/new`): *Only select repositories* → `ersozo/v-mes`, *Contents: Read-only*, başka izin yok, süre 1 yıl (dolunca `git fetch` hata verir; yeni token'la `~/.git-credentials` güncellenir).

```bash
git config --global credential.helper store      # token ~/.git-credentials'ta (600) saklanır
sudo mkdir -p /opt/v-mes && sudo chown $USER: /opt/v-mes
git clone https://github.com/ersozo/v-mes.git /opt/v-mes   # Username: ersozo, Password: token
cd /opt/v-mes
```

Token'ı adresin içine yazmayın (shell geçmişinde ve `.git/config`'te kalır).

### 5.2 Ortam dosyası

```bash
cp .env.example .env
chmod 600 .env
nano .env
```

Doldurulacaklar:

| Ayar | Değer |
|---|---|
| Tüm `*_PASSWORD`, `NODERED_CREDENTIAL_SECRET` | Güçlü, benzersiz değerler (`openssl rand -base64 24`) |
| `JWT_SECRET` | `openssl rand -hex 32` |
| `COMPOSE_PROFILES=dev` | **Silin** (simülatör üretimde çalışmaz) |
| `MSSQL_PID` | Lisansınız: `Express` (10 GB sınırı), `Standard`, `Enterprise` (`Developer` üretimde kullanılamaz) |
| `CORS_ORIGIN` | Arayüzün adresi, ör. `https://mes.fabrika.local` |
| Portlar | Varsayılanlar kalabilir; üretim katmanı iç portları dışarı açmaz |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | İlk yönetici; ilk girişten sonra arayüzden kişisel hesaplar açıp bunu kaldırabilirsiniz |
| `FLOW_MQTT_TLS`, `EDGE_*`, `FLOW_MQTT_*` | §6.1'de |

### 5.3 Sertifikalar

Kurumsal CA'dan alınan dosyaları kendi bilgisayarınızdan kopyalayın:

```bash
# kendi bilgisayarınızda
scp server.crt server.key ca.crt <kullanıcı>@<sunucu-ip>:/opt/v-mes/infra/certs/
# sunucuda
chmod 640 /opt/v-mes/infra/certs/server.key
sudo chgrp 1000 /opt/v-mes/infra/certs/server.key   # EMQX (uid/gid 1000) okuyabilsin; yoksa 8883 açılmaz
```

`server.crt`'nin SAN alanı hem kullanıcıların (`mes.fabrika.local`) hem de **HUBBOX'ların bağlandığı ad/IP'yi** (`FLOW_MQTT_HOST`) içermelidir; aynı sertifika EMQX'te (8883) de kullanılır.

Kurumsal sertifika henüz yoksa geçici olarak kendinden imzalı (sunucunun adı ve IP'si ile):

```bash
scripts/gen-certs.sh mes.fabrika.local 10.146.x.x
```

Bu durumda `infra/certs/ca.crt` dosyasını kullanıcıların tarayıcılarına/tabletlerine güvenilir kök sertifika olarak yükleyin.

### 5.4 Başlatma

Önce yedek klasörünü MSSQL konteynerinin kullanıcısına (uid 10001) verin. Klasör yoksa Docker onu `root` sahipliğinde oluşturur ve veritabanı yedeği "Access is denied" hatasıyla başarısız olur:

```bash
mkdir -p backups && sudo chown 10001:10001 backups
```

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm db-migrate   # -f prod şart: yoksa mssql prod ayarları olmadan (1433 dışarı açık) yeniden oluşturulur
docker compose -f docker-compose.yml -f docker-compose.prod.yml ps        # tüm servisler "healthy"
```

İlk derleme internet hızına göre 5–15 dakika sürer. Tarayıcıdan `https://mes.fabrika.local` (veya IP) ile giriş yapın.

> Üretim kurulumunda örnek veri (`make seed`) **yüklemeyin**; alan/hat/makine, ürün, vardiya ve duruş nedenlerini arayüzden tanımlayın. Duruş nedenleri için `db/seed/001_dev_seed.sql` içindeki listeyi başlangıç noktası olarak kullanabilirsiniz.

Kolaylık için kısa yol (`~/.bashrc` sonuna):

```bash
alias mes='docker compose -f /opt/v-mes/docker-compose.yml -f /opt/v-mes/docker-compose.prod.yml --project-directory /opt/v-mes'
# kullanım: mes ps, mes logs -f ingestion, mes restart api
```

### 5.5 Yük dengeleyici (domain) arkasında çalışma

Kullanıcılar sunucuya IT'nin tanımladığı bir domain ve yük dengeleyici (LB) üzerinden geliyorsa:

1. **LB arka ucu HTTPS 443 olmalı.** LB sunucuya HTTP 80 ile bağlanırsa nginx'in 80 → 443 yönlendirmesi sonsuz döngü yapar (tarayıcıda "çok fazla yönlendirme"; `curl -skI -L https://<domain>` hep `301` ve `Server: nginx/1.x` döner). LB'de arka uç sertifika doğrulaması kapalı (kendinden imzalı sertifikada) ve LB → sunucu trafiğinde SSL inspection olmamalı; `/socket.io/` için WebSocket açık olmalı.
2. **`CORS_ORIGIN`'e domain'i ekleyin:** `CORS_ORIGIN=https://<sunucu-ip>,https://<domain>` → `mes up -d api ingestion`.
3. **Gerçek kullanıcı IP'si:** LB arkasında tüm istekler LB'nin IP'sinden gelir; giriş denemesi sınırı (IP başına dakikada 10) tüm kullanıcılar için ortak olur. LB'den `X-Forwarded-For` başlığını eklemesini isteyin, sonra:

   ```bash
   mes logs --tail 5 web
   # 10.3.10.211 - - [...] "GET / ..." 200 ... "10.145.32.143"
   #  ^ LB kaynak IP'si                      ^ X-Forwarded-For (gerçek kullanıcı; "-" ise başlık gelmiyor)
   cp infra/nginx-local/real-ip.conf.example infra/nginx-local/real-ip.conf
   nano infra/nginx-local/real-ip.conf      # set_real_ip_from = LB kaynak IP'si
   mes restart web
   mes logs --tail 5 web                    # artık satır başında kullanıcı IP'si görünmeli
   ```

   `set_real_ip_from`'a yalnızca LB'nin IP'sini yazın: başka adreslerden gelen `X-Forwarded-For` başlığına güvenilmez, böylece IP sahteciliği yapılamaz. LB'yi atlayıp doğrudan IP ile gelen kullanıcılar kendi IP'leriyle görünür.

## 6. HUBBOX bağlantısı ve ilk makine

### 6.1 Ayarlar (tüm HUBBOX'lar için ortak)

**Her HUBBOX'a CA sertifikası:** Node-RED broker sertifikasını `ca.crt` ile doğrular. `infra/certs/ca.crt` dosyasını her HUBBOX'ta Node-RED'in okuyabildiği bir yola koyun (Node-RED konteynerde çalışıyorsa veri klasörü altında, ör. `/data/certs/ca.crt`). Yol tüm HUBBOX'larda aynı olmalıdır. HUBBOX'ta SSH yoksa panelin Portainer'ından Node-RED konteynerinin konsolunu (`/bin/sh`) açıp `mkdir -p /data/certs` ve `cat > /data/certs/ca.crt` ile yapıştırabilirsiniz; `sha256sum` ile sunucudaki dosyayla karşılaştırın.

**Her HUBBOX'a saat senkronu (`ntp-sync`):** HUBBOX panelinde NTP ayarı yok ve cihaz enerjisiz kalınca saati geriye (2017'ye) dönüyor; saat yanlışken MQTT TLS bağlantısı kurulamaz ("certificate is not yet valid") ve zaman damgaları bozulur. Çözüm, HUBBOX'taki Node-RED imajıyla çalışan küçük bir konteyner: saati kurumsal NTP sunucusundan (`10.144.4.21`, `10.144.4.22`, UDP 123) alır, donanım saatine yazar, saatte bir tekrarlar.

1. Portainer → **Containers** → Node-RED konteynerinin **Image** değerine bakın (ör. `nodered/node-red:4.1.3`).
2. Portainer → **Stacks** → **Add stack** → ad `ntp-sync` → *Web editor*'e `infra/hubbox/ntp-sync.yml` içeriğini yapıştırın; `image:` satırını 1. adımdaki imajla aynı yapın (HUBBOX'ta internet yok; imaj çekilemez) → **Deploy the stack**.
3. Stack `/dev/rtc0` hatasıyla başlamazsa dosyadaki `devices` bölümünü silip yeniden dağıtın.
4. **Containers → ntp-sync → Logs:** "saat ayarlandi" ve doğru UTC saat görünmeli. Node-RED konsolunda `date -u` da doğru olmalı.
5. **Yeniden başlatma testi** (üretim dışında): HUBBOX'ın enerjisini kesip açın; bir dakika içinde saat düzelmeli, Node-RED MQTT'ye yeniden bağlanmalı ve V-MES'te "Edge saati kaymış" uyarısı olmamalı.

`.env` içinde:

```ini
FLOW_MQTT_TLS=true
EDGE_NODERED_USER=<HUBBOX Node-RED kullanıcısı>
EDGE_NODERED_PASSWORD=<HUBBOX Node-RED şifresi>
EDGE_NODERED_TLS_VERIFY=false            # HUBBOX sertifikası üreticinin genel sertifikası; trafik yine şifreli
FLOW_MQTT_HOST=<sunucunun kurumsal IP'si veya DNS adı; sertifikanın SAN'ında olmalı>
FLOW_MQTT_USER=<MQTT_NODERED_USER ile aynı>
FLOW_MQTT_PASSWORD=<MQTT_NODERED_PASSWORD ile aynı>
FLOW_MQTT_CA_FILE=/data/certs/ca.crt     # HUBBOX ÜZERİNDEKİ yol
```

```bash
mes up -d api            # yeni ayarlarla API'yi yeniden oluştur
```

`FLOW_MQTT_*` ve `EDGE_NODERED_*` yalnızca **HUBBOX** edge'lerine uygulanır: HUBBOX akışlarına MQTT bilgileri yazılır (inline). Sunucudaki Node-RED (§6.4) bunları kullanmaz. Eski `.env` dosyalarındaki `FLOW_MQTT_MODE` artık yok sayılır; silin (API açılışta uyarı loglar).

> **Not:** Kontrol için `mes exec api printenv EDGE_NODERED_USER`. Edge adresi HUBBOX'ta **https://** ile girilmelidir: `http://` ile Node-RED bağlantıyı yanıt vermeden kapatır ("Server disconnected without sending a response").

### 6.2 HUBBOX'ı ekleyin

Arayüzde **Edge cihazları → Edge ekle**: kod (ör. `hubbox-mekanik`), ad, Node-RED adresi (`https://10.146.168.19:1880`; HUBBOX'ta Node-RED HTTPS ile çalışır, panel ise 443'tedir). Ardından **Kontrol**: tüm maddeler ✓ olmalı ve son satır "Akışlar MQTT'ye `<FLOW_MQTT_HOST>:8883` adresinden bağlanacak (mod: inline, TLS: açık)" olmalı.

HUBBOX'tan sunucunun MQTT portuna erişimi ayrıca doğrulamak için HUBBOX'taki Node-RED'de geçici bir `mqtt out` düğümüyle `FLOW_MQTT_HOST:8883` adresine TLS (aynı CA dosyası) ile bağlanmayı deneyebilirsiniz (bağlandı → yeşil). Sonra düğümü silin.

### 6.3 İlk makine

Ayrıntılı iş akışı: [YENI-MAKINE-EKLEME.md](YENI-MAKINE-EKLEME.md). Özetle **PLC konfigüratörü**nde:

1. Alan → hat → makine ekleyin; **edge** olarak HUBBOX'ı seçin.
2. PLC: `192.168.10.1`, port 102, rack/slot `0/1` (S7-1500).
3. Tag'ler: **TIA'dan içe aktar** → DB'nin TIA'dan yazdırıldığı PDF'i (veya .xlsx tabloyu) seçin → satırları seçip rolleri atayın (toplam sayaç, çalışıyor bit'i, istasyon koşu bitleri…).
4. **Node-RED dağıtımı** kartında HUBBOX için farkı gözden geçirip **Dağıt**.
5. Canlı panelde makinenin "Çalışıyor/Duruyor" durumuna geçtiğini ve tag değerlerinin aktığını doğrulayın; **Edge cihazları**nda HUBBOX "Çevrimiçi" ve saati "senkron" olmalı.


### 6.4 Doğrudan erişilen makineler (sunucu edge'i)

PLC'sine fabrika ağından erişilebilen makineler (yeni hatlar) HUBBOX olmadan, sunucudaki Node-RED konteyneriyle okunur (ARCHITECTURE.md §14.1). HUBBOX'lı makinelerle aynı kurulumda çalışır.

1. **IT kuralı:** Sunucu (`10.3.65.98`) → PLC IP'leri, **TCP 102**, bağlantıyı yalnızca sunucu başlatır. Talepte "S7comm / ISO-on-TCP, uygulama denetimi (SSL/app control) uygulanmadan" yazın.
2. **Erişim testi:** `mes exec nodered nc -zv <PLC IP> 102` → "open".
3. **Edge'i bir kez ekleyin:** **Edge cihazları → Edge ekle**, tür **Sunucu (doğrudan)**, kod ör. `sunucu`. Adres girilmez (sunucudaki Node-RED, `http://nodered:1880`); kimlik bilgileri `.env`'deki `NODERED_ADMIN_USER` / `NODERED_ADMIN_PASSWORD`'dür. Kurulumda yalnızca bir tane olur.
4. **Kontrol:** tüm maddeler ✓ ve son satır "… sunucu iç ağı) :1883 portuyla bağlanacak (mod: env, TLS: kapalı)". Bu edge broker'a Docker iç ağında bağlanır; CA dosyası ve `ntp-sync` gerekmez (sunucu saati kullanılır).
5. Makineyi tanımlarken edge olarak **Sunucu (doğrudan)** seçin; PLC adresi fabrika ağındaki IP'dir. Kaydetmeden önce **Bağlantıyı test et** ile okumayı doğrulayın (YENI-MAKINE-EKLEME.md §7).

**Makineyi HUBBOX'tan doğrudan erişime taşıma:** PLC konfigüratöründe edge'i ve PLC adresini değiştirin, önce sunucu edge'ini, ardından eski HUBBOX'ı dağıtın. HUBBOX'ta hattın başka makinesi kalmadıysa sekmesi silinir. Aradaki kısa kesintide sayılan adetler `total_gap` olarak yazılır.

## 7. Yedekleme

Ağ paylaşımını bağlayın (`/etc/fstab`; `cifs-utils` §2.1'de kuruldu):

```bash
sudo mkdir -p /mnt/mes-yedek
sudo tee /root/.smbcred >/dev/null <<'EOF'
username=<servis-hesabı>
password=<şifre>
domain=<ALAN>
EOF
sudo chmod 600 /root/.smbcred
echo "//dosya-sunucusu/mes-yedek  /mnt/mes-yedek  cifs  credentials=/root/.smbcred,uid=$(id -u),gid=$(id -g),_netdev,nofail  0  0" | sudo tee -a /etc/fstab
sudo mount -a && ls /mnt/mes-yedek
```

Günlük yedek ve paylaşıma kopya. Yedek dosyaları MSSQL kullanıcısına (uid 10001) ait olduğu için görev **root** crontab'ında çalışır (`sudo crontab -e`):

```cron
# Her gece 03:00 yedek al, ağ paylaşımına kopyala
0 3 * * * cd /opt/v-mes && ./scripts/backup.sh >> /var/log/vmes-backup.log 2>&1 && cp -n backups/*.bak /mnt/mes-yedek/ 2>> /var/log/vmes-backup.log
```

Elle denemek için: `sudo ./scripts/backup.sh` (§5.4'teki klasör sahipliği yapılmış olmalı).

`backup.sh` yedeği doğrular ve `BACKUP_KEEP_DAYS`'ten (varsayılan 14) eski yerel yedekleri siler; paylaşımdaki kopyaların saklama süresini dosya sunucusu tarafında belirleyin.

Veritabanı **SIMPLE recovery model**'de çalışır (migration aracı her çalıştığında ayarlar): geri dönüş noktası son gece yedeğidir ve log dosyası büyümez. Saat bazında geri dönüş gerekiyorsa `MSSQL_RECOVERY_MODEL=FULL` ile birlikte düzenli **log yedeği** de kurulmalıdır; log yedeği olmadan FULL modelde log dosyası diski doldurur.

**Boyut tahmini** (columnstore sıkıştırmasıyla ~6 bayt/satır, 1 sn okuma, 180 gün saklama): tag başına ~90 MB; 15 tag'li bir makine ~1,4 GB'ta sabitlenir (eski ham telemetri her gece silinir). `MSSQL_PID=Express` 10 GB veritabanı sınırı yaklaşık 6–7 böyle makineye karşılık gelir.

Geri yükleme: README → "Yedekleme ve geri yükleme". **Geri yüklemeyi kurulumdan sonra bir kez deneyin** (bkz. §9).

**Tanım dosyası** (ARCHITECTURE §7.3): veritabanı yedeğinden ayrı olarak, tanımlar değiştikçe (yeni makine, vardiya düzeni…) Tanımlar → *Tanım dosyası* → **Tanımları dışa aktar** ile bir kopya alın ve yedek paylaşımında saklayın. Dosyada PLC IP adresleri bulunur. Sunucuda: `mkdir -p tanimlar && mes exec -T api python -m mes_api.tanimlar export > tanimlar/vmes-tanimlar-YYYYMMDD.json` (tarihi elle yazın).

## 8. Güncellemeler ve yeniden başlatma

**Ubuntu güvenlik güncellemeleri** `unattended-upgrades` ile kendiliğinden kurulur. Çekirdek güncellemesi gibi yeniden başlatma gerektirenler için bakım saatinde otomatik yeniden başlatmayı açın (veya IT'nin yama takvimine bırakın):

```bash
sudo tee /etc/apt/apt.conf.d/52vmes-reboot >/dev/null <<'EOF'
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "03:30";
EOF
```

Yeniden başlatma sırasında edge'ler MQTT'ye bağlanamaz; Node-RED yeniden bağlanır, kesinti süresi raporlarda "veri yok" olarak görünür (OEE'ye katılmaz). Gece yarısı vardiyası varsa saati vardiya düzenine göre seçin. Docker paketleri de bu yolla güncellenebilir; güncelleme sırasında konteynerler kısa süre yeniden başlar.

**V-MES güncellemesi:** Sunucu `main` dalını değil, sürüm etiketlerini (`prod-YYYY-MM-DD`) çalıştırır. Etiketi geliştirme tarafı oluşturur; etiket, sahaya çıkacak gözden geçirilmiş commit'i gösterir. Sunucunun `git status`'ta "HEAD detached at prod-…" göstermesi normaldir.

```bash
cd /opt/v-mes
git describe --tags                # şu an çalışan sürüm (ör. prod-2026-12-15)
git fetch --tags
git tag -l 'prod-*'                # mevcut sürümler; en yenisi sonda
git checkout prod-YYYY-MM-DD       # yeni sürüm
mes run --rm --build db-migrate    # önce veritabanı: yeni kod yeni kolonları bekler
mes up -d --build
```

Sıra önemlidir: önce `up` yapılırsa yeni API, migration bitene kadar henüz olmayan kolonları sorgular ve ilgili sayfalar hata verir. Migration çıktısında yeni dosyalar `uygulanıyor: V0xx__….sql` ve sonunda `tamamlandı` görünmelidir. Migration öncesi yedek önerilir (`sudo ./scripts/backup.sh`).

Sürüm notunda "migration yok" yazıyorsa `db-migrate` adımı atlanabilir; çalıştırmak da zararsızdır (uygulanmış migration'lar tekrar uygulanmaz). Yalnızca belirli servisler değiştiyse (ör. `mes up -d --build api web`) diğerleri yeniden başlatılmaz.

**Geri dönüş:** Önceki etiketi checkout edip servisleri yeniden derleyin:

```bash
git checkout prod-<önceki-tarih>
mes up -d --build
```

Yeni sürüm bir migration uyguladıysa kod geri alınsa bile veritabanı geri alınmaz. Migration'lar genelde yalnızca ekleme yaptığından eski kod çoğunlukla çalışır; emin değilseniz migration öncesi alınan yedeğe dönün (§7).

### 8.1 Aşama 8'e geçiş: boş veritabanıyla yeniden kurulum (bir kez)

Aşama 8 (fabrika seviyesi ve vardiya planlaması, migration `V006`) eski vardiya tanımlarını ve makine vardiya atamalarını korumaz. Sahadaki ilk veri deneme amaçlı olduğundan geçiş **boş veritabanıyla** yapılır. Kullanıcılar, edge'ler, makineler, ürünler ve duruş nedenleri de yeniden girilir.

```bash
cd /opt/v-mes
git pull
sudo ./scripts/backup.sh                      # eski deneme verisinin son yedeği (backups/)
./scripts/reset-database.sh                   # api/ingestion'ı durdurur, MES_DB'yi siler (adını yazarak onaylanır)
mes run --rm db-migrate                       # veritabanını ve bütün migration'ları baştan kurar
mes up -d --build                             # ilk admin .env'deki ADMIN_USERNAME / ADMIN_PASSWORD ile oluşur
```

Ardından arayüzde, sırasıyla:

1. **PLC konfigüratörü:** "Fabrika 1"i seçip adını (ör. *Buzdolabı 2*) ve kısa adını (`buzdolabi-2`) verin. Buzdolabı 1 de bu sunucudaysa **Fabrika ekle** ile ekleyin.
2. Alanları fabrikanın altına **fabrika önekli kısa adlarla** ekleyin (`b2-montaj`, `b2-mekanik-imalat`, …). Kısa ad UNS topic'inde kullanılır ve sunucu içinde benzersiz olmalıdır.
3. **Edge cihazları:** HUBBOX'ları yeniden ekleyin ve kontrol edin.
4. Makineleri tanımlayın (montaj hattı → hat, tek başına makine → *tekil makine*; bkz. YENI-MAKINE-EKLEME.md §6), tag'leri içe aktarın, **Tümünü dağıt**. Topic'ler yeni kısa adlarla değiştiği için HUBBOX akışları yeniden dağıtılmalıdır; dağıtıma kadar gelen eski topic'li mesajlar reddedilir.
5. **Tanımlar → Vardiyalar:** fabrikanın vardiyalarını ve molalarını girin (geçerlilik başlangıcını boş bırakın), ardından çalışma düzenlerini (*1 vardiya*, *2 vardiya*, *3 vardiya*, *Üretim yok*) oluşturun.
6. **Vardiya planı:** hatlara süresiz düzen atayın (ör. Mekanik → *Vardiya 1 + Vardiya 3*).
7. **Tanımlar:** ürünler ve çevrim süreleri, duruş nedenleri ve renkleri; **Kullanıcılar**.

### 8.2 UNS topic'i: fabrika / alan / makine (aşama 11, bir kez)

Topic `factory/{alan}/{hat}/{makine}` yerine `{fabrika}/{alan}/{makine}` oldu (ARCHITECTURE §4). Buzdolabı 1 ve 2 tek fabrika (`buzdolabi`) altında, bölüm bazında alanlarla tanımlanır. Makine kodları değiştirilemediği için geçiş **boş veritabanıyla** yapılır (sahadaki veri deneme amaçlıdır).

```bash
cd /opt/v-mes
sudo ./scripts/backup.sh                      # son yedek (backups/)
git fetch --tags && git checkout prod-YYYY-MM-DD
./scripts/reset-database.sh                   # api/ingestion'ı durdurur, MES_DB'yi siler (adını yazarak onaylanır)
mes run --rm --build db-migrate
mes up -d --build --force-recreate emqx       # yeni ACL (yalnızca yeni topic kalıpları)
mes up -d --build
mes exec emqx emqx ctl retainer clean 'factory/#'   # eski topic'lerdeki retained status mesajları
```

Ardından arayüzde (§8.1'deki sırayla):

1. **PLC konfigüratörü:** fabrika *Buzdolabı*, kısa ad `buzdolabi`.
2. **Alanlar:** bölüm + fabrika numarası: `mekanik-1`, `mekanik-2`, `plastik-1`, `kapi-pu-1`, `boyahane-1`, `montaj-1`, … (ad: *Buzdolabı 1 Mekanik İmalat* gibi).
3. **Edge cihazları:** HUBBOX'ları ve yerel edge'i (`sunucu`) ekleyin, kontrol edin.
4. **Makineler:** kod = tür kısaltması + fabrika genelinde sıralı numara (`yp-01`, `kp-01`, `up-01`, `line-01`); B1 ve B2 aynı sırayı paylaşır (kod sunucu içinde benzersiz olmalı). Tag'leri içe aktarın, **Tümünü dağıt**.
5. **Vardiyalar ve çalışma düzenleri:** vardiya tanımları ortaktır; B1 ve B2 arasındaki farklar hat planında çalışma düzeniyle verilir. Molaları farklı olan vardiyalar ayrı tanımlanmalıdır (molalar vardiya sürümüne aittir).
6. **Vardiya planı**, ürünler/çevrim süreleri, duruş nedenleri, kullanıcılar.

Kontrol: `mes logs --tail 20 ingestion` içinde `mesaj reddedildi` olmamalı; canlı panelde makineler veri almalı. Dağıtılmamış (eski akışlı) bir edge'in telemetrisini EMQX yeni ACL nedeniyle reddeder ve bağlantısını keser; dağıtım sonrası düzelir.

### 8.3 Boş veritabanıyla yeniden kurulum ve tanımların geri yüklenmesi

Şema geçişi veya kod/kısa ad değişikliği nedeniyle sıfırdan başlamak gerektiğinde (sürüm notu böyle söylüyorsa):

```bash
cd /opt/v-mes
sudo ./scripts/backup.sh                      # tam yedek (backups/)
./scripts/reset-database.sh                   # önce tanımları tanimlar/ altına yazar, sonra MES_DB'yi siler
git fetch --tags && git checkout prod-YYYY-MM-DD
mes run --rm --build db-migrate
mes up -d --build
```

Ardından yönetici olarak giriş yapın: Tanımlar → *Tanım dosyası* → **İçe aktar** ile `tanimlar/` altındaki dosyayı seçin. Önizleme hatasızsa **İçe aktar**; sonra PLC konfigüratöründe edge'leri kontrol edip **Tümünü dağıt**. Sürüm bir kodun veya kısa adın değişmesini gerektiriyorsa dosyayı içe aktarmadan önce düzenleyin (referanslar kod/adla verildiği için ilgili yerleri birlikte değiştirin; önizleme eksik referansları gösterir). Kullanıcılar dosyada yoktur; yeniden oluşturulur (ilk yönetici `.env`'den).

Sunucuda giriş yapmadan: `mes run --rm -v /opt/v-mes/tanimlar:/x api python -m mes_api.tanimlar import /x/<dosya>.json` (`--dry-run` ile yalnızca doğrulama).

## 9. Kabul testi

Kurulumu teslim almadan önce:

- [ ] `mes ps` → tüm servisler `healthy`
- [ ] Kurumsal ağdaki başka bir bilgisayardan `https://<adres>` açılıyor, sertifika uyarısı yok
- [ ] `http://<adres>` → HTTPS'e yönlendiriyor
- [ ] Başka bir bilgisayardan 1433 (SQL), 1880 (Node-RED), 18083 (EMQX paneli), 1883 (şifresiz MQTT), 8000/3001 (API/ingestion) portlarına **erişilemiyor** (ör. `nc -zv <adres> 1433` → başarısız)
- [ ] Edge cihazları → **Kontrol** → tüm maddeler ✓, MQTT `:8883`, TLS açık
- [ ] İlk makine canlı panelde görünüyor; arayüzün sol alt köşesinde "Canlı" (saat kayması uyarısı yok)
- [ ] **Yeniden başlatma testi:** `sudo reboot`, **SSH ile bağlanmadan** 5 dakika bekleyin, başka bir bilgisayardan arayüzü açın → veri akıyor
- [ ] **HUBBOX kesintisi:** HUBBOX'ın ağ kablosunu 2 dk çıkarın → makine "Bağlantı yok", edge uyarısı; takınca kendiliğinden düzeliyor
- [ ] `sudo ./scripts/backup.sh` çalışıyor, dosya ağ paylaşımına kopyalanıyor
- [ ] Bir test veritabanına geri yükleme denendi (`DB=MES_RESTORE_TEST` ile önce yedek alınmış bir kopyada)

## 10. Sorun giderme

| Belirti | Çözüm |
|---|---|
| Yedek: "Cannot open backup device … Access is denied" | `backups` klasörü root sahipliğinde (§5.4: `sudo chown 10001:10001 backups`) |
| Disk beklenenden küçük | LVM kök bölümü genişletilmemiş (§2.2) |
| Docker imaj çekemiyor / `apt` çalışmıyor | Kurumsal proxy (§3) |
| `permission denied ... docker.sock` | `usermod -aG docker` sonrası oturumu kapatıp açmadınız |
| SSH bağlantısı koptu, tekrar bağlanılamıyor | `ufw` SSH kuralı olmadan açıldı; sanal makine konsolundan (hipervizör) `sudo ufw allow 22/tcp` |
| Sunucunun IP'sinden arayüze erişilemiyor, sunucuda `curl -k https://localhost` çalışıyor | Kurumsal güvenlik duvarında 443; `ufw status` |
| Edge Kontrol: Node-RED'e ulaşılamadı | Sunucu → HUBBOX:1880 erişimi (kurumsal güvenlik duvarı), edge adresi |
| Edge Kontrol: "Server disconnected without sending a response" | Edge adresi `http://`; HUBBOX'ta Node-RED HTTPS ister → `https://` |
| Sunucuda `curl -k https://<hubbox>:1880` TCP'ye bağlanıyor, "Client hello"dan sonra zaman aşımı | Firewall TLS'i kesiyor: kuralda uygulama olarak SSL/TLS izni veya SSL incelemesi muafiyeti |
| Edge Kontrol: `CERTIFICATE_VERIFY_FAILED` | `EDGE_NODERED_TLS_VERIFY=false` (§6.1) ve `mes up -d api` |
| Makine "Bağlantı yok", HUBBOX'ta veri var | HUBBOX → sunucu:8883 erişimi; `FLOW_MQTT_HOST` HUBBOX'tan erişilebilen adres mi ve sertifikanın SAN'ında mı? HUBBOX'ta `FLOW_MQTT_CA_FILE` yolunda `ca.crt` var mı? HUBBOX Node-RED loglarında TLS hatası. EMQX panelinde (SSH tüneliyle, §4) istemci listesi |
| Arayüzde "Edge saati kaymış" | HUBBOX'ın NTP ayarı |
| Sunucu saati kaymış | `timedatectl`; NTP sunucusu (§2.3) erişilebilir mi (UDP 123) |
| Disk doluyor | Veritabanı log dosyası büyük mü (`MSSQL_RECOVERY_MODEL`, §7); `docker system df`; ham telemetri saklama süresi (Tanımlar → Fabrika ayarları); `backups/` içindeki eski yedekler (`BACKUP_KEEP_DAYS`) |
