# Sunucuya özel nginx ayarları

Bu klasördeki `*.conf` dosyaları üretimde web konteynerine bağlanır (`/etc/nginx/mes-local/`) ve
nginx'in `http` seviyesinde okunur. Kuruluma özel oldukları için git'e girmezler; klasör boşsa
nginx varsayılan davranışla çalışır.

- `real-ip.conf.example` — yük dengeleyici arkasında gerçek kullanıcı IP'si (bkz. docs/KURULUM-UBUNTU.md §5.5)

Dosya ekledikten veya değiştirdikten sonra: `mes restart web`
