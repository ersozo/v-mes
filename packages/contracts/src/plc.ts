// PLC bağlantı ve tag tanımları (v1: Siemens S7, yalnızca DB adresleri).
//
// Adres sözdizimi node-red-contrib-s7 ile uyumludur:
//   DB<no>,<TİP><bayt>[.<bit>]     ör. DB1,DINT0   DB1,X8.0   DB1,REAL12
//   DB<no>,<TİP><bayt>.<adet>      dizi (yalnızca alarm bitleri): ör. DB10,WORD0.32 → 32 word
// LREAL (64 bit kayan nokta) node-red-contrib-s7'de yoktur: akışta 8 baytlık dizi olarak okunup
// normalize fonksiyonunda çözülür (apps/api/mes_api/flows/generator.py).
// S7-1200/1500'de okunan DB'lerde "Optimized block access" KAPALI olmalıdır.

import { z } from "zod";

export const TAG_NAME_PATTERN = /^[a-z][a-z0-9_]{0,63}$/;

/** Desteklenen veri tipleri. Uzun ve kısa yazımlar aynı tipe eşlenir. */
const TYPE_ALIASES = {
  X: "X",
  B: "BYTE",
  BYTE: "BYTE",
  I: "INT",
  INT: "INT",
  W: "WORD",
  WORD: "WORD",
  DI: "DINT",
  DINT: "DINT",
  DW: "DWORD",
  DWORD: "DWORD",
  R: "REAL",
  REAL: "REAL",
  LR: "LREAL",
  LREAL: "LREAL",
} as const;

export type S7DataType = (typeof TYPE_ALIASES)[keyof typeof TYPE_ALIASES];

const TYPE_SIZE: Record<S7DataType, number> = {
  X: 1,
  BYTE: 1,
  INT: 2,
  WORD: 2,
  DINT: 4,
  DWORD: 4,
  REAL: 4,
  LREAL: 8,
};

export interface S7Address {
  db: number;
  type: S7DataType;
  /** Bayt ofseti */
  offset: number;
  /** Yalnızca X tipinde (0–7) */
  bit?: number;
  /** Dizi uzunluğu (2–MAX_ARRAY_LENGTH); yalnızca X dışı tiplerde. Tek değerde yoktur. */
  count?: number;
}

export const MAX_ARRAY_LENGTH = 256;

const ADDRESS_RE = /^DB(\d{1,5}),([A-Z]+)(\d{1,5})(?:\.(\d{1,3}))?$/;

export type ParseResult<T> = { ok: true; value: T } | { ok: false; error: string };

export function parseS7Address(input: string): ParseResult<S7Address> {
  const m = ADDRESS_RE.exec(input.trim().toUpperCase());
  if (!m) {
    return { ok: false, error: `"${input}" geçerli bir S7 DB adresi değil (ör. DB1,DINT0 veya DB1,X8.0)` };
  }
  const [, dbStr, typeStr, offsetStr, bitStr] = m as unknown as [string, string, string, string, string | undefined];
  const type = (TYPE_ALIASES as Record<string, S7DataType>)[typeStr];
  if (!type) {
    return { ok: false, error: `Desteklenmeyen tip "${typeStr}". Desteklenenler: X, BYTE, INT, WORD, DINT, DWORD, REAL, LREAL` };
  }
  const db = Number(dbStr);
  const offset = Number(offsetStr);
  if (db < 1 || db > 65535) return { ok: false, error: "DB numarası 1–65535 arasında olmalı" };
  if (offset > 65535) return { ok: false, error: "Bayt ofseti 0–65535 arasında olmalı" };

  if (type === "X") {
    if (bitStr === undefined) return { ok: false, error: "X (bit) tipi için bit numarası gerekli (ör. DB1,X8.0)" };
    const bit = Number(bitStr);
    if (bitStr.length > 1 || bit > 7) return { ok: false, error: "Bit numarası 0–7 arasında olmalı" };
    return { ok: true, value: { db, type, offset, bit } };
  }
  if (bitStr !== undefined) {
    // node-red-contrib-s7 sözdiziminde X dışı tiplerde ".n" dizi uzunluğudur
    const count = Number(bitStr);
    if (count < 2 || count > MAX_ARRAY_LENGTH) {
      return { ok: false, error: `Dizi uzunluğu 2–${MAX_ARRAY_LENGTH} arasında olmalı (ör. DB10,WORD0.32)` };
    }
    return { ok: true, value: { db, type, offset, count } };
  }
  return { ok: true, value: { db, type, offset } };
}

