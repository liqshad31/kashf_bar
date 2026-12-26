import { and, asc, desc, eq, inArray, lte, or, sql } from "drizzle-orm";
import { load } from "cheerio";
import { db } from "../../db/index";
import {
  channelPosts,
  events,
  messages,
  sources,
  telegramPosts,
} from "../../db/schema";
import { day, hour, type RecordItem, type Source } from "../lib/freight";
import { catalog, channelInfo } from "./channels";
import { messengerCatalog } from "./messenger-channels";
import { classifyRules } from "./classifier";
import { detectSpam } from "./spam";
export { detectSpam, isBotUsername, spamScore } from "./spam";
export { discoverChannels, discoverFromPosts } from "./discovery";
import { detectLanguage } from "./ai";
import { analyze, consolidate, hash } from "./detection";
import { analyzeBatch, type EngineResult } from "./engine";
import {
  fetchBale,
  fetchEitaaPage,
  fetchRubika,
  MessengerError,
  type ChannelPost,
  type MessengerPlatform,
} from "./messengers";
import {
  fetchRubikaAccountPosts,
  fetchRubikaBotPosts,
  rubikaConfig,
} from "./rubika";
import {
  noPreviewReason,
  parsePreview,
  type ParsedPreview,
  type PreviewInfo,
  type TelegramPost,
} from "./telegram";
import {
  buildEntries,
  platformQueries,
  searchProvider,
  webIntelInfo,
  webProviderLabel,
  webSources,
  type WebProvider,
  type WebSearchResult,
} from "./webintel";

const feeds: Record<string, string> = {
  mehr: "https://www.mehrnews.com/rss/tp/25",
  times: "https://www.tehrantimes.com/rss/tp/697",
};
export const telegramChannel = /^tg:[a-z0-9_]{5,32}$/;
export const channelId =
  /^(?:tg:[a-z0-9_]{5,32}|(?:bale|eitaa|rubika):[A-Za-z0-9_]{3,32})$/;
export const platformLabels: Record<string, string> = {
  tg: "تلگرام",
  bale: "بله",
  eitaa: "ایتا",
  rubika: "روبیکا",
};
export function channelPlatform(id: string) {
  const index = id.indexOf(":");
  return index > 0 ? id.slice(0, index) : "";
}
export function channelUsername(id: string) {
  return id.slice(id.indexOf(":") + 1);
}

export function computeReliability(
  source: Source,
  posts: number,
  demand: number,
  spam: number,
): number {
  let score = 50;
  if (posts > 0) score += (demand / posts) * 30;
  score -= (spam / Math.max(posts, 1)) * 20;
  if (source.error) score -= 15;
  if (source.subscribers) {
    score += Math.min(10, Math.log10(source.subscribers + 1) * 2);
  }
  if (posts === 0 && source.checked) score -= 10;
  return Math.max(0, Math.min(100, Math.round(score)));
}
export class InputError extends Error {}
export type Entry = Pick<
  RecordItem,
  "source" | "id" | "url" | "published" | "text"
>;

// Telegram web collector settings, adapted from kashfe_bar/freightmvp/telegram.py for a
// scheduled server job: small page budgets per run, resumable cursors in the sources row.
const RETENTION_DAYS = 31;
const UPDATE_MAX_PAGES = 2;
const BACKFILL_MAX_PAGES = 1;
const PAGE_TIMEOUT_MS = 15000;
const USER_AGENT =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 SmartFreightDiscovery/1.0";

type CollectOptions = { latestOnly?: boolean };

let ready: Promise<void> | null = null;
let startupStarted = false;

/** Errors that mean the public web preview can never be read. */
export function permanentTelegramError(message: string) {
  return (
    message.includes("گروه است و پیش‌نمایش وب ندارد") ||
    message.includes("پیش‌نمایش وب این کانال بسته است") ||
    message.includes("یوزرنیم پیدا نشد یا صفحهٔ عمومی ندارد") ||
    message.includes("HTTP 404") ||
    message.includes("کانال پیدا نشد")
  );
}

