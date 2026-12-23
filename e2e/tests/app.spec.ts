import { expect, test } from "@playwright/test";
import { ADMIN, apiToken, login, loginViaForm, SIM } from "./helpers";

test.describe("canlı izleme", () => {
  test("giriş formu → canlı panel makineleri ve canlı bağlantıyı gösterir", async ({ page }) => {
    await loginViaForm(page);
    await expect(page.getByRole("heading", { name: "Canlı panel" })).toBeVisible();
    for (const name of ["CNC Torna 01", "CNC Freze 02", "Eksantrik Pres 01", "Gövde Montaj 01"]) {
      await expect(page.getByText(name, { exact: true })).toBeVisible();
    }
    await expect(page.getByRole("status").filter({ hasText: "Canlı" })).toBeVisible();
  });

  test("simülatörde duruş → kart birkaç saniye içinde 'Duruyor' olur, devam edince 'Çalışıyor'", async ({ page, request }) => {
    await login(page);
    const card = page.getByRole("link").filter({ hasText: "CNC Freze 02" });
    await request.post(`${SIM}/machines/cnc-02/resume`);
    await expect(card.getByText("Çalışıyor")).toBeVisible({ timeout: 20_000 });
    await request.post(`${SIM}/machines/cnc-02/stop?seconds=20`);
    await expect(card.getByText("Duruyor")).toBeVisible({ timeout: 20_000 });
    await request.post(`${SIM}/machines/cnc-02/resume`);
    await expect(card.getByText("Çalışıyor")).toBeVisible({ timeout: 20_000 });
  });

  test("makine detayında canlı tag değerleri güncellenir", async ({ page, request }) => {
    // Simülatörün rastgele duruşuna denk gelmemek için makineyi çalışır duruma al
    await request.post(`${SIM}/machines/pres-01/resume`);
    await login(page);
    await page.getByRole("link").filter({ hasText: "Eksantrik Pres 01" }).click();
    await expect(page.getByRole("heading", { name: "Eksantrik Pres 01" })).toBeVisible();
    const value = page.locator("dt", { hasText: "total_count" }).locator("xpath=following-sibling::dd");
    await expect(value).not.toHaveText("—");
    const first = await value.textContent();
    await expect(value).not.toHaveText(first ?? "", { timeout: 20_000 }); // pres ~2,6 sn'de bir parça
  });

  test("seri istasyonlu makinede İstasyonlar kartı ve görünümleri", async ({ page }) => {
    await login(page);
    await page.getByRole("link").filter({ hasText: "Gövde Montaj 01" }).click();
    await expect(page.getByRole("heading", { name: "İstasyonlar" })).toBeVisible();
    // Ayrı process grafiği olmadığından kart canlı değerlerin yanında, durum geçmişinin üstünde
    const stationsTop = (await page.getByRole("heading", { name: "İstasyonlar" }).boundingBox())!.y;
    const timelineTop = (await page.getByRole("heading", { name: "Bugünkü durum geçmişi" }).boundingBox())!.y;
    expect(stationsTop).toBeLessThan(timelineTop);
    await page.getByRole("radio", { name: "Son 24 saat" }).click();
    await expect(page.getByText("5. istasyon").first()).toBeVisible({ timeout: 20_000 });
    const card = page.locator("div.rounded-xl", { has: page.getByRole("heading", { name: "İstasyonlar" }) });
    await card.getByRole("radio", { name: "Zaman şeridi" }).click();
    await card.getByRole("button", { name: "Tablo görünümü" }).click();
    await expect(page.getByRole("cell", { name: "ist3_kosu" })).toBeVisible();
    // İstasyon bitleri tek tek telemetri grafiği olarak gösterilmez
    await expect(page.getByRole("heading", { name: "ist1_kosu" })).toHaveCount(0);
  });
});