/** Adresi kanonik (uzun) biçime çevirir: "db1,di4" → "DB1,DINT4". */
export function formatS7Address(a: S7Address): string {
  if (a.type === "X") return `DB${a.db},X${a.offset}.${a.bit}`;
  return `DB${a.db},${a.type}${a.offset}${a.count ? `.${a.count}` : ""}`;
}

/** Adresin kapladığı bayt aralığı [başlangıç, bitiş) — çakışma kontrolü için. */
export function addressByteRange(a: S7Address): [number, number] {
  return [a.offset, a.offset + TYPE_SIZE[a.type] * (a.count ?? 1)];
}

/**
 * WinCC alarm tetik biti → mutlak bit adresi (ARCHITECTURE §14.2 "Alarm bitleri").
 * Tetik tag'i `startByte`'ta başlayan word (dizisi) ise n. bit: word n div 16, word içi bit k = n mod 16;
 * Siemens word'ünde yüksek bayt önce geldiği için k < 8 bir sonraki bayttadır.
 * Dönüş: `bayt * 8 + bit` (DB içinde).
 */
export function wordBitToByteBit(startByte: number, n: number): number {
  const word = Math.floor(n / 16);
  const k = n % 16;
  const byte = startByte + 2 * word + (k < 8 ? 1 : 0);
  return byte * 8 + (k % 8);
}

// ---------------------------------------------------------------------------
// Tag tanımları
// ---------------------------------------------------------------------------

export const TAG_ROLES = ["total_count", "scrap_count", "running", "state_code", "fault_code", "alarm_bits", "process"] as const;
export type TagRole = (typeof TAG_ROLES)[number];

/** Bir makinedeki alarm tag'lerinin toplam word sayısı sınırı. */
export const MAX_ALARM_WORDS = 256;

/** Bir makinede en fazla bir kez kullanılabilen roller. */
const SINGLE_ROLES: ReadonlySet<TagRole> = new Set(["total_count", "scrap_count", "running", "state_code", "fault_code"]);

/**
 * Rol ↔ tip uyumluluğu.
 * Sayaçlar için INT/BYTE kabul edilmez: işaretli/küçük sayaçlar sık taşar ve taşma
 * negatif değere düştüğünde sıfırlanmadan ayırt edilemez.
 */
const ROLE_TYPES: Record<TagRole, ReadonlySet<S7DataType>> = {
  /** LREAL: tam sayı değerli sayaçlar (2⁵³'e kadar kayıpsız); akışta en yakın tam sayıya yuvarlanır. */
  total_count: new Set(["DINT", "DWORD", "WORD", "LREAL"]),
  scrap_count: new Set(["DINT", "DWORD", "WORD", "LREAL"]),
  running: new Set(["X", "BYTE", "INT", "WORD", "DINT"]),
  state_code: new Set(["BYTE", "INT", "WORD", "DINT", "DWORD"]),
  /** Arıza kodu (0 = arıza yok): yalnızca duruş nedenini belirler, çalışma durumunu etkilemez (ARCHITECTURE §14.2). */
  fault_code: new Set(["BYTE", "INT", "WORD", "DINT"]),
  /** Alarm bitleri (WinCC discrete alarms tetik tag'i): word veya word dizisi; birden çok olabilir (§14.2). */
  alarm_bits: new Set(["INT", "WORD"]),
  process: new Set(["X", "BYTE", "INT", "WORD", "DINT", "DWORD", "REAL", "LREAL"]),
};