async function setup() {
  const existing = await db
    .select({ id: sources.id, error: sources.error })
    .from(sources);
  const have = new Set(existing.map((row) => row.id));
  const previousErrors = new Map(
    existing.map((row) => [row.id, row.error || ""]),
  );
  const base = [
    { id: "mehr", name: "خبرگزاری مهر • اقتصاد", enabled: true },
    { id: "times", name: "تهران تایمز • اقتصاد", enabled: true },
  ].filter((row) => !have.has(row.id));
  if (base.length) await db.insert(sources).values(base).onConflictDoNothing();
  const web = Object.values(webSources).filter((row) => !have.has(row.id));
  if (web.length)
    await db
      .insert(sources)
      .values(web.map((row) => ({ ...row, enabled: false })))
      .onConflictDoNothing();
  for (const row of Object.values(webSources)) {
    if (!have.has(row.id)) continue;
    await db
      .update(sources)
      .set({
        name: row.name,
        section: row.section,
        category: row.category,
        declaredType: row.declaredType,
        note: row.note,
      })
      .where(eq(sources.id, row.id));
  }
  const isPersian = (channel: { language: string }) =>
    channel.language.includes("فارسی");
  const isGroup = (channel: { declaredType: string }) =>
    channel.declaredType.includes("گروه");
  const skipNote =
    "گروه، خصوصی یا بدون پیش‌نمایش وب؛ به‌صورت پیش‌فرض غیرفعال است.";
  const noteFor = (note: string, skipped: boolean) =>
    skipped ? (note ? `${note} — ${skipNote}` : skipNote) : note;
  const defaultTelegramEnabled = (channel: {
    language: string;
    declaredType: string;
  }) => isPersian(channel) && !isGroup(channel);
  const channels = catalog
    .filter((channel) => !have.has(`tg:${channel.username}`))
    .map((channel) => ({
      id: `tg:${channel.username}`,
      name: channel.name,
      enabled: defaultTelegramEnabled(channel),
      due: 0,
      section: channel.section,
      category: channel.category,
      language: channel.language,
      declaredType: channel.declaredType,
      note: channel.note,
    }));
  for (let start = 0; start < channels.length; start += 60) {
    await db
      .insert(sources)
      .values(channels.slice(start, start + 60))
      .onConflictDoNothing();
  }
  // Refresh catalogue metadata. Only readable Persian Telegram channels are
  // enabled by default; groups and channels without a public web preview stay
  // off so each startup does not repeat the same errors.
  for (const channel of catalog) {
    const id = `tg:${channel.username}`;
    if (!have.has(id)) continue;
    const persian = isPersian(channel);
    const skipped =
      isGroup(channel) || permanentTelegramError(previousErrors.get(id) || "");
    await db
      .update(sources)
      .set({
        name: channel.name,
        section: channel.section,
        category: channel.category,
        language: channel.language,
        declaredType: channel.declaredType,
        note: persian ? noteFor(channel.note, skipped) : channel.note,
        ...(persian
          ? {
              enabled: defaultTelegramEnabled(channel) && !skipped,
              due: 0,
            }
          : {}),
      })
      .where(eq(sources.id, id));
  }
  // Verified public Bale and Eitaa freight channels. All are enabled by
  // default and refreshed on every startup.
  const messengerRows = messengerCatalog
    .filter((row) => !have.has(row.id))
    .map((row) => ({ ...row, enabled: true, due: 0 }));
  for (let start = 0; start < messengerRows.length; start += 60) {
    await db
      .insert(sources)
      .values(messengerRows.slice(start, start + 60))
      .onConflictDoNothing();
  }
  for (const row of messengerCatalog) {
    if (!have.has(row.id)) continue;
    const unreadable = permanentTelegramError(previousErrors.get(row.id) || "");
    await db
      .update(sources)
      .set({
        name: row.name,
        section: row.section,
        category: row.category,
        language: row.language,
        declaredType: row.declaredType,
        note: row.note,
        groupName: row.groupName,
        enabled: !unreadable,
        due: 0,
      })
      .where(eq(sources.id, row.id));
  }
}

export async function initialize() {
  if (!ready) {
    ready = setup().catch((error) => {
      ready = null;
      throw error;
    });
  }
  await ready;
  if (!startupStarted && process.env.KASHF_SKIP_STARTUP_SYNC !== "1") {
    startupStarted = true;
    void runStartupSync()
      .then((result) => {
        console.log(
          `Startup sync: checked ${result.checked} of ${result.channels} channels, ${result.errors} errors, ${result.count} new or changed posts.`,
        );
      })
      .catch((error) => console.error("Startup sync failed:", error));
  }
}

export async function snapshot() {
  await initialize();
  const now = Date.now();
  const [list, records] = await Promise.all([
    db
      .select()
      .from(sources)
      .orderBy(desc(sources.enabled), desc(sources.checked), asc(sources.name)),
    db.select().from(messages).orderBy(desc(messages.published)).limit(3001),
  ]);
  return {
    now,
    sources: list,
    items: consolidate(records.slice(0, 3000), list, now),
    truncated: records.length > 3000,
  };
}

export async function ingest(entries: Entry[], news = false) {
  const now = Date.now();
  const eligible = entries.filter(
    (entry) =>
      entry.text.trim() &&
      entry.published <= now + 60000 &&
      entry.published > now - 31 * day,
  );
  const batch = [
    ...new Map(eligible.map((entry) => [entry.id, entry])).values(),
  ];
  if (!batch.length) return 0;
  const known = await db
    .select({ id: messages.id, text: messages.text })
    .from(messages)
    .where(
      inArray(
        messages.id,
        batch.map((entry) => entry.id),
      ),
    );
  const existing = new Map(known.map((entry) => [entry.id, entry.text]));
  const pendingEntries = batch.filter(
    (entry) => existing.get(entry.id) !== entry.text,
  );
  if (!pendingEntries.length) return 0;
  const engineResults = news
    ? new Map<string, EngineResult>()
    : await analyzeBatch(
        pendingEntries.map((entry) => ({
          id: entry.id,
          text: entry.text,
          publishedAt: entry.published,
        })),
      );
  const changed = pendingEntries.map((entry) => ({
    ...entry,
    analysis: analyze(
      entry.text,
      entry.published,
      news,
      engineResults.get(entry.id) ?? null,
    ),
  }));
  const fresh = changed.filter((row) => !existing.has(row.id));
  if (fresh.length)
    await db.insert(messages).values(fresh).onConflictDoNothing();
  for (const entry of changed.filter((row) => existing.has(row.id))) {
    await db.transaction(async (transaction) => {
      await transaction.insert(events).values({
        message: entry.id,
        at: now,
        action: "edit",
        detail: existing.get(entry.id)!,
      });
      await transaction
        .update(messages)
        .set({
          text: entry.text,
          analysis: entry.analysis,
          verdict: null,
          reviewed: null,
          note: "",
        })
        .where(eq(messages.id, entry.id));
    });
  }
  return changed.length;
}

