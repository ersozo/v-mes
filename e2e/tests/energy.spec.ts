import { expect, test } from "@playwright/test";
import { login, SIM } from "./helpers";

test.describe("enerji", () => {
  test("liste → analizör detayı: anlık değerler, dönem ve ölçüm seçimi", async ({ page }) => {
    await login(page);
    await page.getByRole("link", { name: "Enerji", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Enerji", exact: true })).toBeVisible();
    const row = page.getByRole("row").filter({ hasText: "ana-pano" });
    await expect(row.getByText("Çalışıyor")).toBeVisible({ timeout: 20_000 });
    await row.getByRole("link", { name: "Ana Pano" }).click();
    await expect(page.getByRole("heading", { name: "Ana Pano" })).toBeVisible();
    await expect(page.getByRole("row", { name: /Gerilim \(V\)/ })).toContainText(/2[23]\d,\d/);
    await page.getByRole("radio", { name: "Akım" }).click();
    await expect(page.getByRole("heading", { name: "Akım", exact: true })).toBeVisible();
    await page.getByRole("radio", { name: "Son 7 gün" }).click();
    await expect(page.getByText("Günlük, kWh")).toBeVisible();
  });

  test("PLC analizörü okuyamazsa durum ve hata kodu görünür, sonra düzelir", async ({ page, request }) => {
    await login(page);
    await page.goto("/energy");
    await page.getByRole("link", { name: "CNC-01 Analizörü" }).click();
    await request.post(`${SIM}/machines/cnc-01/meter-error?seconds=25`);
    await expect(page.getByText("Analizör okunamıyor")).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("alert")).toContainText("16#80C8");
    await expect(page.getByText("Analizör okunamıyor")).toHaveCount(0, { timeout: 45_000 });
  });

  test("analizör ekleme: makine seçilince PLC adresi dolar; düzenleme ve silme", async ({ page }) => {
    const code = `e2e-${Date.now().toString(36)}`;
    await login(page);
    await page.goto("/energy");
    await page.getByRole("button", { name: "Analizör ekle" }).click();
    const dialog = page.getByRole("dialog", { name: "Yeni enerji analizörü" });
    await dialog.getByLabel("Ad", { exact: true }).fill("E2E Analizör");
    await dialog.getByLabel("Kod", { exact: true }).fill(code);
    await dialog.getByLabel("Makine", { exact: true }).selectOption({ label: "CNC Freze 02 (cnc-02)" });
    await expect(dialog.getByLabel("PLC adresi")).toHaveValue("simulator");
    await expect(dialog.getByLabel("Port")).toHaveValue("10202");
    await dialog.getByLabel("DB numarası").fill("100");
    await dialog.getByRole("button", { name: "Kaydet" }).click();
    const row = page.getByRole("row").filter({ hasText: code });
    await expect(row.getByText("Veri gelmedi")).toBeVisible();
    await row.getByRole("button", { name: "E2E Analizör düzenle" }).click();
    const editDialog = page.getByRole("dialog", { name: "Analizör: E2E Analizör" });
    await expect(editDialog.getByLabel("Kod", { exact: true })).toBeDisabled();
    await editDialog.getByRole("button", { name: "Sil", exact: true }).click();
    await editDialog.getByRole("button", { name: "Silmeyi onayla" }).click();
    await expect(row).toHaveCount(0);
  });

  test("Energy Suite düzeni: DB'nin ortasından okunur; formda birim seçimi zorunlu", async ({ page }) => {
    await login(page);
    await page.goto("/energy");
    const row = page.getByRole("row").filter({ hasText: "ust-panel" });
    await expect(row.getByText("Çalışıyor")).toBeVisible({ timeout: 20_000 });
    await row.getByRole("button", { name: "Üst Panel Hattı düzenle" }).click();
    const dialog = page.getByRole("dialog", { name: "Analizör: Üst Panel Hattı" });
    await expect(dialog.getByLabel("Başlangıç ofseti")).toHaveValue("2408");
    await expect(dialog.getByLabel("Endeks adresi")).toHaveValue("DB120,LREAL2538");
    await dialog.getByLabel("Enerji birimi").selectOption("");
    await expect(dialog.getByRole("button", { name: "Kaydet" })).toBeDisabled();
    await dialog.getByRole("button", { name: "Vazgeç" }).click();
    await row.getByRole("link", { name: "Üst Panel Hattı" }).click();
    await expect(page.getByRole("row", { name: /Gerilim \(V\)/ })).toContainText(/2[23]\d,\d/);
    await expect(page.getByText("simulator · DB120 @ 2408")).toBeVisible();
  });

  test("Energy Suite: makine kapanınca gri durum görünür, sonra düzelir", async ({ page, request }) => {
    await login(page);
    await page.goto("/energy");
    const row = page.getByRole("row").filter({ hasText: "ust-panel" });
    await expect(row.getByText("Çalışıyor")).toBeVisible({ timeout: 20_000 });
    await request.post(`${SIM}/machines/ust-panel/meter-off?seconds=20`);
    await expect(row.getByText("Enerji yok / makine kapalı")).toBeVisible({ timeout: 25_000 });
    await expect(row.getByText("Çalışıyor")).toBeVisible({ timeout: 40_000 });
  });
});

test.describe("enerji raporları", () => {
  test("liste → rapor: aralık, dönem, analizör seçimi ve CSV", async ({ page }) => {
    await login(page);
    await page.goto("/energy");
    await page.getByRole("link", { name: "Raporlar", exact: true }).last().click();
    await expect(page.getByRole("heading", { name: "Enerji raporları" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Reaktif oran" })).toBeVisible();
    await page.getByRole("radio", { name: "Bugün" }).click();
    await expect(page.getByText("Saatlik, kWh")).toBeVisible();
    await page.getByRole("radio", { name: "15 dk" }).click();
    await expect(page).toHaveURL(/group=quarter/);
    await page.getByRole("button", { name: "CNC-01 Analizörü" }).click();
    await expect(page.getByLabel("Analizör", { exact: true }).locator("option:checked")).toHaveText(/CNC-01 Analizörü/);
    // Aralık değişince o aralığa uymayan dönem varsayılana döner
    await page.getByRole("radio", { name: "Bu yıl" }).click();
    await expect(page.getByText("Aylık, kWh")).toBeVisible();
    const dl = page.waitForEvent("download");
    await page.getByRole("button", { name: /Excel için indir/ }).click();
    expect((await dl).suggestedFilename()).toBe("enerji-tuketim.csv");
  });
});

test.describe("birim fiyatlar", () => {
  test("faturadan ve elle fiyat girişi; belirsiz sayı reddedilir; boşaltınca silinir", async ({ page }) => {
    await login(page);
    await page.goto("/energy");
    await page.getByRole("link", { name: "Birim fiyatlar" }).click();
    await expect(page.getByRole("heading", { name: "Birim fiyatlar" })).toBeVisible();
    // Gerçek fiyatları ezmemek için uzak bir yıl; önceki yarım koşudan kalan kayıt boşaltılır
    await page.goto("/energy/prices?yil=2090");
    const open = page.getByRole("button", { name: /^Ocak 2090 fiyatlarını/ });
    const dialog = page.getByRole("dialog");
    const clear = async () => {
      for (const label of ["Elektrik: Fatura tutarı (₺)", "Elektrik: Miktar (kWh)", "Elektrik: Birim fiyat (₺/kWh)", "Su: Birim fiyat (₺/m³)"]) await dialog.getByLabel(label).fill("");
    };
    await open.click();
    await clear();
    await dialog.getByLabel("Elektrik: Fatura tutarı (₺)").fill("1.234,50");
    await expect(dialog.getByText("Tutar ve miktarı birlikte girin.")).toBeVisible();
    await dialog.getByLabel("Elektrik: Miktar (kWh)").fill("300");
    await expect(dialog.getByLabel("Elektrik: Birim fiyat (₺/kWh)")).toHaveValue("4,115");
    await dialog.getByLabel("Su: Birim fiyat (₺/m³)").fill("1.234");
    await expect(dialog.getByRole("alert")).toContainText("Sayı okunamadı");
    await expect(dialog.getByRole("button", { name: "Kaydet" })).toBeDisabled();
    await dialog.getByLabel("Su: Birim fiyat (₺/m³)").fill("45,5");
    await dialog.getByRole("button", { name: "Kaydet" }).click();
    const row = page.getByRole("row").filter({ hasText: "Ocak" });
    await expect(row).toContainText("4,115");
    await expect(row).toContainText("45,50");

    await open.click();
    await clear();
    await dialog.getByRole("button", { name: "Kaydet" }).click();
    await expect(row).not.toContainText("4,115");
    await expect(row.getByRole("button", { name: "Ocak 2090 fiyatlarını gir" })).toBeVisible();
  });

  test("raporda tüketim maliyet olarak gösterilir", async ({ page }) => {
    await login(page);
    await page.goto("/energy/reports?preset=today");
    await expect(page.getByText("Elektrik maliyeti")).toBeVisible();
    await page.getByRole("radio", { name: "Maliyet (₺)" }).click();
    await expect(page.getByText("Saatlik, ₺")).toBeVisible();
  });

  test("yeni kalem eklenir ve silinir", async ({ page }) => {
    const name = `Kalem ${Date.now().toString(36)}`;
    await login(page);
    await page.goto("/energy/prices");
    await page.getByRole("button", { name: "Kalemleri düzenle" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel("Yeni kalem adı").fill(name);
    await dialog.getByLabel("Yeni kalem birimi").fill("m³");
    await dialog.getByRole("button", { name: "Ekle" }).click();
    await expect(page.getByRole("columnheader", { name: new RegExp(name) })).toHaveCount(1);
    await expect(dialog.getByRole("button", { name: "Elektrik sil" })).toBeDisabled();
    await dialog.getByRole("button", { name: `${name} sil` }).click();
    await expect(dialog.getByLabel(`${name} adı`)).toHaveCount(0);
  });
});
