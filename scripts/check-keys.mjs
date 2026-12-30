#!/usr/bin/env node
// Check which API keys are active. The key is read from a local file or the
// environment, and it is never printed.
//
// Usage:
//   node scripts/check-keys.mjs                    (reads keys.local.json)
//   node scripts/check-keys.mjs path/to/keys.json
//   node scripts/check-keys.mjs --chat             (also sends a tiny request)
//
// keys.local.json (keep it out of git; it is already in .gitignore):
// {
//   "gonka":       { "keys": ["KEY"] },
//   "jarvis":      { "keys": ["KEY1", "KEY2", "KEY3"] },
//   "mixroute":    { "keys": ["KEY1", "KEY2", "KEY3"] },
//   "asari":       { "keys": ["KEY"] },
//   "novita":      { "keys": ["KEY"] },
//   "nvidia":      { "keys": ["KEY1", "KEY2"] },
//   "morph":       { "keys": ["KEY"] },
//   "inception":   { "keys": ["KEY"] },
//   "freeai":      { "keys": ["KEY"] },
//   "bluesminds":  { "keys": ["KEY"] },
//   "tokenrouter": { "keys": ["KEY"] },
//   "baseten":     { "keys": ["KEY"] },
//   "serper":      { "keys": ["KEY"] }
// }
//
// Optional per service: "baseUrl" and "model" override the defaults.
// Optional per key: a string or { "key": "...", "label": "..." }.
// Env fallback: GONKA_API_KEY, JARVIS_KEY_1..3, JARVIS_API_KEY,
// MIXROUTE_API_KEY, ASARI_API_KEY, NOVITA_API_KEY, NVIDIA_API_KEY,
// MORPH_API_KEY, INCEPTION_API_KEY, FREEAI_API_KEY, BLUESMINDS_API_KEY,
// TOKENROUTER_API_KEY, BASETEN_API_KEY, SERPER_API_KEY.
// A single env var can hold several keys separated by a comma.

import { readFile } from "node:fs/promises";

const SERVICES = {
  gonka: {
    kind: "openai",
    baseUrl: "https://hskyauefqcgbvgvxkluj.supabase.co/functions/v1/gonka",
    model: "",
  },
  jarvis: {
    kind: "openai",
    baseUrl: "https://jarvisai.to/v1",
    model: "gpt-6-astra",
  },
  mixroute: {
    kind: "openai",
    baseUrl: "https://api.mixroute.ai/v1",
    model: "gpt-4.1-mini",
  },
  asari: {
    kind: "openai",
    baseUrl: "https://api.asari.ai/v1",
    model: "deepseek-v4.1-flash-1214",
  },
  novita: {
    kind: "openai",
    baseUrl: "https://api.novita.ai/v3/openai",
    model: "deepseek/deepseek-v4.1-flash-1214",
  },
  nvidia: {
    kind: "openai",
    baseUrl: "https://integrate.api.nvidia.com/v1",
    model: "nvidia/nemotron-3.5-lightning-30b-a3b",
  },
  morph: {
    kind: "openai",
    baseUrl: "https://api.morphllm.com/v1",
    model: "morph-v3-fast",
  },
  inception: {
    kind: "openai",
    baseUrl: "https://api.inceptionlabs.ai/v1",
    model: "mercury-3",
  },
  freeai: {
    kind: "openai",
    baseUrl: "https://api.freeaiapikey.com/v1",
    model: "openai/gpt-6-sol",
  },
  bluesminds: {
    kind: "openai",
    baseUrl: "https://api.bluesminds.com/v1",
    model: "nvidia/nemotron-3.5-lightning-30b-a3b",
  },
  tokenrouter: {
    kind: "openai",
    baseUrl: "https://api.tokenrouter.com/v1",
    model: "deepseek/deepseek-v4.1-flash-1214-free",
  },
  baseten: {
    kind: "openai",
    baseUrl: "https://inference.baseten.co/v1",
    model: "openai/gpt-oss-120b",
  },
  serper: {
    kind: "serper",
    url: "https://google.serper.dev/search",
  },
  databricks: {
    kind: "databricks",
    baseUrl: "",
  },
};