export async function reanalyze(limit = 500) {
  await initialize();
  const [rows, posts] = await Promise.all([
    db.select().from(messages).orderBy(desc(messages.published)),
    db.select().from(telegramPosts),
  ]);
  const pending = rows.filter((row) => !row.analysis?.engine).slice(0, limit);
  let updated = 0;
  const CHUNK = 40;
  for (let index = 0; index < pending.length; index += CHUNK) {
    const chunk = pending.slice(index, index + CHUNK);
    const engineMap = await analyzeBatch(
      chunk.map((row) => ({
        id: row.id,
        text: row.text,
        publishedAt: row.published,
      })),
    );
    for (const row of chunk) {
      const news =
        row.source === "mehr" ||
        row.source === "times" ||
        row.analysis?.status === "signal";
      const fresh = analyze(
        row.text,
        row.published,
        news,
        engineMap.get(row.id) ?? null,
      );
      // Keep AI enrichment already attached to this record.
      const carried = Object.fromEntries(
        Object.entries(row.analysis ?? {}).filter(([key]) =>
          key.startsWith("ai"),
        ),
      );
      await db
        .update(messages)
        .set({ analysis: { ...fresh, ...carried } })
        .where(eq(messages.id, row.id));
      updated++;
    }
  }
  let postsUpdated = 0;
  for (let index = 0; index < posts.length; index += CHUNK) {
    const chunk = posts.slice(index, index + CHUNK);
    const engineMap = await analyzeBatch(
      chunk.map((post) => ({
        id: post.id,
        text: post.text,
        publishedAt: post.published,
      })),
    );
    for (const post of chunk) {
      const result = engineMap.get(post.id);
      if (!result) continue;
      await db
        .update(telegramPosts)
        .set({ klass: result.label, confidence: result.confidence })
        .where(eq(telegramPosts.id, post.id));
      postsUpdated++;
    }
  }
  const after = await db.select({ analysis: messages.analysis }).from(messages);
  return {
    total: rows.length,
    updated,
    withEngine: after.filter((row) => row.analysis?.engine).length,
    postsUpdated,
  };
}

function headlines(xml: string, source: string) {
  const feed = load(xml, { xml: true });
  const rows: Entry[] = [];
  if (!feed("item").length)
    throw new InputError("ساختار خوراک خبری قابل خواندن نیست.");
  feed("item").each((_, node) => {
    const entry = feed(node);
    const text = load(
      entry.find("title").text() + " — " + entry.find("description").text(),
    )
      .text()
      .trim()
      .slice(0, 1500);
    const url = entry.find("link").text().trim();
    const published = Date.parse(entry.find("pubDate").text());
    if (
      !/^https?:\/\/(?:www\.)?(?:mehrnews|tehrantimes)\.com\//i.test(url) ||
      !Number.isFinite(published)
    )
      return;
    if (
      /صادرات|ترانزیت|بارگیری|حمل.ونقل|حمل و نقل|واردات|گمرک|محموله|بندر|ناوگان|freight|export|import\b|transport|transit|logistics|cargo|shipping/i.test(
        text,
      )
    ) {
      rows.push({ source, text, published, url, id: `${source}:${hash(url)}` });
    }
  });
  return rows;
}

// ------------------------------------------------------------------ Telegram web collector
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function fetchPage(url: string) {
  let response: Response;
  try {
    response = await fetch(url, {
      redirect: "follow",
      signal: AbortSignal.timeout(PAGE_TIMEOUT_MS),
      headers: {
        "User-Agent": USER_AGENT,
        "Accept-Language": "en-US,en;q=0.8,fa;q=0.6",
        Accept: "text/html,application/xhtml+xml",
      },
    });
  } catch {
    throw new InputError("اتصال به تلگرام برقرار نشد. دوباره تلاش کنید.");
  }
  if (response.status === 429) {
    const retry = response.headers.get("retry-after");
    throw new InputError(
      `تلگرام محدودیت نرخ اعلام کرد${retry ? ` (${retry} ثانیه)` : ""}؛ بررسی بعدی به تعویق افتاد.`,
    );
  }
  if (response.status === 404)
    throw new InputError("کانال پیدا نشد (HTTP 404).");
  if (!response.ok)
    throw new InputError(`دریافت ناموفق (HTTP ${response.status}).`);
  const body = await response.text();
  if (body.length > 2_500_000)
    throw new InputError("اندازهٔ پاسخ بیش از حد مجاز است.");
  return body;
}

type CollectorState = { pages: number; seen: Map<number, TelegramPost> };

async function telegramPages(
  username: string,
  state: CollectorState,
  startBefore: number | null,
  limit: number,
  stop: (preview: ParsedPreview) => boolean,
) {
  let before = startBefore;
  let pages = 0;
  let last: ParsedPreview | null = null;
  while (pages < limit) {
    if (state.pages > 0) await sleep(1200 + Math.random() * 600);
    const url =
      `https://t.me/s/${username}` + (before ? `?before=${before}` : "");
    const preview = parsePreview(await fetchPage(url), username);
    state.pages++;
    pages++;
    last = preview;
    for (const post of preview.posts) state.seen.set(post.msgId, post);
    if (stop(preview) || !preview.before || !preview.posts.length) break;
    before = preview.before;
  }
  return last;
}

