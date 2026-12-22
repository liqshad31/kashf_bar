import { day, normalize } from "../lib/freight";
import { hash } from "./detection";

export type WebProvider = "tavily" | "firecrawl";
export type WebProviderChoice = WebProvider | "both";

export const webSources = {
  "web:tavily": {
    id: "web:tavily",
    name: "جستجوی وب",
    section: "وب",
    category: "جستجوی وب",
    declaredType: "ابزار جستجو",
    note: "جستجو و استخراج محتوای صفحه‌های عمومی مرتبط با حمل بار",
  },
  "web:firecrawl": {
    id: "web:firecrawl",
    name: "کاوش وب",
    section: "وب",
    category: "جستجو و خزش وب",
    declaredType: "ابزار کاوش",
    note: "جستجو، استخراج و خزش صفحه‌های عمومی مرتبط با حمل بار",
  },
} as const;

// Queries that cover the platform's data needs: domestic demand, international
// transit, rates/load boards, and the public messenger channels.
export const platformQueries: string[] = [
  "بارگیری بار تهران اصفهان باربری کامیون",
  "درخواست حمل بار باربری امروز",
  "ترانزیت جاده‌ای ایران ترکیه عراق بار صادراتی",
  "ترانزیت کالا افغانستان ترکمنستان پاکستان گمرک",
  "کرایه حمل بارنامه حمل و نقل جاده‌ای",
  "site:t.me بارگیری حمل بار باربری",
  "(site:ble.ir OR site:eitaa.com) باربری حمل بار",
  "حمل بار بین‌المللی کانتینر صادرات واردات گمرک",
  "Iran road transit freight cargo news",
];

export class WebIntelError extends Error {
  constructor(
    public code: string,
    message: string,
  ) {
    super(message);
    this.name = "WebIntelError";
  }
}

export type WebSearchResult = {
  title: string;
  url: string;
  snippet: string;
  content: string;
  provider: WebProvider;
  published: number | null;
  score: number | null;
};

export type WebPage = {
  title: string;
  url: string;
  text: string;
  provider: WebProvider;
  published: number | null;
};

export type WebEntry = {
  id: string;
  source: string;
  url: string;
  published: number;
  text: string;
};

const MAX_TEXT = 6000;
const SERVICE_LABEL: Record<WebProvider, string> = {
  tavily: "جستجوی وب ۱",
  firecrawl: "جستجوی وب ۲",
};

export function webProviderLabel(provider: WebProvider) {
  return SERVICE_LABEL[provider];
}

function apiKey(provider: WebProvider) {
  return (
    (provider === "tavily"
      ? process.env.TAVILY_API_KEY
      : process.env.FIRECRAWL_API_KEY) || ""
  ).trim();
}

function baseUrl(provider: WebProvider) {
  const fallback =
    provider === "tavily"
      ? "https://api.tavily.com"
      : "https://api.firecrawl.dev/v2";
  const raw =
    provider === "tavily"
      ? process.env.TAVILY_BASE_URL
      : process.env.FIRECRAWL_BASE_URL;
  return (raw || fallback).replace(/\/+$/, "");
}

function timeoutMs(provider: WebProvider) {
  const raw =
    provider === "tavily"
      ? process.env.TAVILY_TIMEOUT_MS
      : process.env.FIRECRAWL_TIMEOUT_MS;
  const value = Number(raw);
  return Number.isFinite(value) && value >= 1000 ? value : 45000;
}

/** What the app knows about the web tools without sending a request. */
export function webIntelInfo() {
  return {
    tavily: {
      configured: Boolean(apiKey("tavily")),
      baseUrl: baseUrl("tavily"),
    },
    firecrawl: {
      configured: Boolean(apiKey("firecrawl")),
      baseUrl: baseUrl("firecrawl"),
    },
    queries: platformQueries,
  };
}

const textOf = (value: unknown) => (typeof value === "string" ? value : "");