const TIMEOUT_MS = 25000;

function parseArgs(argv) {
  let file = "keys.local.json";
  let chat = false;
  for (const arg of argv) {
    if (arg === "--chat") chat = true;
    else if (!arg.startsWith("-")) file = arg;
  }
  return { file, chat };
}

function fromEnv() {
  const out = {};
  const add = (service, raw) => {
    if (!raw) return;
    for (const key of String(raw).split(/[\s,]+/)) {
      if (!key.trim()) continue;
      out[service] ??= { keys: [] };
      out[service].keys.push(key.trim());
    }
  };
  add("gonka", process.env.GONKA_API_KEY);
  add("jarvis", process.env.JARVIS_API_KEY);
  for (const name of ["JARVIS_KEY_1", "JARVIS_KEY_2", "JARVIS_KEY_3"]) {
    add("jarvis", process.env[name]);
  }
  for (const name of [
    "MIXROUTE_API_KEY",
    "ASARI_API_KEY",
    "NOVITA_API_KEY",
    "NVIDIA_API_KEY",
    "MORPH_API_KEY",
    "INCEPTION_API_KEY",
    "FREEAI_API_KEY",
    "BLUESMINDS_API_KEY",
  ]) {
    add(name.replace(/_API_KEY$/, "").toLowerCase(), process.env[name]);
  }
  add("tokenrouter", process.env.TOKENROUTER_API_KEY);
  add("baseten", process.env.BASETEN_API_KEY);
  add("serper", process.env.SERPER_API_KEY);
  add("databricks", process.env.DATABRICKS_API_KEY);
  if (out.databricks && process.env.DATABRICKS_HOST) {
    out.databricks.baseUrl = process.env.DATABRICKS_HOST;
  }
  return out;
}

function normalizeKeys(list) {
  if (!Array.isArray(list)) return [];
  return list
    .map((item) =>
      typeof item === "string"
        ? { key: item.trim(), label: "" }
        : {
            key: String(item?.key ?? "").trim(),
            label: String(item?.label ?? "").trim(),
          },
    )
    .filter((item) => item.key.length > 0);
}

async function readKeys(file) {
  let raw;
  try {
    raw = await readFile(file, "utf8");
  } catch {
    return { source: "env", config: fromEnv() };
  }
  let parsed;
  try {
    parsed = JSON.parse(raw);
  } catch {
    throw new Error(`فایل ${file} JSON معتبر نیست.`);
  }
  const config = {};
  for (const [service, value] of Object.entries(parsed || {})) {
    if (!SERVICES[service]) {
      console.error(`سرویس ناشناخته در فایل: ${service} (نادیده گرفته شد)`);
      continue;
    }
    config[service] = {
      ...value,
      keys: normalizeKeys(value?.keys ?? []),
    };
  }
  return { source: file, config };
}

function result(state, note) {
  return { state, note };
}