/**
 * İstasyon sinyalleri: seri istasyonlu makinelerde istasyon bazlı (darboğaz) analiz için.
 * Rolden bağımsızdır (ör. son istasyonun koşu biti aynı zamanda makinenin "running" tag'i olabilir);
 * istasyon bilgisi OEE hesabını etkilemez.
 */
export const STATION_SIGNALS = ["running"] as const;
export type StationSignal = (typeof STATION_SIGNALS)[number];
const STATION_SIGNAL_TYPES: Record<StationSignal, ReadonlySet<S7DataType>> = {
  running: new Set(["X"]),
};
export const MAX_STATION = 99;

export const tagDefinitionSchema = z
  .object({
    name: z.string().regex(TAG_NAME_PATTERN, "tag adı küçük harfle başlamalı; yalnızca a-z, 0-9 ve _ (en fazla 64)"),
    address: z.string().min(1),
    role: z.enum(TAG_ROLES),
    unit: z.string().max(16).optional(),
    station: z.number().int().min(1).max(MAX_STATION, `istasyon numarası 1–${MAX_STATION} arasında olmalı`).optional(),
    station_signal: z.enum(STATION_SIGNALS).optional(),
  })
  .superRefine((tag, ctx) => {
    const parsed = parseS7Address(tag.address);
    if (!parsed.ok) {
      ctx.addIssue({ code: "custom", path: ["address"], message: parsed.error });
      return;
    }
    const allowed = ROLE_TYPES[tag.role];
    if (parsed.value.count !== undefined && tag.role !== "alarm_bits") {
      ctx.addIssue({
        code: "custom",
        path: ["address"],
        message: `"${tag.name}": dizi adresi (".${parsed.value.count}") yalnızca "alarm_bits" rolünde kullanılabilir`,
      });
    }
    if (!allowed.has(parsed.value.type)) {
      ctx.addIssue({
        code: "custom",
        path: ["address"],
        message: `"${tag.name}": "${tag.role}" rolü için ${parsed.value.type} tipi uygun değil. Uygun tipler: ${[...allowed].join(", ")}`,
      });
    }
    if ((tag.station === undefined) !== (tag.station_signal === undefined)) {
      ctx.addIssue({ code: "custom", path: ["station"], message: "istasyon numarası ve istasyon sinyali birlikte verilmeli" });
    } else if (tag.station !== undefined && tag.station_signal !== undefined) {
      const types = STATION_SIGNAL_TYPES[tag.station_signal];
      if (!types.has(parsed.value.type)) {
        ctx.addIssue({
          code: "custom",
          path: ["station_signal"],
          message:
            `"${tag.name}": İstasyon sütunu istasyonun koşu biti içindir ve ${[...types].join("/")} (bit) tipinde olmalı; ` +
            `${parsed.value.type} tipi uygun değil. Bu tag koşu biti değilse İstasyon kutusunu boşaltın.`,
        });
      }
    }
  });
export type TagDefinition = z.infer<typeof tagDefinitionSchema>;

export const tagListSchema = z
  .array(tagDefinitionSchema)
  .min(1, "en az bir tag tanımlanmalı")
  .max(256, "en fazla 256 tag")
  .superRefine((tags, ctx) => {
    const names = new Map<string, number>();
    const roles = new Map<TagRole, number>();
    const stationSignals = new Set<string>();
    let alarmWords = 0;
    tags.forEach((tag, i) => {
      if (tag.role === "alarm_bits") {
        const a = parseS7Address(tag.address);
        alarmWords += a.ok ? (a.value.count ?? 1) : 0;
        if (alarmWords > MAX_ALARM_WORDS) {
          ctx.addIssue({ code: "custom", path: [i, "address"], message: `alarm tag'leri toplamda en fazla ${MAX_ALARM_WORDS} word olabilir` });
        }
      }
      if (tag.station !== undefined && tag.station_signal !== undefined) {
        const key = `${tag.station}/${tag.station_signal}`;
        if (stationSignals.has(key)) {
          ctx.addIssue({
            code: "custom",
            path: [i, "station"],
            message: `${tag.station}. istasyonun "${tag.station_signal}" sinyali birden fazla kez tanımlanmış`,
          });
        }
        stationSignals.add(key);
      }
      if (names.has(tag.name)) {
        ctx.addIssue({ code: "custom", path: [i, "name"], message: `"${tag.name}" adı birden fazla kez kullanılmış` });
      }
      names.set(tag.name, i);
      if (SINGLE_ROLES.has(tag.role)) {
        if (roles.has(tag.role)) {
          ctx.addIssue({ code: "custom", path: [i, "role"], message: `"${tag.role}" rolü bir makinede yalnızca bir kez kullanılabilir` });
        }
        roles.set(tag.role, i);
      }
    });
  });

