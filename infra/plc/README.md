# V-MES standart PLC arayüzü — TIA kaynak dosyaları

| Dosya | İçerik |
|---|---|
| `MES_Istasyon.udt` | İstasyon veri tipi (12 bayt) |
| `MES_Arayuz.db` | MES arayüz DB'si (optimize edilmemiş, 400 bayt) |

Kurallar, alan anlamları ve TIA'ya alma adımları: [docs/PLC-ARAYUZ-STANDARDI.md](../../docs/PLC-ARAYUZ-STANDARDI.md).

Bu dosyalarda alan sırasını, tipini veya dizi boyutunu değiştirmeyin: V-MES adresleri bu düzene göre hesaplar. Değişiklik gerekirse yalnızca `Yedek` alanları kullanılır ve `ArayuzVersiyon` artırılır.