async function checkOpenAi(service, baseUrl, key, model, chat) {
  const auth = { Authorization: `Bearer ${key}` };
  if (chat) {
    if (!model) return result("unknown", "مدل تعیین نشده است");
    const res = await fetch(`${baseUrl}/chat/completions`, {
      method: "POST",
      headers: { ...auth, "Content-Type": "application/json" },
      body: JSON.stringify({
        model,
        messages: [{ role: "user", content: "Reply with: OK" }],
        max_tokens: 8,
        stream: false,
      }),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    await res.arrayBuffer().catch(() => {});
    return mapStatus(res.status);
  }
  const res = await fetch(`${baseUrl}/models`, {
    headers: auth,
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
  await res.arrayBuffer().catch(() => {});
  if (res.ok) return result("active", "کلید پذیرفته شد");
  if (res.status === 404 && model) {
    return checkOpenAi(service, baseUrl, key, model, true);
  }
  return mapStatus(res.status);
}

async function checkDatabricks(host, key) {
  const base = String(host || "")
    .trim()
    .replace(/\/+$/, "");
  if (!base) return result("unknown", "نشانی DATABRICKS_HOST تعیین نشده است");
  const root = /^https?:\/\//i.test(base) ? base : `https://${base}`;
  const res = await fetch(`${root}/api/2.0/serving-endpoints`, {
    headers: { Authorization: `Bearer ${key}` },
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
  if (!res.ok) {
    await res.arrayBuffer().catch(() => {});
    return mapStatus(res.status);
  }
  const payload = await res.json().catch(() => ({}));
  const endpoints = Array.isArray(payload?.endpoints) ? payload.endpoints : [];
  const ready = endpoints
    .filter(
      (endpoint) =>
        String(endpoint?.state?.ready || "").toUpperCase() === "READY",
    )
    .map((endpoint) => String(endpoint?.name || ""))
    .filter(Boolean);
  const names = endpoints
    .map((endpoint) => String(endpoint?.name || ""))
    .filter(Boolean);
  return result(
    "active",
    `کلید پذیرفته شد؛ ${ready.length} مدل آماده: ${ready.join("، ") || names.join("، ") || "بدون مدل"}`,
  );
}

async function checkSerper(url, key) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "X-API-KEY": key, "Content-Type": "application/json" },
    body: JSON.stringify({ q: "test", num: 1 }),
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
  await res.arrayBuffer().catch(() => {});
  return mapStatus(res.status);
}

function mapStatus(status) {
  if (status >= 200 && status < 300) return result("active", "کلید پذیرفته شد");
  if (status === 401 || status === 403)
    return result("inactive", `رد شد (کد ${status})`);
  if (status === 402)
    return result(
      "limited",
      "کلید معتبر است، اما اعتبار حساب تمام است (کد 402)",
    );
  if (status === 429)
    return result("limited", "محدودیت تعداد درخواست (کد 429)");
  return result("unknown", `پاسخ نامعمول (کد ${status})`);
}

const LABELS = {
  active: "فعال",
  inactive: "غیرفعال",
  limited: "محدود",
  unknown: "نامشخص",
};

async function main() {
  const { file, chat } = parseArgs(process.argv.slice(2));
  const { source, config } = await readKeys(file);
  const queue = [];
  for (const [service, value] of Object.entries(config)) {
    const defaults = SERVICES[service];
    const keys = normalizeKeys(value?.keys ?? []);
    const baseUrl = String(
      value?.baseUrl ?? defaults.baseUrl ?? defaults.url ?? "",
    ).replace(/\/$/, "");
    const model = String(value?.model ?? defaults.model ?? "");
    for (const item of keys)
      queue.push({ service, defaults, baseUrl, model, ...item });
  }
  if (queue.length === 0) {
    console.error(
      "هیچ کلیدی پیدا نشد. keys.local.json را بسازید یا متغیر محیطی بگذارید.",
    );
    process.exitCode = 1;
    return;
  }
  console.log(`منبع کلیدها: ${source}`);
  let index = 0;
  for (const entry of queue) {
    index += 1;
    const name = `${entry.service}${entry.label ? ` (${entry.label})` : ` #${index}`}`;
    try {
      const outcome =
        entry.defaults.kind === "serper"
          ? await checkSerper(entry.baseUrl, entry.key)
          : entry.defaults.kind === "databricks"
            ? await checkDatabricks(entry.baseUrl, entry.key)
            : await checkOpenAi(
                entry.service,
                entry.baseUrl,
                entry.key,
                entry.model,
                chat,
              );
      console.log(`${name}: ${LABELS[outcome.state]} — ${outcome.note}`);
    } catch (error) {
      const reason =
        error?.name === "TimeoutError" ? "مهلت تمام شد" : "خطای شبکه یا اتصال";
      console.log(`${name}: نامشخص — ${reason}`);
    }
  }
}

main().catch((error) => {
  console.error(error?.message ?? "خطای ناشناخته");
  process.exitCode = 1;
});