test.describe("canlı panel görünümü", () => {
  test("birim seçimi kartları ve özeti süzer; adreste ve tarayıcıda saklanır, sıfırlanır", async ({ page }) => {
    await login(page);
    const cards = page.locator('a[href^="/machines/"]');
    await expect(cards).toHaveCount(4);

    // Yalnızca CNC hattı
    await page.getByRole("button", { name: "Paneli düzenle" }).click();
    const dialog = page.getByRole("dialog", { name: "Panelde gösterilecek birimler" });
    await dialog.getByRole("button", { name: "Temizle" }).click();
    await expect(dialog.getByRole("button", { name: "Uygula" })).toBeDisabled();
    await dialog.getByRole("checkbox", { name: /^CNC Hattı 1/ }).check();
    // Özet kutular yalnızca seçili makinelerden hesaplanır
    const oee = page.waitForRequest((r) => r.url().includes("/api/oee/live?machines="));
    await dialog.getByRole("button", { name: "Uygula" }).click();
    expect(decodeURIComponent((await oee).url()).split("machines=")[1]!.split(",")).toHaveLength(2);
    await expect(cards).toHaveCount(2);
    // Alanda yalnızca bu hat olduğundan en sade seçim alanın kendisi
    await expect(page).toHaveURL(/goster=area(%3A|:)\d+/);
    const strip = page.getByRole("status").filter({ hasText: "Görünüm:" });
    await expect(strip).toContainText("Talaşlı İmalat");
    await expect(strip).toContainText("2/4 makine");

    // Yenilemede korunur
    await page.reload();
    await expect(cards).toHaveCount(2);

    // Hattan bir makine çıkarılınca kalan makine tek tek tutulur
    await page.getByRole("button", { name: "Paneli düzenle" }).click();
    await dialog.getByRole("checkbox", { name: /^CNC Freze 02/ }).uncheck();
    await dialog.getByRole("button", { name: "Uygula" }).click();
    await expect(cards).toHaveCount(1);
    await expect(page).toHaveURL(/goster=machine(%3A|:)\d+/);

    // Parametresiz adres kayıtlı tercihi kullanır
    await page.goto("/");
    await expect(cards).toHaveCount(1);
    await expect(page).toHaveURL(/goster=/);

    await strip.getByRole("button", { name: "Tümünü göster" }).click();
    await expect(cards).toHaveCount(4);
    await expect(page).not.toHaveURL(/goster=/);
    await page.goto("/");
    await expect(cards).toHaveCount(4);
  });
});