async function collectTelegram(source: Source, options: CollectOptions = {}) {
  const username = source.id.slice(3);
  const state: CollectorState = { pages: 0, seen: new Map() };
  const now = Date.now();
  const cutoff = new Date(now - RETENTION_DAYS * day)
    .toISOString()
    .slice(0, 10);
  let hi = source.hiMark ?? null;
  let lo = source.loMark ?? null;
  let backfillDone = Boolean(source.backfillDone);
  let info: PreviewInfo = {};
  let gap = false;
  let stopped = "";

  // First page: channel info + newest posts.
  const first = await telegramPages(username, state, null, 1, () => true);
  if (!first) throw new InputError("پاسخ تلگرام خوانده نشد.");
  const reason = noPreviewReason(first);
  if (reason) throw new InputError(reason);
  info = first.info;
  const firstIds = first.posts.map((post) => post.msgId);
  if (hi === null) {
    hi = firstIds.length ? Math.max(...firstIds) : null;
    lo = firstIds.length ? Math.min(...firstIds) : null;
    const newestDate = first.posts.length
      ? first.posts.map((post) => post.date.slice(0, 10)).sort()[0]
      : cutoff;
    backfillDone = !first.posts.length || !lo || lo <= 1 || newestDate < cutoff;
  } else if (options.latestOnly) {
    // Startup pass only reads the newest page to keep the boot fast.
    if (firstIds.length) hi = Math.max(hi, ...firstIds);
  } else {
    // Update walk: newest page down to the last seen id, with a bounded page budget.
    let reached = first.posts.some((post) => post.msgId <= hi!);
    if (!reached && firstIds.length && first.before) {
      let cursor: number | null = first.before;
      const knownHi = hi;
      const last = await telegramPages(
        username,
        state,
        cursor,
        UPDATE_MAX_PAGES - 1,
        (preview) =>
          preview.posts.some((post) => post.msgId <= knownHi) ||
          !preview.before,
      );
      if (
        last &&
        !last.posts.some((post) => post.msgId <= knownHi) &&
        last.before
      )
        gap = true;
    }
    const seenIds = [...state.seen.keys()];
    if (seenIds.length) hi = Math.max(hi!, ...seenIds);

    // Backfill walk: continue below lo_mark, one page per run, down to the 31-day window.
    if (!backfillDone && lo && lo > 1) {
      for (
        let page = 0;
        page < BACKFILL_MAX_PAGES && !backfillDone && lo && lo > 1;
        page++
      ) {
        if (state.pages > 0) await sleep(1200 + Math.random() * 600);
        const preview = parsePreview(
          await fetchPage(`https://t.me/s/${username}?before=${lo}`),
          username,
        );
        state.pages++;
        const older = preview.posts.filter((post) => post.msgId < lo!);
        for (const post of older) state.seen.set(post.msgId, post);
        if (!older.length) {
          backfillDone = true;
          break;
        }
        const ids = older.map((post) => post.msgId);
        const oldestDate = older
          .map((post) => post.date.slice(0, 10))
          .sort()[0];
        lo = Math.min(lo!, ...ids);
        if (lo <= 1 || (oldestDate && oldestDate < cutoff)) {
          backfillDone = true;
          stopped = "رسیدن به مرز ۳۱ روز";
        }
      }
    }
  }

  // Save every extracted post with its rule-based class and fields, like tg_upsert_posts.
  const fetchedAt = Date.now();
  const saved = [...state.seen.values()]
    .sort((a, b) => a.msgId - b.msgId)
    .map((post) => {
      const classification = classifyRules(post.text);
      const spamResult = detectSpam(post.text);
      const eligible =
        Boolean(post.text.trim()) &&
        post.published <= now + 60000 &&
        post.published > now - RETENTION_DAYS * day &&
        !spamResult.isSpam;
      return {
        id: `${source.id}:${post.msgId}`,
        source: source.id,
        msgId: post.msgId,
        published: post.published,
        date: post.date,
        text: post.text,
        mediaType: post.mediaType,
        media: post.media,
        links: post.links,
        hashtags: post.hashtags,
        views: post.views,
        forwards: post.forwards,
        replies: post.replies,
        author: post.author,
        forwardedFrom: post.forwardedFrom,
        replyTo: post.replyTo,
        edited: post.edited,
        url: post.url,
        klass: classification.klass,
        confidence: classification.confidence,
        fields: classification.fields,
        ingested: eligible,
        fetched: fetchedAt,
        spam: spamResult.isSpam,
        translation: null as string | null,
      };
    });
  // FreightMVP drives classification and field extraction for stored posts.
  const engineMap = await analyzeBatch(
    saved.map((row) => ({
      id: row.id,
      text: row.text,
      publishedAt: row.published,
    })),
  );
  for (const row of saved) {
    const powered = engineMap.get(row.id);
    if (!powered) continue;
    row.klass = powered.label;
    row.confidence = powered.confidence;
  }
  const foreign = !(source.language || "").includes("فارسی");
  if (foreign) {
    for (const row of saved) {
      try {
        const lang = await detectLanguage(row.text);
        row.translation = lang.translation || null;
      } catch {
        row.translation = null;
      }
    }
  }
  for (const row of saved) {
    await db
      .insert(telegramPosts)
      .values(row)
      .onConflictDoUpdate({
        target: telegramPosts.id,
        set: {
          published: row.published,
          date: row.date,
          text: row.text,
          mediaType: row.mediaType,
          media: row.media,
          links: row.links,
          hashtags: row.hashtags,
          views: row.views,
          forwards: row.forwards,
          replies: row.replies,
          author: row.author,
          forwardedFrom: row.forwardedFrom,
          replyTo: row.replyTo,
          edited: row.edited,
          url: row.url,
          klass: row.klass,
          confidence: row.confidence,
          fields: row.fields,
          ingested: row.ingested,
          fetched: row.fetched,
          spam: row.spam,
          translation: row.translation,
        },
      });
  }

  // Feed the freight analyser with the eligible posts. It re-runs on edited text and logs the old text.
  const entries: Entry[] = saved
    .filter(
      (row) =>
        row.text.trim() &&
        row.published <= now + 60000 &&
        row.published > now - RETENTION_DAYS * day,
    )
    .map((row) => ({
      id: row.id,
      source: source.id,
      url: row.url,
      published: row.published,
      text: row.text,
    }));
  const count = await ingest(entries);
  const [stats] = await db
    .select({
      posts: sql<number>`count(*)::int`,
      demand: sql<number>`(count(*) filter (where ${telegramPosts.klass} like 'DEMAND%'))::int`,
      lastPost: sql<string>`coalesce(max(${telegramPosts.published}), 0)::text`,
      spam: sql<number>`(count(*) filter (where ${telegramPosts.spam} = true))::int`,
    })
    .from(telegramPosts)
    .where(eq(telegramPosts.source, source.id));
  const title =
    source.name.startsWith("@") && info.title ? info.title : source.name;
  await db
    .update(sources)
    .set({
      name: title,
      checked: now,
      error: "",
      count: state.seen.size,
      subscribers: info.subscribers ?? source.subscribers ?? null,
      hiMark: hi,
      loMark: lo,
      backfillDone,
      posts: Number(stats?.posts || 0),
      demand: Number(stats?.demand || 0),
      lastPost: Number(stats?.lastPost || 0) || null,
      spamCount: Number(stats?.spam || 0),
      reliability: computeReliability(
        source,
        Number(stats?.posts || 0),
        Number(stats?.demand || 0),
        Number(stats?.spam || 0),
      ),
      due: gap || !backfillDone ? now + 2 * 60000 : now + 15 * 60000,
    })
    .where(eq(sources.id, source.id));
  void stopped;
  return { count, seen: state.seen.size };
}