export function normalizeUrl(raw: string) {
  try {
    const url = new URL(raw.trim());
    if (url.protocol !== "http:" && url.protocol !== "https:") return "";
    url.hash = "";
    for (const key of [...url.searchParams.keys()]) {
      if (/^(?:utm_|fbclid|gclid|yclid|mc_)/i.test(key))
        url.searchParams.delete(key);
    }
    return url.toString();
  } catch {
    return "";
  }
}

function cleanText(raw: string) {
  return raw
    .replace(/\u0000/g, "")
    .replace(/\r\n?/g, "\n")
    .replace(/[ \t]+\n/g, "\n")
    .replace(/[ \t]{2,}/g, " ")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function parseDate(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) {
    if (value > 1e12) return value;
    if (value > 1e9) return value * 1000;
    return null;
  }
  if (typeof value !== "string" || !value.trim()) return null;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) && parsed > 946684800000 ? parsed : null;
}

async function call(
  provider: WebProvider,
  path: string,
  init: { method: string; body?: string },
): Promise<Record<string, unknown>> {
  const label = SERVICE_LABEL[provider];
  const key = apiKey(provider);
  if (!key)
    throw new WebIntelError(
      "missing_key",
      `کلید ${label} در تنظیمات پروژه ثبت نشده است.`,
    );
  let response: Response;
  try {
    response = await fetch(`${baseUrl(provider)}${path}`, {
      method: init.method,
      body: init.body,
      headers: {
        Authorization: `Bearer ${key}`,
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      signal: AbortSignal.timeout(timeoutMs(provider)),
    });
  } catch (error) {
    const name = (error as { name?: string } | null)?.name;
    if (name === "TimeoutError" || name === "AbortError")
      throw new WebIntelError(
        "timeout",
        `مهلت پاسخ ${label} تمام شد. دوباره تلاش کنید.`,
      );
    throw new WebIntelError(
      "network",
      `اتصال به ${label} برقرار نشد. دوباره تلاش کنید.`,
    );
  }
  const raw = await response.text().catch(() => "");
  let data: unknown = null;
  try {
    data = raw ? JSON.parse(raw) : null;
  } catch {
    data = null;
  }
  if (!response.ok) {
    const body = (data ?? {}) as Record<string, unknown>;
    const detail =
      textOf(body.error) || textOf(body.detail) || textOf(body.message);
    const status = response.status;
    if (status === 401 || status === 403)
      throw new WebIntelError("auth", `کلید ${label} رد شد (HTTP ${status}).`);
    if (status === 429)
      throw new WebIntelError(
        "rate",
        `محدودیت نرخ ${label} فعال شد؛ کمی بعد دوباره تلاش کنید.`,
      );
    if (status === 402 || status === 432)
      throw new WebIntelError(
        "quota",
        `اعتبار ${label} کافی نیست (HTTP ${status}).`,
      );
    if (status === 400 || status === 422)
      throw new WebIntelError(
        "bad_request",
        `درخواست ${label} نامعتبر است (HTTP ${status})${detail ? `: ${detail.slice(0, 160)}` : "."}`,
      );
    throw new WebIntelError(
      "http",
      `سرویس ${label} پاسخ نداد (HTTP ${status}). دوباره تلاش کنید.`,
    );
  }
  if (!data || typeof data !== "object" || Array.isArray(data))
    throw new WebIntelError("invalid", `پاسخ ${label} خوانده نشد.`);
  return data as Record<string, unknown>;
}

function clampLimit(limit: number, max: number) {
  if (!Number.isFinite(limit)) return Math.min(8, max);
  return Math.min(max, Math.max(1, Math.round(limit)));
}

// ------------------------------------------------------------------ Tavily

export async function tavilySearch(
  query: string,
  limit = 8,
  options: { topic?: "general" | "news"; days?: number } = {},
): Promise<WebSearchResult[]> {
  const cleanQuery = query.trim();
  if (!cleanQuery)
    throw new WebIntelError("bad_request", "عبارت جستجو خالی است.");
  const body: Record<string, unknown> = {
    query: cleanQuery,
    max_results: clampLimit(limit, 20),
    search_depth: "basic",
    topic: options.topic ?? "general",
    include_answer: false,
  };
  if (options.days) {
    body.days = Math.min(365, Math.max(1, Math.round(options.days)));
    body.topic = "news";
  }
  const data = await call("tavily", "/search", {
    method: "POST",
    body: JSON.stringify(body),
  });
  const list = Array.isArray(data.results) ? data.results : [];
  return list
    .map((item): WebSearchResult => {
      const row = (item ?? {}) as Record<string, unknown>;
      return {
        title: cleanText(textOf(row.title)).slice(0, 300),
        url: normalizeUrl(textOf(row.url)),
        snippet: cleanText(textOf(row.content)).slice(0, 1500),
        content: cleanText(textOf(row.raw_content)).slice(0, 12000),
        provider: "tavily",
        published: parseDate(
          row.published_date ?? row.published_at ?? row.date,
        ),
        score: typeof row.score === "number" ? row.score : null,
      };
    })
    .filter((row) => row.url);
}

export async function tavilyExtract(
  urls: string[],
  query?: string,
): Promise<WebPage[]> {
  const clean = [...new Set(urls.map(normalizeUrl).filter(Boolean))].slice(
    0,
    20,
  );
  if (!clean.length)
    throw new WebIntelError("bad_request", "نشانی معتبر وارد کنید.");
  const body: Record<string, unknown> = {
    urls: clean,
    extract_depth: "basic",
  };
  if (query?.trim()) {
    body.query = query.trim().slice(0, 500);
    body.chunks_per_source = 3;
  }
  const data = await call("tavily", "/extract", {
    method: "POST",
    body: JSON.stringify(body),
  });
  const list = Array.isArray(data.results) ? data.results : [];
  const pages = list
    .map((item): WebPage => {
      const row = (item ?? {}) as Record<string, unknown>;
      const text = cleanText(textOf(row.raw_content));
      const url = normalizeUrl(textOf(row.url));
      return {
        title: titleFromText(text, url),
        url,
        text,
        provider: "tavily",
        published: null,
      };
    })
    .filter((page) => page.url && page.text);
  if (!pages.length)
    throw new WebIntelError(
      "empty",
      "محتوای قابل استفاده‌ای از این نشانی به دست نیامد.",
    );
  return pages;
}

function titleFromText(text: string, url: string) {
  const heading =
    text.match(/^#{1,3}\s+(.+)$/m)?.[1] || text.split("\n")[0] || "";
  const clean = cleanText(heading.replace(/^#+\s*/, "")).slice(0, 200);
  if (clean && clean.length <= 200) return clean;
  try {
    return new URL(url).hostname;
  } catch {
    return "";
  }
}

// --------------------------------------------------------------- Firecrawl

export async function firecrawlSearch(
  query: string,
  limit = 8,
  options: { scrape?: boolean; topic?: "general" | "news" } = {},
): Promise<WebSearchResult[]> {
  const cleanQuery = query.trim();
  if (!cleanQuery)
    throw new WebIntelError("bad_request", "عبارت جستجو خالی است.");
  const body: Record<string, unknown> = {
    query: cleanQuery,
    limit: clampLimit(limit, 20),
    sources:
      options.topic === "news"
        ? [{ type: "news" }]
        : [{ type: "web" }, { type: "news" }],
    tbs: "qdr:m",
  };
  if (options.scrape !== false)
    body.scrapeOptions = { formats: ["markdown"], onlyMainContent: true };
  const data = await call("firecrawl", "/search", {
    method: "POST",
    body: JSON.stringify(body),
  });
  const payload = (data.data ?? {}) as Record<string, unknown>;
  const items = [
    ...(Array.isArray(payload.web) ? payload.web : []),
    ...(Array.isArray(payload.news) ? payload.news : []),
  ];
  const seen = new Set<string>();
  const results: WebSearchResult[] = [];
  for (const item of items) {
    const row = (item ?? {}) as Record<string, unknown>;
    const url = normalizeUrl(textOf(row.url));
    if (!url || seen.has(url)) continue;
    seen.add(url);
    const meta = (row.metadata ?? {}) as Record<string, unknown>;
    const markdown = cleanText(textOf(row.markdown));
    const snippet = cleanText(
      textOf(row.description) ||
        textOf(row.snippet) ||
        textOf(meta.description) ||
        markdown.slice(0, 500),
    ).slice(0, 1500);
    results.push({
      title: cleanText(textOf(row.title) || textOf(meta.title)).slice(0, 300),
      url,
      snippet,
      content: markdown.slice(0, 12000),
      provider: "firecrawl",
      published: parseDate(
        meta.publishedTime ??
          meta.published_at ??
          row.publishedDate ??
          row.date ??
          meta.modifiedTime,
      ),
      score: typeof row.position === "number" ? row.position : null,
    });
  }
  return results;
}

export async function firecrawlScrape(rawUrl: string): Promise<WebPage> {
  const url = normalizeUrl(rawUrl);
  if (!url) throw new WebIntelError("bad_request", "نشانی معتبر وارد کنید.");
  const data = await call("firecrawl", "/scrape", {
    method: "POST",
    body: JSON.stringify({
      url,
      formats: ["markdown"],
      onlyMainContent: true,
      timeout: 30000,
    }),
  });
  const doc = (data.data ?? null) as Record<string, unknown> | null;
  if (!data.success || !doc)
    throw new WebIntelError("empty", "محتوای این صفحه خوانده نشد.");
  const meta = (doc.metadata ?? {}) as Record<string, unknown>;
  const text = cleanText(textOf(doc.markdown) || textOf(doc.summary));
  if (!text)
    throw new WebIntelError(
      "empty",
      "متن قابل استفاده‌ای در این صفحه پیدا نشد.",
    );
  return {
    title: cleanText(
      textOf(meta.title) || textOf(doc.title) || titleFromText(text, url),
    ).slice(0, 300),
    url: normalizeUrl(textOf(meta.sourceURL) || textOf(meta.url) || url),
    text,
    provider: "firecrawl",
    published: parseDate(
      meta.publishedTime ?? meta.published_at ?? meta.modifiedTime,
    ),
  };
}

export async function firecrawlStartCrawl(
  rawUrl: string,
  limit = 10,
): Promise<string> {
  const url = normalizeUrl(rawUrl);
  if (!url) throw new WebIntelError("bad_request", "نشانی معتبر وارد کنید.");
  const data = await call("firecrawl", "/crawl", {
    method: "POST",
    body: JSON.stringify({
      url,
      limit: clampLimit(limit, 30),
      scrapeOptions: { formats: ["markdown"], onlyMainContent: true },
      excludePaths: ["\\.(?:pdf|zip|png|jpe?g|gif|svg|mp4|mp3|css|js|woff2?)$"],
    }),
  });
  const nested = (data.data ?? {}) as Record<string, unknown>;
  const id = textOf(data.id) || textOf(nested.id);
  if (!id) throw new WebIntelError("invalid", "شناسهٔ کار خزش دریافت نشد.");
  return id;
}

export type CrawlStatus = {
  id: string;
  status: string;
  total: number;
  completed: number;
  pages: WebPage[];
};

export async function firecrawlCrawlStatus(id: string): Promise<CrawlStatus> {
  if (!/^[A-Za-z0-9_-]{1,100}$/.test(id))
    throw new WebIntelError("bad_request", "شناسهٔ خزش نامعتبر است.");
  const data = await call("firecrawl", `/crawl/${encodeURIComponent(id)}`, {
    method: "GET",
  });
  const list = Array.isArray(data.data) ? data.data : [];
  const pages: WebPage[] = [];
  for (const item of list) {
    const doc = (item ?? {}) as Record<string, unknown>;
    const meta = (doc.metadata ?? {}) as Record<string, unknown>;
    const text = cleanText(textOf(doc.markdown));
    const url = normalizeUrl(textOf(meta.sourceURL) || textOf(meta.url));
    if (!url || !text) continue;
    pages.push({
      title: cleanText(
        textOf(meta.title) || textOf(doc.title) || titleFromText(text, url),
      ).slice(0, 300),
      url,
      text,
      provider: "firecrawl",
      published: parseDate(
        meta.publishedTime ?? meta.published_at ?? meta.modifiedTime,
      ),
    });
  }
  return {
    id,
    status: textOf(data.status) || "unknown",
    total: Number(data.total) || pages.length,
    completed: Number(data.completed) || pages.length,
    pages,
  };
}

// ------------------------------------------------------------- shared logic

export async function webIntelCheck(provider: WebProviderChoice = "both") {
  const providers: WebProvider[] =
    provider === "both" ? ["tavily", "firecrawl"] : [provider];
  const results: {
    provider: WebProvider;
    ok: boolean;
    message: string;
    latencyMs: number;
  }[] = [];
  for (const item of providers) {
    const started = Date.now();
    try {
      const list =
        item === "tavily"
          ? await tavilySearch("freight cargo transport", 1)
          : await firecrawlSearch("freight cargo transport", 1, {
              scrape: false,
            });
      results.push({
        provider: item,
        ok: true,
        message: list.length
          ? `پاسخ دریافت شد (${list.length} نتیجه)`
          : "پاسخ خالی بود.",
        latencyMs: Date.now() - started,
      });
    } catch (error) {
      results.push({
        provider: item,
        ok: false,
        message:
          error instanceof WebIntelError ? error.message : "اتصال برقرار نشد.",
        latencyMs: Date.now() - started,
      });
    }
  }
  return { ok: results.every((row) => row.ok), results };
}

const freightPattern =
  /(باربری|بارگیری|حمل\s*بار|حمل\s*و\s*نقل|محموله|ترانزیت|کامیون|تریلی|کانتینر|صادرات|واردات|گمرک|بندر|کشتیرانی|راه\s*آهن|کرایه|بارنامه|لجستیک|انبارداری|فورواردر|راننده|freight|cargo|logistics|shipping|transit|truck|trailer|container|export|import|customs|load\s*board|warehouse|haulage)/i;

export function isFreightRelevant(text: string) {
  return freightPattern.test(normalize(text));
}

function composeText(
  title: string,
  snippet: string,
  content: string,
  maxText = MAX_TEXT,
) {
  const parts: string[] = [];
  const cleanTitle = cleanText(title);
  const cleanSnippet = cleanText(snippet);
  const cleanContent = cleanText(content);
  if (cleanTitle) parts.push(cleanTitle);
  if (cleanSnippet && !cleanContent.includes(cleanSnippet.slice(0, 60)))
    parts.push(cleanSnippet);
  if (cleanContent) parts.push(cleanContent);
  return parts.join("\n\n").slice(0, maxText);
}

type EntrySource = {
  title: string;
  url: string;
  snippet?: string;
  content?: string;
  text?: string;
  published?: number | null;
};

/** Convert web results or extracted pages into analysable platform entries. */
export function buildEntries(
  sourceId: string,
  results: EntrySource[],
  options: { now?: number; relevance?: boolean; maxText?: number } = {},
): { entries: WebEntry[]; skipped: number } {
  const now = options.now ?? Date.now();
  const seen = new Set<string>();
  const entries: WebEntry[] = [];
  let skipped = 0;
  for (const item of results) {
    const url = normalizeUrl(item.url || "");
    if (!url || seen.has(url)) {
      skipped++;
      continue;
    }
    const text = composeText(
      item.title || "",
      item.snippet || "",
      item.content || item.text || "",
      options.maxText,
    );
    if (!text) {
      skipped++;
      continue;
    }
    if (options.relevance !== false && !isFreightRelevant(text)) {
      skipped++;
      continue;
    }
    let published: number;
    if (typeof item.published === "number" && Number.isFinite(item.published)) {
      if (item.published > now + 60000 || item.published <= now - 31 * day) {
        skipped++;
        continue;
      }
      published = item.published;
    } else {
      published = now;
    }
    seen.add(url);
    entries.push({
      id: `${sourceId}:${hash(url)}`,
      source: sourceId,
      url,
      published,
      text,
    });
  }
  return { entries, skipped };
}

export async function searchProvider(
  provider: WebProvider,
  query: string,
  limit = 8,
): Promise<WebSearchResult[]> {
  return provider === "tavily"
    ? tavilySearch(query, limit)
    : firecrawlSearch(query, limit);
}
