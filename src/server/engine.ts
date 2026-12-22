import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { createHash } from "node:crypto";
import path from "node:path";
import type { ExtractedSummary, TgClass } from "../lib/freight";

// FreightMVP (engine/) runs as a long-lived Python worker. One JSON line per
// request keeps analysis fast during bulk ingest and avoids per-item startup.
export type EngineRiskFlag = { code: string; message: string };
export type EngineResult = {
  label: TgClass;
  confidence: number;
  probability: number;
  reasons: string[];
  kind: string;
  closed: boolean;
  segments: number;
  international: boolean | null;
  internationalReason: string;
  extracted: ExtractedSummary & {
    vehicleLabel?: string;
    equipmentType?: string;
    truckCount?: number;
  };
  cargo: {
    name: string;
    hazardous: string;
    usage: string;
    questions: string[];
  } | null;
  riskFlags: EngineRiskFlag[];
  violations: string[];
  consistency: number;
  completeness: number;
  value: number;
  pValid: number;
  freshness: number;
  engineScore: number;
  simhash: string;
  version: string;
};
export type EngineInput = {
  id: string;
  text: string;
  publishedAt?: number;
  title?: string;
};
export type EngineInfo = {
  source: string;
  version: string;
  label: TgClass;
  confidence: number;
  kind: string;
  reasons: string[];
  riskFlags: EngineRiskFlag[];
  consistency: number;
  completeness: number;
  value: number;
  pValid: number;
  engineScore: number;
};

const BRIDGE =
  process.env.FREIGHT_ENGINE_BRIDGE ??
  path.resolve(process.cwd(), "engine", "bridge.py");
const PYTHON = process.env.PYTHON_BIN || "python3";
const BATCH_TIMEOUT_MS = Number(process.env.FREIGHT_ENGINE_TIMEOUT_MS) || 20000;
const CACHE_LIMIT = 1000;

type Pending = {
  resolve: (value: Record<string, unknown>) => void;
  reject: (error: Error) => void;
  timer: ReturnType<typeof setTimeout>;
};

const cache = new Map<string, EngineResult | null>();
let child: ChildProcessWithoutNullStreams | null = null;
let buffer = "";
let sequence = 0;
let reportedFailure = false;
const pending = new Map<number, Pending>();

function cacheKey(text: string, publishedAt?: number) {
  const day = publishedAt ? Math.floor(publishedAt / 86400000) : 0;
  return createHash("sha1").update(`${day}|${text}`).digest("hex");
}

function remember(key: string, value: EngineResult | null) {
  cache.set(key, value);
  if (cache.size > CACHE_LIMIT) {
    const first = cache.keys().next().value;
    if (first) cache.delete(first);
  }
}

function failAll(error: Error) {
  for (const [, request] of pending) {
    clearTimeout(request.timer);
    request.reject(error);
  }
  pending.clear();
  child = null;
  buffer = "";
}

function warnOnce(error: unknown) {
  if (reportedFailure) return;
  reportedFailure = true;
  console.warn(
    "[engine] FreightMVP worker unavailable, using built-in rules:",
    error instanceof Error ? error.message : String(error),
  );
}

function start() {
  if (child) return child;
  const process_ = spawn(PYTHON, [BRIDGE], {
    cwd: path.resolve(process.cwd(), "engine"),
    stdio: ["pipe", "pipe", "pipe"],
    env: {
      ...process.env,
      PYTHONIOENCODING: "utf-8",
      PYTHONUNBUFFERED: "1",
    },
  });
  child = process_;
  process_.stdout.setEncoding("utf8");
  process_.stdout.on("data", (chunk: string) => {
    buffer += chunk;
    let end = buffer.indexOf("\n");
    while (end >= 0) {
      const line = buffer.slice(0, end).trim();
      buffer = buffer.slice(end + 1);
      end = buffer.indexOf("\n");
      if (!line) continue;
      let message: Record<string, unknown>;
      try {
        message = JSON.parse(line) as Record<string, unknown>;
      } catch {
        continue;
      }
      const id = Number(message.id);
      const request = pending.get(id);
      if (!request) continue;
      pending.delete(id);
      clearTimeout(request.timer);
      request.resolve(message);
    }
  });
  process_.stderr.setEncoding("utf8");
  process_.stderr.on("data", (chunk: string) => {
    const text = chunk.trim();
    if (text) console.warn("[engine]", text.slice(0, 500));
  });
  process_.stdin.on("error", () =>
    failAll(new Error("FreightMVP stdin closed")),
  );
  process_.on("error", (error) => failAll(error));
  process_.on("exit", () => {
    if (child === process_) failAll(new Error("FreightMVP worker exited"));
  });
  return process_;
}

function requestEngine(
  payload: Record<string, unknown>,
  timeout = BATCH_TIMEOUT_MS,
): Promise<Record<string, unknown>> {
  return new Promise((resolve, reject) => {
    const worker = start();
    const id = ++sequence;
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error("FreightMVP worker timed out"));
      // A stuck worker cannot be trusted; restart it on the next request.
      if (child === worker) {
        worker.kill();
        failAll(new Error("FreightMVP worker restarted"));
      }
    }, timeout);
    pending.set(id, { resolve, reject, timer });
    worker.stdin.write(JSON.stringify({ ...payload, id }) + "\n", (error) => {
      if (!error) return;
      const request = pending.get(id);
      if (!request) return;
      pending.delete(id);
      clearTimeout(request.timer);
      reject(error);
    });
  });
}