test.describe("operatör", () => {
  test("nedeni girilmemiş duruşa neden atanır ve listeden düşer", async ({ page, request }) => {
    const token = await apiToken(request);
    const headers = { Authorization: `Bearer ${token}` };
    const machines = await (await request.get("/api/machines", { headers })).json();
    const all: { id: number; machine_id: number; end_ts: string | null; off_plan: boolean }[] =
      await (await request.get("/api/downtimes?unassigned=true&limit=50", { headers })).json();
    // Operatör ekranının kuralı: son 24 saatte süren ve vardiya dışında kalmayan duruşlar (stack bir süre kapalı kaldıysa
    // en yeni duruş günler öncesine ait olabilir; o zaman ekran boştur)
    const since = Date.now() - 24 * 3600_000;
    const downs = all.filter((d) => !d.off_plan && (d.end_ts === null || Date.parse(d.end_ts) > since));
    test.skip(downs.length === 0, "operatör ekranında nedeni girilmemiş duruş yok");
    const target = downs[0]!;
    const machine = machines.find((m: { id: number }) => m.id === target.machine_id);

    await login(page);
    await page.evaluate((id) => localStorage.setItem("vmes:operator-machine", String(id)), machine.id);
    await page.goto("/operator");
    await expect(page.getByText("Nedeni girilmemiş duruşlar")).toBeVisible();
    const before = await page.getByRole("button", { name: "Neden gir" }).count();
    await page.getByRole("button", { name: "Neden gir" }).first().click();
    await page.getByRole("button", { name: "Malzeme bekleme" }).click();
    // Elle hurda girilen makinede sayfada ayrıca hurda "Kaydet" butonu var
    await page.getByRole("dialog").getByRole("button", { name: "Kaydet" }).click();
    await expect(page.getByRole("button", { name: "Neden gir" })).toHaveCount(before - 1);
  });

  test("PLC alarmıyla duran makinede neden otomatik atanır; operatör düzeltir", async ({ page, request }) => {
    // Uçtan uca: simülatör alarm biti → edge "alarms" → ingestion kod seçimi → SQL eşleme (dev seed: cnc-01 kod 1 → Mekanik arıza)
    test.setTimeout(180_000);
    const token = await apiToken(request);
    const machines = await (await request.get("/api/machines", { headers: { Authorization: `Bearer ${token}` } })).json();
    const cnc = machines.find((m: { code: string }) => m.code === "cnc-01");
    await request.post(`${SIM}/machines/cnc-01/resume`);
    await page.waitForTimeout(3_000);
    await request.post(`${SIM}/machines/cnc-01/stop?seconds=100&code=101`);   // alarm biti 8 → DB1,X24.0 → kod 1
    try {
      await login(page);
      await page.evaluate((id) => localStorage.setItem("vmes:operator-machine", String(id)), cnc.id);
      await page.goto("/operator");
      const card = page.locator("div.rounded-xl", { has: page.getByRole("heading", { name: "PLC'nin atadığı nedenler" }) });
      // Duruş kaydı min_downtime_seconds (60 sn) sonra, nedeniyle birlikte açılır
      const row = card.getByRole("button").filter({ hasText: "devam ediyor" });
      await expect(row).toBeVisible({ timeout: 120_000 });
      await expect(row).toContainText("Mekanik arıza");
      await expect(row).toContainText("PLC kodu 1 — ALM[001]: Kesici takım kırıldı");
      await row.click();
      const dialog = page.getByRole("dialog");
      await expect(dialog.getByText("Neden bu koddan otomatik atandı (Mekanik arıza)")).toBeVisible();
      await dialog.getByRole("button", { name: "Elektrik arızası" }).click();
      await dialog.getByRole("button", { name: "Kaydet" }).click();
      await expect(card.getByRole("button").filter({ hasText: "devam ediyor" })).toHaveCount(0);
    } finally {
      await request.post(`${SIM}/machines/cnc-01/resume`);
    }
  });
});