function toInputError(error: unknown) {
  return error instanceof MessengerError
    ? new InputError(error.message)
    : error;
}

async function storeChannelPosts(
  source: Source,
  platform: MessengerPlatform,
  posts: ChannelPost[],
  now: number,
) {
  const fetchedAt = Date.now();
  const rows = [...posts]
    .sort((first, second) => first.published - second.published)
    .map((post) => {
      const spam = detectSpam(post.text).isSpam;
      const eligible =
        Boolean(post.text.trim()) &&
        post.published <= now + 60000 &&
        post.published > now - RETENTION_DAYS * day &&
        !spam;
      return {
        id: `${source.id}:${post.postId}`,
        source: source.id,
        platform,
        postId: post.postId,
        published: post.published,
        date: post.date,
        text: post.text,
        url: post.url,
        mediaType: post.mediaType,
        media: post.media,
        links: post.links,
        hashtags: post.hashtags,
        views: post.views,
        author: post.author,
        edited: post.edited,
        ingested: eligible,
        fetched: fetchedAt,
      };
    });
  const engineMap = await analyzeBatch(
    rows.map((row) => ({
      id: row.id,
      text: row.text,
      publishedAt: row.published,
    })),
  );
  for (const row of rows) {
    const powered = engineMap.get(row.id);
    await db
      .insert(channelPosts)
      .values({
        ...row,
        klass: powered?.label ?? null,
        confidence: powered?.confidence ?? null,
      })
      .onConflictDoUpdate({
        target: channelPosts.id,
        set: {
          published: row.published,
          date: row.date,
          text: row.text,
          url: row.url,
          mediaType: row.mediaType,
          media: row.media,
          links: row.links,
          hashtags: row.hashtags,
          views: row.views,
          author: row.author,
          edited: row.edited,
          klass: powered?.label ?? null,
          confidence: powered?.confidence ?? null,
          ingested: row.ingested,
          fetched: row.fetched,
        },
      });
  }
  const entries: Entry[] = rows
    .filter((row) => row.ingested)
    .map((row) => ({
      id: row.id,
      source: source.id,
      url: row.url,
      published: row.published,
      text: row.text,
    }));
  const count = await ingest(entries);
  const [stats] = await db
    .select({
      posts: sql<number>`count(*)::int`,
      demand: sql<number>`(count(*) filter (where ${channelPosts.klass} like 'DEMAND%'))::int`,
      lastPost: sql<string>`coalesce(max(${channelPosts.published}), 0)::text`,
    })
    .from(channelPosts)
    .where(eq(channelPosts.source, source.id));
  return {
    count,
    stats: {
      posts: Number(stats?.posts || 0),
      demand: Number(stats?.demand || 0),
      lastPost: Number(stats?.lastPost || 0) || null,
    },
  };
}

async function collectBale(source: Source) {
  const username = channelUsername(source.id);
  const now = Date.now();
  let data;
  try {
    data = await fetchBale(username);
  } catch (error) {
    throw toInputError(error);
  }
  if (!data.profile && !data.posts.length)
    throw new InputError("کانال بله با این نشانی پیدا نشد.");
  const stored = await storeChannelPosts(source, "bale", data.posts, now);
  const profile = data.profile;
  const title = profile?.title || data.page.title || source.name;
  await db
    .update(sources)
    .set({
      name: title,
      checked: now,
      error: "",
      count: data.posts.length,
      subscribers: profile?.subscribers ?? source.subscribers ?? null,
      hiMark: data.posts.length
        ? Math.max(...data.posts.map((post) => post.published))
        : (source.hiMark ?? null),
      loMark: data.posts.length
        ? Math.min(...data.posts.map((post) => post.published))
        : (source.loMark ?? null),
      backfillDone: true,
      section: source.section || "بله",
      category: source.category || "کانال بله",
      declaredType: source.declaredType || "کانال",
      note: source.note || (profile?.description || "").slice(0, 200),
      posts: stored.stats.posts,
      demand: stored.stats.demand,
      lastPost: stored.stats.lastPost,
      spamCount: 0,
      reliability: computeReliability(
        source,
        stored.stats.posts,
        stored.stats.demand,
        0,
      ),
      due: now + 15 * 60000,
    })
    .where(eq(sources.id, source.id));
  return { count: stored.count, seen: data.posts.length };
}

