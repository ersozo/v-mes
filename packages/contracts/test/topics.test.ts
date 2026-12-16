import { describe, expect, it } from "vitest";
import { heartbeatTopic, parseTopic, statusTopic, SUBSCRIPTIONS, telemetryTopic } from "../src/index.js";

describe("UNS topic'leri", () => {
  const path = { site: "buzdolabi", area: "mekanik-1", machine: "yp-01" };

  it("telemetri topic'i üretir ve geri çözümler", () => {
    const t = telemetryTopic(path);
    expect(t).toBe("buzdolabi/mekanik-1/yp-01/telemetry");
    expect(parseTopic(t)).toEqual({ kind: "telemetry", ...path });
  });

  it("status ve heartbeat topic'lerini çözümler", () => {
    expect(statusTopic(path)).toBe("buzdolabi/mekanik-1/yp-01/status");
    expect(parseTopic("a/b/c/status")).toEqual({ kind: "status", site: "a", area: "b", machine: "c" });
    expect(heartbeatTopic("buzdolabi", "edge-01")).toBe("buzdolabi/_edge/edge-01/heartbeat");
    expect(parseTopic(heartbeatTopic("buzdolabi", "edge-01"))).toEqual({ kind: "heartbeat", site: "buzdolabi", edgeId: "edge-01" });
  });

  it.each([
    "buzdolabi/a/telemetry",
    "buzdolabi/a/b/c/telemetry",
    "factory/a/b/c/telemetry",
    "Buzdolabi/a/b/telemetry",
    "buzdolabi/A/b/telemetry",
    "buzdolabi/a b/b/telemetry",
    "buzdolabi/a/b/other",
    "buzdolabi/-a/b/telemetry",
    "buzdolabi/_edge/Edge/heartbeat",
    "buzdolabi/_edge/edge-01/telemetry",
    "buzdolabi/a/edge-01/heartbeat",
    "_edge/edge-01/heartbeat",
  ])("geçersiz topic'i reddeder: %s", (topic) => {
    expect(parseTopic(topic)).toBeNull();
  });

  it("geçersiz slug ile topic üretmez", () => {
    expect(() => telemetryTopic({ ...path, machine: "YP 01" })).toThrow();
    expect(() => telemetryTopic({ ...path, site: "_edge" })).toThrow();
    expect(() => heartbeatTopic("Buzdolabi", "edge-01")).toThrow();
  });

  it("abonelik kalıpları beklenen biçimde", () => {
    expect(SUBSCRIPTIONS).toEqual({
      telemetry: "+/+/+/telemetry",
      status: "+/+/+/status",
      heartbeat: "+/_edge/+/heartbeat",
    });
  });
});