function normalize(raw: Record<string, unknown>): EngineResult | null {
  if (!raw || raw.ok !== true) return null;
  const label = String(raw.label || "");
  if (
    !["DEMAND_SHIPPER", "DEMAND_BROKER", "SUPPLY_OR_OTHER", "NON_FA"].includes(
      label,
    )
  )
    return null;
  const extracted = (raw.extracted || {}) as EngineResult["extracted"];
  return {
    label: label as TgClass,
    confidence: Number(raw.confidence) || 0,
    probability: Number(raw.probability) || 0,
    reasons: Array.isArray(raw.reasons) ? raw.reasons.map(String) : [],
    kind: String(raw.kind || ""),
    closed: raw.closed === true,
    segments: Number(raw.segments) || 0,
    international:
      raw.international === true || raw.international === false
        ? raw.international
        : null,
    internationalReason: String(raw.internationalReason || ""),
    extracted: {
      origin: String(extracted.origin || ""),
      originText: String(extracted.originText || ""),
      originCountry: String(extracted.originCountry || ""),
      destination: String(extracted.destination || ""),
      destinationText: String(extracted.destinationText || ""),
      destinationCountry: String(extracted.destinationCountry || ""),
      commodity: String(extracted.commodity || ""),
      commodityText: String(extracted.commodityText || ""),
      quantityT:
        typeof extracted.quantityT === "number" ? extracted.quantityT : null,
      containers:
        typeof extracted.containers === "number" ? extracted.containers : null,
      mode: String(extracted.mode || ""),
      incoterm: String(extracted.incoterm || ""),
      hsCode: String(extracted.hsCode || ""),
      phones: Array.isArray(extracted.phones)
        ? extracted.phones.map(String)
        : [],
      international: extracted.international === true,
      internationalReason: String(extracted.internationalReason || ""),
      issuerName: String(extracted.issuerName || ""),
      ...(extracted.vehicleLabel
        ? { vehicleLabel: extracted.vehicleLabel }
        : {}),
      ...(extracted.equipmentType
        ? { equipmentType: extracted.equipmentType }
        : {}),
      ...(typeof extracted.truckCount === "number"
        ? { truckCount: extracted.truckCount }
        : {}),
    },
    cargo:
      raw.cargo && typeof raw.cargo === "object"
        ? (raw.cargo as EngineResult["cargo"])
        : null,
    riskFlags: Array.isArray(raw.riskFlags)
      ? (raw.riskFlags as EngineRiskFlag[])
      : [],
    violations: Array.isArray(raw.violations) ? raw.violations.map(String) : [],
    consistency: Number(raw.consistency) || 0,
    completeness: Number(raw.completeness) || 0,
    value: Number(raw.value) || 0,
    pValid: Number(raw.pValid) || 0,
    freshness: Number(raw.freshness) || 0,
    engineScore: Number(raw.engineScore) || 0,
    simhash: String(raw.simhash || ""),
    version: String(raw.version || ""),
  };
}

/** Analyze texts with the FreightMVP engine. Missing results mean the worker
 * is unavailable; callers fall back to the built-in rules. */
export async function analyzeBatch(
  items: EngineInput[],
): Promise<Map<string, EngineResult>> {
  const results = new Map<string, EngineResult>();
  // Identical texts are sent once and their result is copied to every id.
  const missing = new Map<
    string,
    { key: string; item: EngineInput; ids: string[] }
  >();
  for (const item of items) {
    if (!item.text || !item.text.trim()) continue;
    const key = cacheKey(item.text, item.publishedAt);
    if (cache.has(key)) {
      const cached = cache.get(key);
      if (cached) results.set(item.id, cached);
      continue;
    }
    const group = missing.get(key);
    if (group) group.ids.push(item.id);
    else missing.set(key, { key, item, ids: [item.id] });
  }
  if (!missing.size) return results;
  try {
    const groups = [...missing.values()];
    const response = await requestEngine(
      {
        op: "analyze",
        items: groups.map(({ item }) => ({
          id: item.id,
          text: item.text,
          publishedAt: item.publishedAt,
          title: item.title,
        })),
      },
      Math.max(BATCH_TIMEOUT_MS, groups.length * 150),
    );
    const rawResults = (response.results || {}) as Record<
      string,
      Record<string, unknown>
    >;
    for (const { key, item, ids } of groups) {
      const parsed = normalize(rawResults[item.id]);
      if (!parsed) continue;
      remember(key, parsed);
      for (const id of ids) results.set(id, parsed);
    }
    reportedFailure = false;
  } catch (error) {
    warnOnce(error);
  }
  return results;
}

/** Compact engine facts stored in Analysis for the item details panel. */
export function engineInfo(result: EngineResult): EngineInfo {
  return {
    source: "FreightMVP",
    version: result.version,
    label: result.label,
    confidence: result.confidence,
    kind: result.kind,
    reasons: result.reasons.slice(0, 6),
    riskFlags: result.riskFlags,
    consistency: result.consistency,
    completeness: result.completeness,
    value: result.value,
    pValid: result.pValid,
    engineScore: result.engineScore,
  };
}

export async function engineStatus() {
  try {
    const response = await requestEngine({ op: "ping" }, 5000);
    reportedFailure = false;
    return { available: response.ok === true, ...(response.engine as object) };
  } catch (error) {
    warnOnce(error);
    return { available: false };
  }
}