async function collectEitaa(source: Source, options: CollectOptions = {}) {
  const username = channelUsername(source.id);
  const now = Date.now();
  const cutoff = new Date(now - RETENTION_DAYS * day)
    .toISOString()
    .slice(0, 10);
  let hi = source.hiMark ?? null;
  let lo = source.loMark ?? null;
  let backfillDone = Boolean(source.backfillDone);
  let title = "";
  let subscribers = source.subscribers ?? null;
  let description = "";
  const seen = new Map<string, ChannelPost>();
  let pages = 0;
  const load = async (before?: number | null) => {
    if (pages > 0) await sleep(1200 + Math.random() * 600);
    pages++;
    const page = await fetchEitaaPage(username, before);
    for (const post of page.posts) seen.set(post.postId, post);
    if (page.title) title = page.title;
    if (page.subscribers != null) subscribers = page.subscribers;
    if (page.description) description = page.description;
    return page;
  };
  let first;
  try {
    first = await load(null);
  } catch (error) {
    throw toInputError(error);
  }
  if (!first.title && !first.posts.length)
    throw new InputError("کانال ایتا با این نشانی پیدا نشد.");
  if (!first.posts.length)
    throw new InputError(
      "پست عمومی در دسترس نیست؛ این نشانی گروه، کانال خصوصی یا بدون پیش‌نمایش وب است.",
    );
  const idsOf = (list: ChannelPost[]) =>
    list.map((post) => Number(post.postId)).filter((id) => Number.isFinite(id));
  const firstIds = idsOf(first.posts);
  if (hi === null) {
    hi = first.hi ?? null;
    lo = first.lo ?? null;
    const newestDate = first.posts
      .map((post) => post.date.slice(0, 10))
      .sort()[0];
    backfillDone = !lo || lo <= 1 || Boolean(newestDate && newestDate < cutoff);
  } else if (options.latestOnly) {
    // Startup pass only reads the newest page to respect Eitaa rate limits.
    if (firstIds.length) hi = Math.max(hi, ...firstIds);
    if (lo === null) lo = first.lo ?? null;
  } else {
    let reached = firstIds.some((id) => id <= hi!);
    if (!reached && first.before) {
      let cursor = first.before;
      for (let page = 0; page < UPDATE_MAX_PAGES - 1 && !reached; page++) {
        let older;
        try {
          older = await load(cursor);
        } catch {
          break;
        }
        const ids = idsOf(older.posts);
        reached = ids.some((id) => id <= hi!);
        if (!ids.length || !older.before || older.before === cursor) break;
        cursor = older.before;
      }
    }
    const seenIds = [...seen.keys()]
      .map(Number)
      .filter((id) => Number.isFinite(id));
    if (seenIds.length) hi = Math.max(hi!, ...seenIds);
    if (!backfillDone && lo && lo > 1) {
      for (let page = 0; page < BACKFILL_MAX_PAGES && !backfillDone; page++) {
        let older;
        try {
          older = await load(lo);
        } catch {
          break;
        }
        const old = older.posts.filter((post) => Number(post.postId) < lo!);
        if (!old.length) {
          backfillDone = true;
          break;
        }
        const ids = idsOf(old);
        lo = Math.min(lo, ...ids);
        const oldestDate = old.map((post) => post.date.slice(0, 10)).sort()[0];
        if (lo <= 1 || (oldestDate && oldestDate < cutoff)) backfillDone = true;
      }
    }
  }
  const posts = [...seen.values()];
  const stored = await storeChannelPosts(source, "eitaa", posts, now);
  await db
    .update(sources)
    .set({
      name: title || source.name,
      checked: now,
      error: "",
      count: posts.length,
      subscribers,
      hiMark: hi,
      loMark: lo,
      backfillDone,
      section: source.section || "ایتا",
      category: source.category || "کانال ایتا",
      declaredType: source.declaredType || "کانال",
      note: source.note || description.slice(0, 200),
      posts: stored.stats.posts,
      demand: stored.stats.demand,
      lastPost: stored.stats.lastPost,
      spamCount: 0,
      reliability: computeReliability(
        source,
        stored.stats.posts,
        stored.stats.demand,
        0,
      ),
      due: !backfillDone ? now + 2 * 60000 : now + 15 * 60000,
    })
    .where(eq(sources.id, source.id));
  return { count: stored.count, seen: posts.length };
}