export const STATE_SOURCES = ["tag", "counter"] as const;
export const SCRAP_SOURCES = ["plc", "manual"] as const;
export type StateSource = (typeof STATE_SOURCES)[number];
export type ScrapSource = (typeof SCRAP_SOURCES)[number];

export interface MachineTagRequirements {
  stateSource: StateSource;
  scrapSource: ScrapSource;
}

/** Makinenin durum/hurda kaynağı seçimine göre zorunlu rollerin varlığını kontrol eder. */
export function checkRequiredRoles(tags: readonly TagDefinition[], req: MachineTagRequirements): string[] {
  const roles = new Set(tags.map((t) => t.role));
  const errors: string[] = [];
  if (!roles.has("total_count")) {
    errors.push('"total_count" rolünde bir tag zorunludur');
  }
  if (req.stateSource === "tag" && !roles.has("running") && !roles.has("state_code")) {
    errors.push('Durum kaynağı "tag" seçildiğinde "running" veya "state_code" rolünde bir tag gerekir');
  }
  if (req.scrapSource === "plc" && !roles.has("scrap_count")) {
    errors.push('Hurda kaynağı "plc" seçildiğinde "scrap_count" rolünde bir tag gerekir');
  }
  return errors;
}

/** Aynı DB içinde bayt aralıkları çakışan tag çiftleri (uyarı amaçlı; bitler aynı baytı paylaşabilir). */
export function findOverlappingTags(tags: readonly TagDefinition[]): Array<[string, string]> {
  const parsed = tags.flatMap((t) => {
    const r = parseS7Address(t.address);
    return r.ok ? [{ name: t.name, a: r.value }] : [];
  });
  const overlaps: Array<[string, string]> = [];
  for (let i = 0; i < parsed.length; i++) {
    for (let j = i + 1; j < parsed.length; j++) {
      const x = parsed[i]!;
      const y = parsed[j]!;
      if (x.a.db !== y.a.db) continue;
      if (x.a.type === "X" && y.a.type === "X") {
        if (x.a.offset === y.a.offset && x.a.bit === y.a.bit) overlaps.push([x.name, y.name]);
        continue;
      }
      const [xs, xe] = addressByteRange(x.a);
      const [ys, ye] = addressByteRange(y.a);
      if (xs < ye && ys < xe) overlaps.push([x.name, y.name]);
    }
  }
  return overlaps;
}

// ---------------------------------------------------------------------------
// Bağlantı ayarları
// ---------------------------------------------------------------------------

const HOSTNAME_RE = /^(?=.{1,253}$)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*$/;

export const plcConnectionSchema = z.object({
  protocol: z.literal("s7").default("s7"),
  host: z.string().regex(HOSTNAME_RE, "geçerli bir IP adresi veya host adı girin"),
  port: z.number().int().min(1).max(65535).default(102),
  /** S7-1200/1500: rack 0, slot 1 (S7-300: slot 2) */
  rack: z.number().int().min(0).max(7).default(0),
  slot: z.number().int().min(0).max(31).default(1),
  poll_ms: z.number().int().min(100).max(60000).default(1000),
});
export type PlcConnection = z.infer<typeof plcConnectionSchema>;

export const machinePlcConfigSchema = plcConnectionSchema.extend({
  tags: tagListSchema,
});
export type MachinePlcConfig = z.infer<typeof machinePlcConfigSchema>;
