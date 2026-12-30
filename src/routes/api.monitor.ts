import { createFileRoute } from "@tanstack/react-router";
import { and, desc, eq, getTableColumns, inArray } from "drizzle-orm";
import { z } from "zod";
import { db } from "../../db/index";
import {
  channelPosts,
  events,
  messages,
  sources,
  telegramPosts,
} from "../../db/schema";
import { persistLocalRows } from "../../db/snapshot";
import { day, isAmbiguousTelegram } from "../lib/freight";
import { channelInfo } from "../server/channels";
import {
  channelId,
  channelPlatform,
  channelUsername,
  discoverChannels,
  initialize,
  ingest,
  InputError,
  platformLabels,
  reanalyze,
  snapshot,
  synchronize,
  synchronizeMany,
} from "../server/monitor";
import {
  buildEntries,
  firecrawlCrawlStatus,
  firecrawlScrape,
  firecrawlSearch,
  firecrawlStartCrawl,
  tavilyExtract,
  tavilySearch,
  webIntelCheck,
  webIntelInfo,
  webProviderLabel,
  webSources,
  WebIntelError,
  type WebPage,
  type WebProvider,
  type WebProviderChoice,
  type WebSearchResult,
} from "../server/webintel";
import { detectSpam } from "../server/spam";
import { hash } from "../server/detection";
import {
  checkDatabricks,
  checkJarvis,
  classifyTelegram,
  databricksInfo,
  jarvisErrorMessage,
  jarvisInfo,
  secondOpinion,
} from "../server/assistant";
import { agentChat, agentInfo, agentSearch } from "../server/agent";
import {
  classifyAll,
  detectAnomaly,
  detectIntent,
  detectLanguage,
  dailyDigest,
  trendAnalysis,
  priceIntelligence,
  executiveSummary,
  naturalLanguageQuery,
  semanticDedup,
} from "../server/ai";