async function collectRubika(
  source: Source,
): Promise<{ count: number; seen: number }> {
  const username = channelUsername(source.id);
  const now = Date.now();
  const config = rubikaConfig();
  if (config.mode === "error") throw new InputError(config.message);
  if (config.mode === "none") {
    let data;
    try {
      data = await fetchRubika(username);
    } catch (error) {
      throw toInputError(error);
    }
    const profile = data.profile!;
    const [stats] = await db
      .select({
        posts: sql<number>`count(*)::int`,
        demand: sql<number>`(count(*) filter (where ${channelPosts.klass} like 'DEMAND%'))::int`,
        lastPost: sql<string>`coalesce(max(${channelPosts.published}), 0)::text`,
      })
      .from(channelPosts)
      .where(eq(channelPosts.source, source.id));
    const posts = Number(stats?.posts || 0);
    const demand = Number(stats?.demand || 0);
    const lastPost = Number(stats?.lastPost || 0) || null;
    // Without a bot token or account session Rubika only gives the public
    // profile. Keep the source healthy and refresh its metadata instead of
    // recording the same access error forever.
    await db
      .update(sources)
      .set({
        name: profile.title,
        subscribers: profile.subscribers ?? source.subscribers ?? null,
        section: source.section || "روبیکا",
        category: source.category || "کانال روبیکا",
        declaredType: source.declaredType || "کانال",
        note: (profile.description || source.note || "").slice(0, 200),
        checked: now,
        error: "",
        count: 0,
        backfillDone: true,
        posts,
        demand,
        lastPost,
        reliability: computeReliability(
          { ...source, error: "" },
          posts,
          demand,
          0,
        ),
        due: now + 15 * 60000,
      })
      .where(eq(sources.id, source.id));
    return { count: 0, seen: 0 };
  }
  let profile = null;
  try {
    const data = await fetchRubika(username);
    profile = data.profile;
  } catch (error) {
    if (!(error instanceof MessengerError)) throw error;
  }
  let posts: ChannelPost[] = [];
  try {
    posts =
      config.mode === "bot"
        ? await fetchRubikaBotPosts(username)
        : await fetchRubikaAccountPosts(username);
  } catch (error) {
    throw toInputError(error);
  }
  if (!profile && !posts.length) {
    try {
      await fetchRubika(username);
    } catch (error) {
      throw toInputError(error);
    }
    throw new InputError(
      "کانال روبیکا با این نشانی پیدا نشد یا صفحهٔ عمومی ندارد.",
    );
  }
  const stored = await storeChannelPosts(source, "rubika", posts, now);
  await db
    .update(sources)
    .set({
      name: profile?.title || source.name,
      subscribers: profile?.subscribers ?? source.subscribers ?? null,
      section: source.section || "روبیکا",
      category: source.category || "کانال روبیکا",
      declaredType: source.declaredType || "کانال",
      note: (profile?.description || source.note || "").slice(0, 200),
      checked: now,
      error: "",
      count: posts.length,
      hiMark: posts.length
        ? Math.max(...posts.map((post) => post.published))
        : (source.hiMark ?? null),
      loMark: posts.length
        ? Math.min(...posts.map((post) => post.published))
        : (source.loMark ?? null),
      backfillDone: true,
      posts: stored.stats.posts,
      demand: stored.stats.demand,
      lastPost: stored.stats.lastPost,
      spamCount: 0,
      reliability: computeReliability(
        { ...source, error: "" },
        stored.stats.posts,
        stored.stats.demand,
        0,
      ),
      due: now + 15 * 60000,
    })
    .where(eq(sources.id, source.id));
  return { count: stored.count, seen: posts.length };
}

async function collectWeb(source: Source, provider: WebProvider) {
  const info = webIntelInfo();
  if (!info[provider].configured)
    throw new InputError(
      `کلید ${webProviderLabel(provider)} در تنظیمات پروژه ثبت نشده است.`,
    );
  const results: WebSearchResult[] = [];
  const errors: string[] = [];
  for (const query of platformQueries.slice(0, 3)) {
    try {
      results.push(...(await searchProvider(provider, query, 6)));
    } catch (error) {
      errors.push(error instanceof Error ? error.message : "جستجو ناموفق بود.");
      if (/کلید|ثبت نشده|رد شد|اعتبار /.test(errors[0])) break;
    }
  }
  if (!results.length && errors.length) throw new InputError(errors[0]);
  const { entries } = buildEntries(source.id, results);
  const count = await ingest(entries);
  return { count, seen: results.length };
}

async function collect(source: Source, options: CollectOptions = {}) {
  if (telegramChannel.test(source.id)) return collectTelegram(source, options);
  const platform = channelPlatform(source.id);
  if (platform === "bale") return collectBale(source);
  if (platform === "eitaa") return collectEitaa(source, options);
  if (platform === "rubika") return collectRubika(source);
  if (source.id === "web:tavily") return collectWeb(source, "tavily");
  if (source.id === "web:firecrawl") return collectWeb(source, "firecrawl");
  const url = feeds[source.id];
  if (!url) throw new InputError("منبع ناشناخته است.");
  const response = await fetch(url, {
    redirect: "error",
    signal: AbortSignal.timeout(8500),
    headers: { "User-Agent": "KashfBar/1.0" },
  });
  if (!response.ok)
    throw new InputError(`دریافت ناموفق (HTTP ${response.status})`);
  const body = await response.text();
  if (body.length > 2500000)
    throw new InputError("اندازهٔ پاسخ بیش از حد مجاز است.");
  const rows = headlines(body, source.id);
  const count = await ingest(rows, true);
  return { count, seen: rows.length };
}

