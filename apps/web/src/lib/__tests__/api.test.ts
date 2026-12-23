import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getAccessToken, onAuthChange, refreshSession } from "../api";

const token = (access: string) => ({ access_token: access, expires_in: 900, user: { id: 1, username: "u", display_name: null, role: "viewer" } });
const json = (status: number, body: unknown = {}) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("refreshSession", () => {
  const lockNames: string[] = [];

  beforeEach(() => {
    lockNames.length = 0;
    vi.stubGlobal("navigator", { locks: { request: (name: string, fn: () => Promise<unknown>) => (lockNames.push(name), fn()) } });
  });
  afterEach(() => vi.unstubAllGlobals());

  it("başarılı yenilemede oturumu kurar; istek sekmeler arası kilit içinde yapılır", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(200, token("a1"))));
    expect((await refreshSession())?.access_token).toBe("a1");
    expect(getAccessToken()).toBe("a1");
    expect(lockNames).toEqual(["vmes-auth-refresh"]);
  });

  it("API geçici olarak yanıt vermezse (5xx/ağ hatası) oturumu kapatmaz", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(200, token("a2"))));
    await refreshSession();
    const changes: (string | null)[] = [];
    const off = onAuthChange((_, t) => changes.push(t));

    vi.stubGlobal("fetch", vi.fn(async () => json(502)));
    expect(await refreshSession()).toBeNull();
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));
    expect(await refreshSession()).toBeNull();

    expect(getAccessToken()).toBe("a2");
    expect(changes).toEqual([]);
    off();
  });

  it("sunucu oturumu reddederse (401) oturumu kapatır", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(200, token("a3"))));
    await refreshSession();
    vi.stubGlobal("fetch", vi.fn(async () => json(401, { detail: "Oturum süresi doldu" })));
    expect(await refreshSession()).toBeNull();
    expect(getAccessToken()).toBeNull();
  });

  it("aynı sekmede eşzamanlı çağrılar tek isteği paylaşır", async () => {
    const fetchMock = vi.fn(async () => json(200, token("a4")));
    vi.stubGlobal("fetch", fetchMock);
    const [a, b] = await Promise.all([refreshSession(), refreshSession()]);
    expect(a).toBe(b);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