test.describe("konfigüratör", () => {
  test("geçersiz S7 adresi anında işaretlenir, düzeltince geçerli olur", async ({ page }) => {
    await login(page);
    await page.goto("/configurator");
    await page.getByRole("button", { name: "cnc-01" }).click();
    const address = page.getByLabel("Adres").first();
    await expect(page.getByText("Geçerli")).toBeVisible();
    await address.fill("DB1,INT0"); // toplam sayaç için INT uygun değil
    await expect(page.getByText(/INT tipi uygun değil/)).toBeVisible();
    await expect(page.getByText("Düzeltilmesi gereken alanlar var")).toBeVisible();
    await address.fill("DB1,DINT0");
    await expect(page.getByText("Geçerli")).toBeVisible();
  });

  test("PLC bağlantı testi edge üzerinden simülatörü okur, hatalı adresi teşhis eder", async ({ page }) => {
    await login(page);
    await page.goto("/configurator");
    await page.getByRole("button", { name: "cnc-01" }).click();
    await page.getByRole("button", { name: "Bağlantıyı test et" }).click();
    await expect(page.getByText(/PLC okundu \(simulator:\d+/)).toBeVisible({ timeout: 30_000 });
    const result = page.getByRole("table").filter({ has: page.getByRole("columnheader", { name: "Okunan değer" }) });
    await expect(result.getByRole("row").filter({ hasText: "total_count" }).getByRole("cell").nth(2)).toHaveText(/^\d+$/);
    // Kaydetmeden, DB sınırının dışındaki adresle: okuma düşer ve tag adıyla teşhis edilir
    await page.getByLabel("Adres").first().fill("DB1,DINT60000");
    await page.getByRole("button", { name: "Bağlantıyı test et" }).click();
    await expect(page.getByText(/Geçersiz adres \(DB1, bayt 60000: total_count\)/)).toBeVisible({ timeout: 30_000 });
  });

  test("arıza kodu listesi: süzgeç, yapıştırarak içe aktarma önizlemesi ve geri alma (kaydetmeden)", async ({ page }) => {
    await login(page);
    await page.goto("/configurator");
    await page.getByRole("button", { name: "cnc-01" }).click();
    await expect(page.getByRole("heading", { name: "Arıza kodları ve alarmlar" })).toBeVisible();
    const card = page.locator("div.rounded-xl", { has: page.getByRole("heading", { name: "Arıza kodları ve alarmlar" }) });
    // dev seed: 1 ve 2 eşlenmiş, 3 eşlenmemiş, 17 uyarı
    await expect(page.getByLabel("3 metni")).toHaveValue("ALM[003]: Malzeme yok");
    await expect(page.getByLabel("1 bit adresi")).toHaveValue("DB1,X24.0");
    await page.getByRole("radio", { name: /^Eşlenmemiş/ }).click();
    await expect(page.getByLabel("3 metni")).toBeVisible();
    await expect(page.getByLabel("1 metni")).toHaveCount(0);
    await expect(page.getByLabel("17 metni")).toHaveCount(0);
    await page.getByRole("radio", { name: /^Tümü/ }).click();

    await page.getByRole("button", { name: "Dosyadan içe aktar" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("radio", { name: "Excel'den yapıştır" }).click();
    await dialog.locator("textarea").fill("Kod\tMetin\tDuruş nedeni\n3\tALM[003]: Malzeme yok\tMalzeme bekleme\n4242\tALM[4242]: E2E alarmı\t\n4243\tST05[025]:\t");
    await dialog.getByRole("button", { name: "Oku" }).click();
    await expect(dialog.getByText(/1\s+yeni, 1\s+güncellenen/)).toBeVisible();
    await expect(dialog.getByText(/1 metinsiz satır atlandı/)).toBeVisible();
    await dialog.getByRole("button", { name: "Listeye uygula" }).click();
    await expect(page.getByLabel("4242 metni")).toHaveValue("ALM[4242]: E2E alarmı");
    await expect(page.getByLabel("3 duruş nedeni").locator("option:checked")).toHaveText("Malzeme bekleme");
    await expect(card.getByRole("button", { name: "Kaydet" })).toBeEnabled();
    await card.getByRole("button", { name: "Değişiklikleri geri al" }).click();
    await expect(page.getByLabel("4242 metni")).toHaveCount(0);
    await expect(card.getByRole("button", { name: "Kaydet" })).toBeDisabled();

    const dl = page.waitForEvent("download");
    await page.getByRole("button", { name: "Excel'e aktar" }).click();
    expect((await dl).suggestedFilename()).toBe("cnc-01-ariza-kodlari.xlsx");
  });

  test("Node-RED dağıtım durumu görünür", async ({ page }) => {
    await login(page);
    await page.goto("/configurator");
    await expect(page.getByText("Node-RED dağıtımı")).toBeVisible();
    await expect(page.getByText(/\d+ edge · (hepsi güncel|\d+ edge'de değişiklik var)/)).toBeVisible();
    await expect(page.getByRole("listitem").filter({ hasText: "edge-01" })).toBeVisible();
  });
});

test.describe("edge ve içe aktarma", () => {
  test("Edge cihazları sayfası edge'i, makinelerini ve kontrol sonucunu gösterir", async ({ page }) => {
    await login(page);
    await page.goto("/edges");
    const row = page.getByRole("row").filter({ hasText: "edge-01" });
    await expect(row).toContainText("cnc-01");
    await expect(row.getByText("Çevrimiçi")).toBeVisible({ timeout: 20_000 });
    await row.getByRole("button", { name: "Kontrol" }).click();
    await expect(page.getByText("node-red-contrib-s7 3.")).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText("Uyumlu — dağıtıma hazır.")).toBeVisible();
  });

  test("TIA satırları yapıştırılıp rol atanarak tag listesine aktarılır", async ({ page }) => {
    await login(page);
    await page.goto("/configurator");
    await page.getByRole("button", { name: "cnc-02" }).click();
    await page.getByRole("button", { name: "TIA'dan içe aktar" }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("radio", { name: "DB editöründen yapıştır" }).click();
    await dialog.getByLabel("DB numarası").fill("200");
    await dialog.locator("textarea").fill("MakinaIstasyonData[7]\tStruct\t952.0\nkosuBiti\tBool\t952.2\nsonsuzSayici\tUInt\t956.0");
    await dialog.getByRole("button", { name: "Satırları oku" }).click();
    await expect(dialog.getByText("DB200,WORD956")).toBeVisible();
    await expect(dialog.getByText("sayaç adayı")).toBeVisible();
    await dialog.getByRole("row").filter({ hasText: "DB200,WORD956" }).getByLabel("Rol").selectOption("process");
    await dialog.getByRole("row").filter({ hasText: "DB200,WORD956" }).getByLabel("sonsuzSayici seç", { exact: false }).check();
    await dialog.getByRole("button", { name: /tag'i aktar/ }).click();
    // Tag tabloya eklendi (kaydetmeden; sayfadan ayrılınca kaybolur)
    await expect(page.getByLabel("Adres").last()).toHaveValue("DB200,WORD956");
  });
});

test.describe("tanım dosyası", () => {
  test("tanımlar dışa aktarılır; dolu kuruluma içe aktarma önizlemede engellenir", async ({ page }) => {
    await login(page);
    await page.goto("/definitions?tab=file");
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Tanımları dışa aktar" }).click()]);
    expect(dl.suggestedFilename()).toMatch(/^vmes-tanimlar-\d{8}-\d{4}\.json$/);
    const path = await dl.path();
    const doc = JSON.parse(await (await import("node:fs/promises")).readFile(path, "utf8"));
    expect(doc.format).toBe("vmes-tanimlar");

    await page.getByLabel("Tanım dosyası").setInputFiles(path);
    await expect(page.getByRole("cell", { name: "Makine", exact: true })).toBeVisible();
    await expect(page.getByText(/Kurulum boş değil/)).toBeVisible();
    await expect(page.getByRole("button", { name: "İçe aktar", exact: true })).toHaveCount(0);
  });

  test("makine dosyası dışa aktarılır ve PLC formuna yüklenir", async ({ page }) => {
    await login(page);
    await page.goto("/configurator");
    await page.getByRole("button", { name: "cnc-01" }).click();
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Dosyaya aktar" }).click()]);
    expect(dl.suggestedFilename()).toBe("vmes-makine-cnc-01.json");
    await page.getByLabel("Makine dosyası").setInputFiles(await dl.path());
    await expect(page.getByText("cnc-01 makinesinin dosyası yüklendi. Gözden geçirip kaydedin.")).toBeVisible();
    await expect(page.getByText(/tag ve bağlantı ayarları forma alındı/)).toBeVisible();
    await expect(page.getByText("Geçerli")).toBeVisible();
  });
});

test.describe("raporlar", () => {
  test("grafik türü URL'de saklanır, tablo görünümü ve tema çalışır", async ({ page }) => {
    await login(page);
    await page.goto("/reports?preset=today");
    await expect(page.getByRole("heading", { name: "OEE trendi" })).toBeVisible();
    await page.getByRole("radiogroup", { name: "OEE trendi grafik türü" }).getByRole("radio", { name: "Sütun" }).click();
    await expect(page).toHaveURL(/trend\.type=bar/);
    await page.reload();
    await expect(page.getByRole("radiogroup", { name: "OEE trendi grafik türü" }).getByRole("radio", { name: "Sütun" })).toHaveAttribute("aria-checked", "true");

    const production = page.locator("div.rounded-xl", { has: page.getByRole("heading", { name: "Üretim" }) });
    await production.getByRole("button", { name: "Tablo görünümü" }).click();
    await expect(production.getByRole("columnheader", { name: "Dönem" })).toBeVisible();

    // Tablo yalnızca kart ikonundan açılır; tür seçicide ikinci bir "Tablo" yok
    await expect(page.getByRole("radiogroup", { name: "Duruş nedenleri grafik türü" }).getByRole("radio", { name: "Tablo" })).toHaveCount(0);
    await page.getByRole("radiogroup", { name: "Kayıplar grafik türü" }).getByRole("radio", { name: "Halka" }).click();
    await expect(page).toHaveURL(/losses\.type=donut/);

    await page.getByRole("button", { name: /Tema:/ }).click(); // sistem → açık
    await page.getByRole("button", { name: /Tema:/ }).click(); // açık → koyu
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await page.getByRole("button", { name: /Tema:/ }).click(); // koyu → sistem
  });
});

test.describe("rapor filtreleri", () => {
  test("zaman aralığı düğmeleri ve özel aralık URL'yi günceller", async ({ page }) => {
    await login(page);
    await page.goto("/reports");
    const range = page.getByRole("radiogroup", { name: "Zaman aralığı" });
    await range.getByRole("radio", { name: "Dün", exact: true }).click();
    await expect(page).toHaveURL(/preset=yesterday/);
    await expect(range.getByRole("radio", { name: "Dün", exact: true })).toHaveAttribute("aria-checked", "true");

    // Dönem seçiliyken aralık değişince dönem varsayılana döner ve aralık kaybolmaz
    await page.getByRole("radiogroup", { name: "Dönem" }).getByRole("radio", { name: "Vardiya" }).click();
    await expect(page).toHaveURL(/group=shift/);
    await range.getByRole("radio", { name: "Son 7 gün" }).click();
    await expect(page).toHaveURL(/preset=last_7_days/);
    await expect(page).not.toHaveURL(/group=/);

    // Özel: alanlar dolu açılır (son 24 saat) ve değişiklik URL'ye yazılır
    await range.getByRole("radio", { name: "Özel" }).click();
    await expect(page).toHaveURL(/preset=custom/);
    await expect(page).toHaveURL(/[?&]from=/);
    await expect(page).toHaveURL(/[?&]to=/);
    await expect(page.getByLabel("Başlangıç")).not.toHaveValue("");
    await page.getByLabel("Başlangıç").fill("2026-10-19T08:00");
    await expect(page.getByLabel("Başlangıç")).toHaveValue("2026-10-19T08:00");
    await expect(page.getByLabel("Bitiş")).not.toHaveValue("");

    await range.getByRole("radio", { name: "Bugün" }).click();
    await expect(page).not.toHaveURL(/preset=/);
  });
});

test.describe("vardiya planı", () => {
  test("hücreler sürüklenerek seçilir ve düzen atanır", async ({ page, request }) => {
    const headers = { Authorization: `Bearer ${await apiToken(request)}` };
    const range = { start_date: "2030-01-01", end_date: "2030-01-03" };
    const patterns = await (await request.get("/api/work-patterns", { headers })).json();
    const twoShifts = patterns.find((p: { name: string }) => p.name === "2 vardiya");
    // Rapor verisini etkilememek için uzak bir ay; ilk satırın o günleri önce boşaltılır
    await login(page);
    await page.goto("/planning?month=2030-01");
    await expect(page.getByRole("heading", { name: "Vardiya planı" })).toBeVisible();
    const lineName = (await page.locator("tbody tr td.sticky .font-medium").first().textContent())!;
    const hierarchy = await (await request.get("/api/hierarchy", { headers })).json();
    const lineId = hierarchy.flatMap((a: { lines: { id: number; name: string }[] }) => a.lines).find((l: { name: string }) => l.name === lineName).id;
    await request.post("/api/line-plans/apply", { headers, data: { line_ids: [lineId], pattern_id: null, ...range } });
    await page.reload();

    const first = (await page.locator('[data-cell="0:0"]').boundingBox())!;
    const third = (await page.locator('[data-cell="0:2"]').boundingBox())!;
    await page.mouse.move(first.x + 5, first.y + 5);
    await page.mouse.down();
    await page.mouse.move(third.x + 5, third.y + 5, { steps: 4 });
    await page.mouse.up();
    await expect(page.getByLabel("Başlangıç")).toHaveValue(range.start_date);
    await expect(page.getByLabel("Bitiş")).toHaveValue(range.end_date);
    await page.getByLabel("Çalışma düzeni").selectOption({ label: "2 vardiya (Vardiya 1 + Vardiya 2)" });
    await page.getByRole("button", { name: "Uygula" }).click();
    await expect(page.getByLabel("Çalışma düzeni")).toHaveCount(0);
    await expect(page.locator('[data-cell="0:1"]')).toHaveAttribute("title", /2 vardiya/);
    await expect(page.locator('[data-cell="0:3"]')).not.toHaveAttribute("title", /2 vardiya/);

    // Seçilen üç gün o düzende (bitişik aynı düzenli kayıtla birleşmiş olabilir)
    const plans = await (await request.get(`/api/line-plans?line_id=${lineId}&from=2030-01-01&to=2030-01-03`, { headers })).json();
    expect(plans).toHaveLength(1);
    expect(plans[0].pattern_id).toBe(twoShifts.id);
    await request.post("/api/line-plans/apply", { headers, data: { line_ids: [lineId], pattern_id: null, ...range } });
  });
});

test.describe("formlar", () => {
  test("içeride basılıp dışarıda bırakılan fare formu kapatmaz; arka plana tıklamak kapatır", async ({ page }) => {
    // Sahada yaşandı: alandaki metni seçerken fare form dışına taşınca form (girilenlerle) kapanıyordu
    await login(page);
    await page.goto("/definitions?tab=reasons");
    await page.getByRole("button", { name: "Neden ekle" }).click();
    const dialog = page.locator("dialog[open]");
    await expect(dialog).toBeVisible();
    const name = dialog.getByLabel("Ad");
    await name.fill("Yarım kalan giriş");
    const box = (await name.boundingBox())!;
    await page.mouse.move(box.x + 10, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(5, 5, { steps: 5 });     // arka plana taşı
    await page.mouse.up();
    await expect(dialog).toBeVisible();
    await expect(name).toHaveValue("Yarım kalan giriş");
    await page.mouse.click(5, 5);                    // gerçek arka plan tıklaması
    await expect(page.locator("dialog[open]")).toHaveCount(0);
  });
});

test.describe("yan panel", () => {
  test("masaüstünde daraltılır, tercih saklanır, menü bağlantıları erişilebilir kalır", async ({ page }) => {
    await login(page);
    await page.getByRole("button", { name: "Menüyü daralt" }).click();
    await expect(page.getByRole("button", { name: "Menüyü genişlet" })).toHaveAttribute("aria-expanded", "false");
    await page.reload();
    await expect(page.getByRole("button", { name: "Menüyü genişlet" })).toBeVisible();
    await page.getByRole("link", { name: "Raporlar" }).click();
    await expect(page).toHaveURL(/\/reports/);
    await page.keyboard.press("[");
    await expect(page.getByRole("button", { name: "Menüyü daralt" })).toBeVisible();
  });
});

test.describe("yetkiler", () => {
  test("izleyici yalnızca izleme ekranlarını görür; korumalı sayfalar yönlendirilir", async ({ page, request }) => {
    const token = await apiToken(request);
    const headers = { Authorization: `Bearer ${token}` };
    const username = `e2e-viewer-${Date.now()}`;
    const created = await request.post("/api/users", { headers, data: { username, role: "viewer", password: "E2eViewer123" } });
    expect(created.ok()).toBeTruthy();
    const { id } = await created.json();
    try {
      await login(page, { username, password: "E2eViewer123" });
      const nav = page.getByRole("navigation", { name: "Ana menü" });
      await expect(nav.getByRole("link", { name: "Raporlar" })).toBeVisible();
      for (const hidden of ["Operatör ekranı", "PLC konfigüratörü", "Tanımlar", "Kullanıcılar"]) {
        await expect(nav.getByRole("link", { name: hidden })).toHaveCount(0);
      }
      await page.goto("/configurator");
      await expect(page).toHaveURL(/\/$/);
    } finally {
      await request.patch(`/api/users/${id}`, { headers, data: { is_active: false } });
    }
  });

  test("çıkış sonrası korumalı sayfa giriş ekranına yönlendirir", async ({ page }) => {
    await loginViaForm(page, ADMIN);
    await page.getByRole("button", { name: "Çıkış" }).click();
    await expect(page).toHaveURL(/\/login/);
    await page.goto("/reports");
    await expect(page).toHaveURL(/\/login/);
  });
});