async function runCollect(list: (typeof sources.$inferSelect)[]) {
  const now = Date.now();
  let checked = 0;
  let errors = 0;
  let count = 0;
  for (const source of list) {
    const [lease] = await db
      .update(sources)
      .set({ due: now + 2 * 60000 })
      .where(and(eq(sources.id, source.id), eq(sources.due, source.due)))
      .returning({ id: sources.id });
    if (!lease) continue;
    let ingested = 0;
    let error = "";
    let seen = 0;
    try {
      const result = await collect(source);
      ingested = result.count;
      seen = result.seen;
    } catch (failure) {
      error =
        failure instanceof InputError
          ? failure.message
          : "دریافت یا پردازش منبع ناموفق بود. دوباره تلاش کنید.";
    }
    if (error) {
      const permanent = permanentTelegramError(error);
      await db
        .update(sources)
        .set({
          checked: now,
          error,
          due: now + (channelId.test(source.id) ? hour : 45 * 60000),
          ...(permanent ? { enabled: false } : {}),
        })
        .where(eq(sources.id, source.id));
    } else if (!channelId.test(source.id)) {
      await db
        .update(sources)
        .set({ checked: now, error: "", count: seen, due: now + 45 * 60000 })
        .where(eq(sources.id, source.id));
    }
    checked++;
    if (error) errors++;
    count += ingested;
  }
  return { checked, errors, count };
}

export async function synchronize(id?: string, scheduled = false) {
  await initialize();
  const now = Date.now();
  const due = scheduled
    ? lte(sources.due, now)
    : or(lte(sources.checked, now - 60000), eq(sources.due, 0));
  const list = await db
    .select()
    .from(sources)
    .where(
      and(eq(sources.enabled, true), id ? eq(sources.id, id) : undefined, due),
    )
    .orderBy(asc(sources.due))
    .limit(5);
  return runCollect(list);
}

type StartupSyncResult = {
  channels: number;
  checked: number;
  errors: number;
  count: number;
};

async function startupCollect(
  source: Source,
  platform: "tg" | "bale" | "eitaa" | "rubika",
): Promise<{ count: number; error: string }> {
  const now = Date.now();
  const attempt = async () => {
    try {
      const result = await collect(source, { latestOnly: true });
      return { count: result.count, error: "" };
    } catch (failure) {
      return {
        count: 0,
        error:
          failure instanceof InputError
            ? failure.message
            : "دریافت یا پردازش منبع ناموفق بود. دوباره تلاش کنید.",
      };
    }
  };
  let result = await attempt();
  if (
    result.error &&
    /429|محدودیت نرخ|اتصال به تلگرام برقرار نشد/.test(result.error)
  ) {
    await sleep(platform === "eitaa" ? 10000 : 4500);
    result = await attempt();
  }
  if (result.error) {
    const permanent = permanentTelegramError(result.error);
    await db
      .update(sources)
      .set({
        checked: now,
        error: result.error,
        due: now + hour,
        ...(permanent ? { enabled: false } : {}),
      })
      .where(eq(sources.id, source.id));
  }
  return result;
}

// Extract the latest posts of every enabled Persian Telegram channel and every
// Bale/Eitaa channel once per platform start. Runs in the background so the
// dashboard opens immediately with the saved posts, then picks up new ones.
export async function runStartupSync(): Promise<StartupSyncResult> {
  const rows = await db.select().from(sources).where(eq(sources.enabled, true));
  const rubika = rubikaConfig().mode !== "none";
  const candidates = rows.filter((source) => {
    if (telegramChannel.test(source.id)) {
      const language =
        source.language ||
        channelInfo(channelUsername(source.id))?.language ||
        "";
      return language.includes("فارسی");
    }
    if (source.id.startsWith("rubika:")) return rubika;
    return source.id.startsWith("bale:") || source.id.startsWith("eitaa:");
  });
  const groups: Record<"tg" | "bale" | "eitaa" | "rubika", typeof candidates> =
    {
      tg: [],
      bale: [],
      eitaa: [],
      rubika: [],
    };
  for (const source of candidates) {
    const platform = channelPlatform(source.id);
    if (
      platform === "tg" ||
      platform === "bale" ||
      platform === "eitaa" ||
      platform === "rubika"
    )
      groups[platform].push(source);
  }
  const totals: StartupSyncResult = {
    channels: candidates.length,
    checked: 0,
    errors: 0,
    count: 0,
  };
  async function runGroup(
    list: typeof candidates,
    concurrency: number,
    gapMs: number,
  ) {
    let next = 0;
    async function worker() {
      while (next < list.length) {
        const source = list[next++];
        if (!source) break;
        const result = await startupCollect(
          source,
          channelPlatform(source.id) as "tg" | "bale" | "eitaa" | "rubika",
        );
        totals.checked += 1;
        if (result.error) totals.errors += 1;
        totals.count += result.count;
        if (next < list.length) await sleep(gapMs);
      }
    }
    await Promise.all(
      Array.from({ length: Math.min(concurrency, list.length) }, worker),
    );
  }
  await Promise.all([
    runGroup(groups.tg, 3, 400),
    runGroup(groups.bale, 4, 350),
    runGroup(groups.eitaa, 1, 3200),
    runGroup(groups.rubika, 1, 1000),
  ]);
  return totals;
}

// Explicit bulk update from the sources page: run up to five enabled sources,
// oldest scheduled first, without waiting for the one-minute gate.
export async function synchronizeMany(ids: string[]) {
  await initialize();
  const unique = [...new Set(ids)].slice(0, 300);
  if (!unique.length) return { checked: 0, errors: 0, count: 0 };
  const list = await db
    .select()
    .from(sources)
    .where(and(eq(sources.enabled, true), inArray(sources.id, unique)))
    .orderBy(asc(sources.due))
    .limit(5);
  return runCollect(list);
}