const key = z.string().min(1).max(130);
const webChoice = z.enum(["tavily", "firecrawl", "both"]);
const webUrl = z
  .string()
  .trim()
  .min(8)
  .max(1000)
  .regex(/^https?:\/\//i, "نشانی باید با http یا https شروع شود.");
const article = z.object({
  text: z.string().trim().min(1).max(5000),
  published: z.number().int().positive(),
});
const command = z.discriminatedUnion("action", [
  z.object({ action: z.literal("sync"), id: key.optional() }),
  z.object({
    action: z.literal("reanalyze"),
    limit: z.number().int().min(1).max(500).optional(),
  }),
  z.object({
    action: z.literal("enable"),
    id: z
      .string()
      .regex(
        /^(?:tg:[a-z0-9_]{5,32}|(?:bale|eitaa|rubika):[A-Za-z0-9_]{3,32}|web:(?:tavily|firecrawl)|tender:[a-z0-9-]+|mehr|times)$/,
      ),
    enabled: z.boolean(),
    permission: z.boolean().optional(),
    discovered: z.boolean().optional(),
  }),
  z.object({
    action: z.literal("categorize"),
    ids: z.array(key).min(1).max(300),
    group: z.string().trim().max(60),
  }),
  z.object({
    action: z.literal("enable-many"),
    ids: z.array(key).min(1).max(300),
    enabled: z.boolean(),
    permission: z.boolean().optional(),
  }),
  z.object({
    action: z.literal("sync-many"),
    ids: z.array(key).min(1).max(300),
  }),
  z.object({ action: z.literal("manual"), ...article.shape }),
  z.object({
    action: z.literal("import"),
    entries: z.array(article).min(1).max(300),
    permission: z.literal(true),
  }),
  z.object({ action: z.literal("save"), id: key, saved: z.boolean() }),
  z.object({
    action: z.literal("opinion"),
    id: key,
    permission: z.literal(true),
  }),
  z.object({
    action: z.literal("classify"),
    id: key,
    permission: z.literal(true),
  }),
  z.object({
    action: z.literal("ai-enrich"),
    id: key,
    permission: z.literal(true),
  }),
  z.object({
    action: z.literal("ai-enrich-all"),
    limit: z.number().int().min(1).max(50).optional(),
  }),
  z.object({
    action: z.literal("ai-dedup"),
    permission: z.literal(true).optional(),
  }),
  z.object({ action: z.literal("jarvis-info") }),
  z.object({ action: z.literal("jarvis-check") }),
  z.object({ action: z.literal("databricks-info") }),
  z.object({ action: z.literal("databricks-check") }),
  z.object({ action: z.literal("ai-digest"), source: z.string().optional() }),
  z.object({ action: z.literal("ai-trends") }),
  z.object({ action: z.literal("ai-prices") }),
  z.object({ action: z.literal("ai-summary") }),
  z.object({
    action: z.literal("ai-query"),
    question: z.string().trim().min(1).max(300),
  }),
  z.object({ action: z.literal("agent-info") }),
  z.object({
    action: z.literal("agent-chat"),
    message: z.string().trim().min(1).max(2000),
    history: z
      .array(
        z.object({
          role: z.enum(["user", "assistant"]),
          content: z.string().trim().min(1).max(4000),
        }),
      )
      .max(12)
      .optional(),
  }),
  z.object({
    action: z.literal("agent-search"),
    query: z.string().trim().min(2).max(300),
    deep: z.boolean().optional(),
    ingest: z.boolean().optional(),
    permission: z.boolean().optional(),
  }),
  z.object({ action: z.literal("discover-channels") }),
  z.object({
    action: z.literal("spam-check"),
    text: z.string().trim().min(1).max(5000),
  }),
  z.object({ action: z.literal("webintel-info") }),
  z.object({
    action: z.literal("webintel-check"),
    provider: webChoice.optional(),
  }),
  z.object({
    action: z.literal("web-search"),
    query: z.string().trim().min(2).max(300),
    provider: webChoice.optional(),
    limit: z.number().int().min(1).max(20).optional(),
    ingest: z.boolean().optional(),
    permission: z.boolean().optional(),
  }),
  z.object({
    action: z.literal("web-scan"),
    queries: z.array(z.string().trim().min(2).max(200)).min(1).max(6),
    provider: webChoice.optional(),
    limit: z.number().int().min(1).max(10).optional(),
    permission: z.literal(true),
  }),
  z.object({
    action: z.literal("web-fetch"),
    url: webUrl,
    provider: webChoice.optional(),
    ingest: z.boolean().optional(),
    permission: z.boolean().optional(),
  }),
  z.object({
    action: z.literal("web-crawl"),
    url: webUrl,
    limit: z.number().int().min(1).max(30).optional(),
    ingest: z.boolean().optional(),
    permission: z.boolean().optional(),
  }),
  z.object({
    action: z.literal("web-crawl-status"),
    id: z.string().trim().min(1).max(100),
    ingest: z.boolean().optional(),
    permission: z.boolean().optional(),
  }),
  z.object({ action: z.literal("history"), id: key }),
  z.object({
    action: z.literal("review"),
    id: key,
    verdict: z.enum(["active", "review", "closed", "other"]).nullable(),
    note: z.string().max(500),
  }),
]);
const json = (value: unknown, status = 200) =>
  Response.json(value, {
    status,
    headers: { "Cache-Control": "private, no-store" },
  });

function toDbRows<T extends object>(
  table: Parameters<typeof getTableColumns>[0],
  rows: T[],
) {
  const columns = getTableColumns(table);
  return rows.map((row) => {
    const record = row as Record<string, unknown>;
    const out: Record<string, unknown> = {};
    for (const [property, column] of Object.entries(columns))
      out[column.name] = record[property];
    return out;
  });
}

async function saveLocalDatabase() {
  if (process.env.KASHF_LOCAL_DB !== "1") return;
  try {
    const [sourceRows, messageRows, postRows, channelRows, eventRows] =
      await Promise.all([
        db.select().from(sources),
        db.select().from(messages),
        db.select().from(telegramPosts),
        db.select().from(channelPosts),
        db.select().from(events),
      ]);
    await persistLocalRows({
      sources: toDbRows(sources, sourceRows),
      messages: toDbRows(messages, messageRows),
      telegram_posts: toDbRows(telegramPosts, postRows),
      channel_posts: toDbRows(channelPosts, channelRows),
      freight_events: toDbRows(events, eventRows),
    });
  } catch (error) {
    console.error("local database snapshot", error);
  }
}

type WebSearchBody = Extract<z.infer<typeof command>, { action: "web-search" }>;
type WebScanBody = Extract<z.infer<typeof command>, { action: "web-scan" }>;
type WebFetchBody = Extract<z.infer<typeof command>, { action: "web-fetch" }>;
type WebCrawlBody = Extract<z.infer<typeof command>, { action: "web-crawl" }>;
type WebCrawlStatusBody = Extract<
  z.infer<typeof command>,
  { action: "web-crawl-status" }
>;

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
const webProviders = (choice: WebProviderChoice): WebProvider[] =>
  choice === "both" ? ["tavily", "firecrawl"] : [choice];

function webFail(error: unknown): never {
  if (error instanceof InputError) throw error;
  if (error instanceof WebIntelError) throw new InputError(error.message);
  console.error("webintel", error);
  throw new InputError("عملیات وب انجام نشد. دوباره تلاش کنید.");
}

function publicWebResult(row: WebSearchResult) {
  return {
    title: row.title,
    url: row.url,
    snippet: row.snippet.slice(0, 400),
    provider: row.provider,
    published: row.published,
    score: row.score,
  };
}

async function mapLimit<T, R>(
  items: T[],
  limit: number,
  fn: (item: T) => Promise<R>,
): Promise<R[]> {
  const results = new Array<R>(items.length);
  let cursor = 0;
  const worker = async () => {
    while (cursor < items.length) {
      const index = cursor++;
      results[index] = await fn(items[index]);
    }
  };
  await Promise.all(
    Array.from({ length: Math.min(limit, items.length) }, worker),
  );
  return results;
}

async function collectWebResults(
  query: string,
  provider: WebProviderChoice,
  limit: number,
) {
  const settled = await Promise.all(
    webProviders(provider).map(async (item) => {
      try {
        const list =
          item === "tavily"
            ? await tavilySearch(query, limit)
            : await firecrawlSearch(query, limit);
        return { list, error: "" };
      } catch (error) {
        return {
          list: [] as WebSearchResult[],
          error:
            error instanceof WebIntelError
              ? error.message
              : "جستجو ناموفق بود.",
        };
      }
    }),
  );
  const byUrl = new Map<string, WebSearchResult>();
  for (const row of settled)
    for (const result of row.list) {
      const previous = byUrl.get(result.url);
      const size = result.content.length + result.snippet.length;
      const previousSize = previous
        ? previous.content.length + previous.snippet.length
        : -1;
      if (!previous || size > previousSize) byUrl.set(result.url, result);
    }
  return {
    results: [...byUrl.values()],
    errors: settled.map((row) => row.error).filter(Boolean),
  };
}

async function ingestWebResults(results: WebSearchResult[]) {
  let ingested = 0;
  let skipped = 0;
  for (const provider of ["tavily", "firecrawl"] as WebProvider[]) {
    const own = results.filter((row) => row.provider === provider);
    if (!own.length) continue;
    const built = buildEntries(`web:${provider}`, own);
    skipped += built.skipped;
    if (built.entries.length) ingested += await ingest(built.entries);
  }
  return { ingested, skipped };
}

async function runWebSearch(body: WebSearchBody) {
  if (body.ingest && !body.permission)
    throw new InputError("مجوز افزودن نتایج وب به داشبورد لازم است.");
  const { results, errors } = await collectWebResults(
    body.query,
    body.provider ?? "both",
    body.limit ?? 8,
  );
  if (!results.length && errors.length) throw new InputError(errors[0]);
  const counts = body.ingest
    ? await ingestWebResults(results)
    : { ingested: 0, skipped: 0 };
  return {
    query: body.query,
    found: results.length,
    ingested: counts.ingested,
    skipped: counts.skipped,
    errors: [...new Set(errors)],
    results: results.slice(0, 40).map(publicWebResult),
  };
}

async function runWebScan(body: WebScanBody) {
  const provider = body.provider ?? "both";
  const limit = body.limit ?? 6;
  const queries = [...new Set(body.queries)];
  const tasks = queries.flatMap((query) =>
    webProviders(provider).map((item) => ({ query, provider: item })),
  );
  const outcomes = await mapLimit(tasks, 3, async (task) => {
    try {
      const list =
        task.provider === "tavily"
          ? await tavilySearch(task.query, limit)
          : await firecrawlSearch(task.query, limit);
      return { ...task, list, error: "" };
    } catch (error) {
      return {
        ...task,
        list: [] as WebSearchResult[],
        error:
          error instanceof WebIntelError ? error.message : "جستجو ناموفق بود.",
      };
    }
  });
  const perProvider: Record<WebProvider, Map<string, WebSearchResult>> = {
    tavily: new Map(),
    firecrawl: new Map(),
  };
  for (const outcome of outcomes)
    for (const row of outcome.list)
      if (!perProvider[outcome.provider].has(row.url))
        perProvider[outcome.provider].set(row.url, row);
  const all: WebSearchResult[] = [];
  for (const item of ["tavily", "firecrawl"] as WebProvider[])
    all.push(...perProvider[item].values());
  const errors = [...new Set(outcomes.map((row) => row.error).filter(Boolean))];
  if (!all.length && errors.length) throw new InputError(errors[0]);
  const counts = await ingestWebResults(all);
  return {
    found: all.length,
    ingested: counts.ingested,
    skipped: counts.skipped,
    errors: errors.slice(0, 6),
    results: all.slice(0, 40).map(publicWebResult),
    queries: queries.map((query) => {
      const own = outcomes.filter((row) => row.query === query);
      return {
        query,
        found: own.reduce((total, row) => total + row.list.length, 0),
        errors: own
          .filter((row) => row.error)
          .map((row) => `${webProviderLabel(row.provider)}: ${row.error}`),
      };
    }),
  };
}

async function runWebFetch(body: WebFetchBody) {
  if (body.ingest !== false && !body.permission)
    throw new InputError("مجوز افزودن محتوای وب به داشبورد لازم است.");
  const settled = await Promise.all(
    webProviders(body.provider ?? "firecrawl").map(async (item) => {
      try {
        const page =
          item === "tavily"
            ? (await tavilyExtract([body.url]))[0]
            : await firecrawlScrape(body.url);
        return page
          ? { page, error: "" }
          : { page: null, error: "محتوای صفحه خوانده نشد." };
      } catch (error) {
        return {
          page: null,
          error:
            error instanceof WebIntelError
              ? error.message
              : "دریافت صفحه ناموفق بود.",
        };
      }
    }),
  );
  const pages = settled
    .map((row) => row.page)
    .filter((row): row is WebPage => Boolean(row));
  const errors = settled.map((row) => row.error).filter(Boolean);
  if (!pages.length)
    throw new InputError(errors[0] || "محتوای صفحه خوانده نشد.");
  pages.sort((a, b) => b.text.length - a.text.length);
  const best = pages[0];
  let ingested = 0;
  let skipped = 0;
  if (body.ingest !== false) {
    const built = buildEntries(`web:${best.provider}`, [best]);
    skipped += built.skipped;
    if (built.entries.length) ingested += await ingest(built.entries);
  }
  return {
    url: best.url,
    provider: best.provider,
    title: best.title,
    chars: best.text.length,
    preview: best.text.slice(0, 800),
    found: pages.length,
    ingested,
    skipped,
    errors: [...new Set(errors)],
    results: pages.map((page) => ({
      title: page.title,
      url: page.url,
      provider: page.provider,
      snippet: page.text.slice(0, 300),
      published: page.published,
    })),
  };
}

async function pollCrawl(id: string, doIngest: boolean) {
  let status = await firecrawlCrawlStatus(id);
  const started = Date.now();
  for (
    let round = 0;
    round < 8 && status.status === "scraping" && Date.now() - started < 20000;
    round++
  ) {
    await sleep(2500);
    status = await firecrawlCrawlStatus(id);
  }
  let ingested = 0;
  let skipped = 0;
  if (status.status === "completed" && doIngest && status.pages.length) {
    const built = buildEntries("web:firecrawl", status.pages);
    skipped = built.skipped;
    if (built.entries.length) ingested = await ingest(built.entries);
  }
  return {
    id: status.id,
    status: status.status,
    total: status.total,
    completed: status.completed,
    pages: status.pages.length,
    ingested,
    skipped,
    pending: status.status === "scraping",
    results: status.pages.slice(0, 30).map((page) => ({
      title: page.title,
      url: page.url,
      provider: page.provider,
      snippet: page.text.slice(0, 300),
      published: page.published,
    })),
  };
}

async function runWebCrawl(body: WebCrawlBody) {
  if (body.ingest !== false && !body.permission)
    throw new InputError("مجوز افزودن محتوای وب به داشبورد لازم است.");
  const id = await firecrawlStartCrawl(body.url, body.limit ?? 10);
  return pollCrawl(id, body.ingest !== false);
}

async function runWebCrawlStatus(body: WebCrawlStatusBody) {
  if (body.ingest !== false && !body.permission)
    throw new InputError("مجوز افزودن محتوای وب به داشبورد لازم است.");
  return pollCrawl(body.id, body.ingest !== false);
}

async function perform(body: z.infer<typeof command>) {
  switch (body.action) {
    case "sync":
      return synchronize(body.id);
    case "reanalyze":
      return reanalyze(body.limit);
    case "enable": {
      if (channelId.test(body.id) && body.enabled && !body.permission)
        throw new InputError("مجوز پایش کانال لازم است.");
      const username = channelUsername(body.id);
      const platform = channelPlatform(body.id);
      const info = platform === "tg" ? channelInfo(username) : undefined;
      const webSource = (
        webSources as Record<
          string,
          (typeof webSources)[keyof typeof webSources]
        >
      )[body.id];
      const platformLabel = platformLabels[platform] || "";
      const setOnConflict: Record<string, unknown> = {
        enabled: body.enabled,
        due: 0,
      };
      if (body.discovered) setOnConflict.discovered = true;
      await db
        .insert(sources)
        .values({
          id: body.id,
          name: info?.name || webSource?.name || "@" + username,
          enabled: body.enabled,
          section: info?.section || webSource?.section || platformLabel,
          category:
            info?.category ||
            webSource?.category ||
            (platformLabel ? `کانال ${platformLabel}` : ""),
          language: info?.language || "",
          declaredType:
            info?.declaredType ||
            webSource?.declaredType ||
            (platform ? "کانال" : ""),
          note: info?.note || webSource?.note || "",
          discovered: body.discovered ?? false,
        })
        .onConflictDoUpdate({
          target: sources.id,
          set: setOnConflict,
        });
      return body.enabled ? synchronize(body.id) : { disabled: true };
    }
    case "categorize": {
      const ids = [...new Set(body.ids)];
      const updated = await db
        .update(sources)
        .set({ groupName: body.group })
        .where(inArray(sources.id, ids))
        .returning({ id: sources.id });
      return { updated: updated.length, group: body.group };
    }
    case "enable-many": {
      const ids = [...new Set(body.ids)];
      const channels = ids.filter((id) => channelId.test(id));
      if (body.enabled && channels.length && !body.permission)
        throw new InputError("مجوز پایش کانال لازم است.");
      for (const id of channels) {
        const username = channelUsername(id);
        const platform = channelPlatform(id);
        const info = platform === "tg" ? channelInfo(username) : undefined;
        const platformLabel = platformLabels[platform] || "";
        await db
          .insert(sources)
          .values({
            id,
            name: info?.name || "@" + username,
            enabled: body.enabled,
            section: info?.section || platformLabel,
            category:
              info?.category || (platformLabel ? `کانال ${platformLabel}` : ""),
            language: info?.language || "",
            declaredType: info?.declaredType || (platform ? "کانال" : ""),
            note: info?.note || "",
          })
          .onConflictDoNothing();
      }
      await initialize();
      const updated = await db
        .update(sources)
        .set({ enabled: body.enabled, due: 0 })
        .where(inArray(sources.id, ids))
        .returning({ id: sources.id });
      if (!body.enabled)
        return { updated: updated.length, checked: 0, errors: 0, count: 0 };
      const result = await synchronizeMany(ids);
      return { updated: updated.length, ...result };
    }
    case "sync-many":
      return synchronizeMany(body.ids);
    case "manual":
    case "import": {
      const source = body.action === "manual" ? "manual" : "file";
      const values = body.action === "manual" ? [body] : body.entries;
      const records = values.map(({ published, text }) => ({
        id: `${source}:${hash(`${published}:${text}`)}`,
        published,
        text,
        source,
        url: "",
      }));
      if (
        body.action === "manual" &&
        (body.published > Date.now() + 60000 ||
          body.published < Date.now() - 31 * day)
      )
        throw new InputError("زمان انتشار باید در ۳۱ روز اخیر باشد.");
      return { count: await ingest(records), id: records[0].id };
    }
    case "save": {
      await db
        .update(messages)
        .set({ saved: body.saved })
        .where(eq(messages.id, body.id));
      return { saved: body.saved };
    }
    case "history":
      return db
        .select()
        .from(events)
        .where(eq(events.message, body.id))
        .orderBy(desc(events.at))
        .limit(20);
    case "opinion": {
      const [row] = await db
        .select()
        .from(messages)
        .where(and(eq(messages.id, body.id), eq(messages.source, "manual")));
      if (!row)
        throw new InputError("این قابلیت فقط برای متن مستقل و مجاز است.");
      try {
        return await secondOpinion(row.text);
      } catch (error) {
        throw new InputError(
          `${jarvisErrorMessage(error)} نتیجهٔ قواعد همچنان در دسترس است.`,
        );
      }
    }
    case "classify": {
      const [row] = await db
        .select()
        .from(messages)
        .where(eq(messages.id, body.id));
      if (
        !row ||
        !isAmbiguousTelegram({
          source: row.source,
          status: row.verdict || row.analysis.status,
        })
      )
        throw new InputError("این قابلیت فقط برای پیام‌های مبهم تلگرام است.");
      try {
        return await classifyTelegram(row.text);
      } catch (error) {
        throw new InputError(
          `${jarvisErrorMessage(error)} نتیجهٔ قواعد همچنان در دسترس است.`,
        );
      }
    }
    case "ai-enrich": {
      const [row] = await db
        .select()
        .from(messages)
        .where(eq(messages.id, body.id));
      if (!row) throw new InputError("پیام پیدا نشد.");
      try {
        const [klass, intent, lang, anomaly] = await Promise.all([
          classifyAll(row.text),
          detectIntent(row.text),
          detectLanguage(row.text),
          detectAnomaly(row.text),
        ]);
        const merged = {
          ...row.analysis,
          aiLabels: klass.labels,
          aiIntent: intent.intent,
          aiIntentConfidence: intent.confidence,
          aiLanguage: lang.language,
          aiTranslation: lang.translation,
          aiAnomaly: anomaly,
          aiEnriched: true,
        };
        await db
          .update(messages)
          .set({ analysis: merged })
          .where(eq(messages.id, body.id));
        return {
          labels: klass.labels,
          intent: intent.intent,
          intentConfidence: intent.confidence,
          language: lang.language,
          translation: lang.translation,
          anomaly,
          evidence: klass.evidence,
        };
      } catch (error) {
        throw new InputError(
          `${jarvisErrorMessage(error)} نتیجهٔ قواعد همچنان در دسترس است.`,
        );
      }
    }
    case "ai-enrich-all": {
      const limit = body.limit ?? 20;
      const rows = await db
        .select()
        .from(messages)
        .orderBy(desc(messages.published))
        .limit(limit);
      let enriched = 0;
      for (const row of rows) {
        if (row.analysis?.aiEnriched) continue;
        try {
          const [klass, intent, lang, anomaly] = await Promise.all([
            classifyAll(row.text),
            detectIntent(row.text),
            detectLanguage(row.text),
            detectAnomaly(row.text),
          ]);
          const merged = {
            ...row.analysis,
            aiLabels: klass.labels,
            aiIntent: intent.intent,
            aiIntentConfidence: intent.confidence,
            aiLanguage: lang.language,
            aiTranslation: lang.translation,
            aiAnomaly: anomaly,
            aiEnriched: true,
          };
          await db
            .update(messages)
            .set({ analysis: merged })
            .where(eq(messages.id, row.id));
          enriched++;
        } catch {
          // skip failures
        }
      }
      return { enriched };
    }
    case "ai-dedup": {
      const rows = await db
        .select()
        .from(messages)
        .orderBy(desc(messages.published))
        .limit(40);
      const texts = rows.map((r) => r.text);
      try {
        const groups = await semanticDedup(texts);
        return { groups, ids: rows.map((r) => r.id) };
      } catch (error) {
        throw new InputError(jarvisErrorMessage(error));
      }
    }
    case "jarvis-info":
      return jarvisInfo();
    case "jarvis-check":
      return checkJarvis();
    case "databricks-info":
      return databricksInfo();
    case "databricks-check":
      return checkDatabricks();
    case "agent-info":
      return agentInfo();
    case "agent-chat":
      try {
        return await agentChat(body.message, body.history ?? []);
      } catch (error) {
        throw new InputError(jarvisErrorMessage(error));
      }
    case "agent-search":
      if (body.ingest && !body.permission)
        throw new InputError("مجوز افزودن نتایج جستجو به داشبورد لازم است.");
      try {
        return await agentSearch({
          query: body.query,
          deep: body.deep,
          ingest: body.ingest === true && body.permission === true,
        });
      } catch (error) {
        throw new InputError(jarvisErrorMessage(error));
      }
    case "ai-digest": {
      const sourceFilter = body.source;
      const rows = await db
        .select()
        .from(messages)
        .orderBy(desc(messages.published))
        .limit(60);
      const filtered = sourceFilter
        ? rows.filter((r) => r.source === sourceFilter)
        : rows;
      try {
        return await dailyDigest(
          sourceFilter || "همهٔ منابع",
          filtered.map((r) => ({ id: r.id, text: r.text })),
        );
      } catch (error) {
        throw new InputError(jarvisErrorMessage(error));
      }
    }
    case "ai-trends": {
      const rows = await db
        .select()
        .from(messages)
        .orderBy(desc(messages.published))
        .limit(80);
      try {
        return {
          trends: await trendAnalysis(
            rows.map((r) => ({ id: r.id, text: r.text })),
          ),
        };
      } catch (error) {
        throw new InputError(jarvisErrorMessage(error));
      }
    }
    case "ai-prices": {
      const rows = await db
        .select()
        .from(messages)
        .orderBy(desc(messages.published))
        .limit(80);
      try {
        return await priceIntelligence(
          rows.map((r) => ({ id: r.id, text: r.text })),
        );
      } catch (error) {
        throw new InputError(jarvisErrorMessage(error));
      }
    }
    case "ai-summary": {
      const rows = await db
        .select()
        .from(messages)
        .orderBy(desc(messages.published))
        .limit(80);
      const srcs = await db.select().from(sources);
      try {
        return await executiveSummary(
          rows.map((r) => ({ id: r.id, text: r.text })),
          srcs.map((s) => s.name),
        );
      } catch (error) {
        throw new InputError(jarvisErrorMessage(error));
      }
    }
    case "ai-query": {
      const rows = await db
        .select()
        .from(messages)
        .orderBy(desc(messages.published))
        .limit(120);
      try {
        return await naturalLanguageQuery(
          body.question,
          rows.map((r) => ({ id: r.id, text: r.text })),
        );
      } catch (error) {
        throw new InputError(jarvisErrorMessage(error));
      }
    }
    case "discover-channels": {
      const snap = await snapshot();
      const known = snap.sources.map((s) => s.id.replace(/^tg:/, ""));
      const texts = snap.items.map((i) => i.text);
      const posts = await db.select().from(telegramPosts);
      return {
        candidates: discoverChannels(
          [...texts, ...posts.map((p) => p.text)],
          known,
        ),
      };
    }
    case "spam-check": {
      return detectSpam(body.text);
    }
    case "webintel-info":
      return webIntelInfo();
    case "webintel-check":
      return webIntelCheck(body.provider ?? "both");
    case "web-search":
      try {
        return await runWebSearch(body);
      } catch (error) {
        webFail(error);
      }
    case "web-scan":
      try {
        return await runWebScan(body);
      } catch (error) {
        webFail(error);
      }
    case "web-fetch":
      try {
        return await runWebFetch(body);
      } catch (error) {
        webFail(error);
      }
    case "web-crawl":
      try {
        return await runWebCrawl(body);
      } catch (error) {
        webFail(error);
      }
    case "web-crawl-status":
      try {
        return await runWebCrawlStatus(body);
      } catch (error) {
        webFail(error);
      }
    case "review": {
      const [row] = await db
        .select()
        .from(messages)
        .where(eq(messages.id, body.id));
      if (!row || row.analysis.status === "signal")
        throw new InputError("این مورد قابل بررسی نیست.");
      const now = Date.now();
      if (
        body.verdict === "active" &&
        (row.analysis.scope === "unknown" ||
          (row.analysis.hardDeadline && row.analysis.expires <= now))
      )
        throw new InputError(
          "مسیر ناقص یا مهلت قطعی گذشته است. درخواست اصلاح‌شده را جداگانه ثبت کنید.",
        );
      await db.transaction(async (transaction) => {
        await transaction
          .update(messages)
          .set({ verdict: body.verdict, note: body.note, reviewed: now })
          .where(eq(messages.id, body.id));
        await transaction.insert(events).values({
          message: body.id,
          at: now,
          action: body.verdict || "reset",
          detail: body.note,
        });
      });
      return { updated: true };
    }
  }
}

export const Route = createFileRoute("/api/monitor")({
  server: {
    handlers: {
      GET: async () => {
        try {
          const data = await snapshot();
          await saveLocalDatabase();
          return json(data);
        } catch (error) {
          console.error("monitor GET", error);
          return json({ error: "اتصال به پایگاه داده برقرار نشد." }, 503);
        }
      },
      POST: async ({ request }) => {
        if (
          request.headers.get("x-kashf") !== "monitor" ||
          request.headers.get("sec-fetch-site") === "cross-site"
        )
          return json({ error: "درخواست غیرمجاز است." }, 403);
        const input = command.safeParse(await request.json().catch(() => null));
        if (!input.success)
          return json({ error: "دادهٔ ورودی معتبر نیست." }, 400);
        try {
          const data = await perform(input.data);
          await saveLocalDatabase();
          return json(data);
        } catch (error) {
          if (!(error instanceof InputError))
            console.error("monitor POST", error);
          return error instanceof InputError
            ? json({ error: error.message }, 400)
            : json({ error: "عملیات انجام نشد. دوباره تلاش کنید." }, 503);
        }
      },
    },
  },
});
