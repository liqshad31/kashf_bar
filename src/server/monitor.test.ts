import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { catalog } from "./channels";
import { messengerCatalog } from "./messenger-channels";
import { channelId, runStartupSync } from "./monitor";
import { resetRubikaState } from "./rubika";

const NOW = Date.parse("2026-12-20T10:00:00Z");
const POST_AT = "2026-12-20T09:00:00+00:00";

const mock = vi.hoisted(() => ({
  sources: [] as Record<string, unknown>[],
  updates: [] as { table: string; values: Record<string, unknown> }[],
  inserts: [] as { table: string; values: unknown }[],
  telegramStats: {
    posts: 0,
    demand: 0,
    lastPost: null as number | null,
    spam: 0,
  },
  channelStats: {
    posts: 0,
    demand: 0,
    lastPost: null as number | null,
  },
}));

vi.mock("./engine", () => ({
  analyzeBatch: vi.fn(async () => new Map()),
}));

vi.mock("../../db/index", async () => {
  const schema = await import("../../db/schema");
  const nameOf = (table: unknown) => {
    if (table === schema.sources) return "sources";
    if (table === schema.telegramPosts) return "telegram_posts";
    if (table === schema.channelPosts) return "channel_posts";
    if (table === schema.messages) return "messages";
    if (table === schema.events) return "events";
    return "unknown";
  };
  const db = {
    select() {
      return {
        from(table: unknown) {
          const read = async () => {
            const name = nameOf(table);
            if (name === "sources") return mock.sources;
            if (name === "telegram_posts") return [mock.telegramStats];
            if (name === "channel_posts") return [mock.channelStats];
            return [];
          };
          return {
            where: () => read(),
            orderBy: () => read(),
            limit: () => read(),
          };
        },
      };
    },
    insert(table: unknown) {
      return {
        values(rows: unknown) {
          mock.inserts.push({ table: nameOf(table), values: rows });
          return {
            onConflictDoUpdate: async () => [],
            onConflictDoNothing: async () => [],
          };
        },
      };
    },
    update(table: unknown) {
      return {
        set(values: Record<string, unknown>) {
          mock.updates.push({ table: nameOf(table), values });
          return { where: async () => [] };
        },
      };
    },
  };
  return { db };
});

const realFetch = globalThis.fetch;

function telegramHtml(id: number, before: number) {
  return `<html><body>
    <div class="tgme_channel_info">
      <div class="tgme_channel_info_header_title"><span>کانال تست</span></div>
      <div class="tgme_channel_info_counter"><span class="counter_value">1.5K</span><span class="counter_type">subscribers</span></div>
    </div>
    <section class="tgme_channel_history js-message_history">
      <a class="tme_messages_more js-messages_more" data-before="${before}" href="/s/testbar?before=${before}"></a>
      <div class="tgme_widget_message js-widget_message" data-post="testbar/${id}">
        <div class="tgme_widget_message_text js-message_text">بار ۲۵ تن میلگرد از اصفهان به بندرعباس</div>
        <a class="tgme_widget_message_date" href="https://t.me/testbar/${id}"><time datetime="${POST_AT}"></time></a>
      </div>
    </section>
  </body></html>`;
}

function eitaaHtml(id: number) {
  return `<html><head><title>ایتا - کانال تست</title></head><body>
    <div class="etme_channel_info_header_title">کانال تست</div>
    <div class="etme_channel_info_counter"><span>1.2هزار دنبال‌کننده</span></div>
    <div class="js-widget_message_wrap">
      <div class="js-widget_message" data-post="testeitaa/${id}">
        <div class="js-message_text">بار ۱۰ تن سیب از مشهد به تهران</div>
        <div class="etme_widget_message_footer">
          <a class="etme_widget_message_date" href="https://eitaa.com/s/testeitaa/${id}"><time datetime="${POST_AT}">09:00</time></a>
        </div>
      </div>
    </div>
  </body></html>`;
}

function sourceRow(overrides: Record<string, unknown>) {
  return {
    id: "",
    name: "",
    enabled: true,
    checked: null,
    error: "",
    count: 0,
    section: "",
    category: "",
    groupName: "",
    language: "فارسی",
    declaredType: "کانال",
    note: "",
    subscribers: 1000,
    hiMark: null,
    loMark: null,
    backfillDone: true,
    posts: 0,
    demand: 0,
    lastPost: null,
    reliability: null,
    spamCount: 0,
    discovered: false,
    due: 0,
    ...overrides,
  };
}

function urlOf(input: RequestInfo | URL) {
  if (typeof input === "string") return input;
  return input instanceof URL ? input.href : input.url;
}

describe("channel catalogues", () => {
  it("has unique ids and no collisions between Telegram and messengers", () => {
    const telegramIds = catalog.map((channel) => `tg:${channel.username}`);
    const messengerIds = messengerCatalog.map((channel) => channel.id);
    const ids = [...telegramIds, ...messengerIds];
    expect(new Set(telegramIds).size).toBe(catalog.length);
    expect(new Set(messengerIds).size).toBe(messengerCatalog.length);
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids.every((id) => channelId.test(id))).toBe(true);
  });

  it("has complete and platform-specific messenger entries", () => {
    expect(messengerCatalog.length).toBeGreaterThan(0);
    expect(new Set(messengerCatalog.map((channel) => channel.section))).toEqual(
      new Set(["بله", "ایتا"]),
    );
    expect(
      messengerCatalog.every(
        (channel) =>
          /^(bale|eitaa):[a-z0-9_]{3,32}$/.test(channel.id) &&
          channel.name &&
          channel.category &&
          channel.language === "فارسی" &&
          channel.declaredType === "کانال" &&
          channel.note &&
          channel.groupName,
      ),
    ).toBe(true);
    expect(
      messengerCatalog.every((channel) =>
        channel.id.startsWith(
          `${channel.section === "بله" ? "bale" : "eitaa"}:`,
        ),
      ),
    ).toBe(true);
  });
});

describe("startup automatic monitoring", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
    delete process.env.RUBIKA_BOT_TOKEN;
    delete process.env.RUBIKA_ACCOUNT_AUTH;
    delete process.env.RUBIKA_ACCOUNT_PRIVATE_KEY;
    delete process.env.RUBIKA_ACCOUNT_SESSION;
    resetRubikaState();
    mock.sources = [];
    mock.updates = [];
    mock.inserts = [];
    mock.telegramStats = { posts: 1, demand: 0, lastPost: NOW, spam: 0 };
    mock.channelStats = { posts: 1, demand: 0, lastPost: NOW };
  });

  afterEach(() => {
    globalThis.fetch = realFetch;
    delete process.env.RUBIKA_BOT_TOKEN;
    resetRubikaState();
    vi.useRealTimers();
  });

  it("runs latestOnly so startup reads only the newest page of each channel", async () => {
    mock.sources = [
      sourceRow({
        id: "tg:testbar",
        name: "کانال تست",
        language: "فارسی - ایران",
        hiMark: 100,
        loMark: 1,
      }),
      sourceRow({
        id: "eitaa:testeitaa",
        name: "کانال تست",
        hiMark: 47879,
        loMark: 1,
      }),
      sourceRow({
        id: "rubika:testnews",
        name: "روبیکا",
        section: "روبیکا",
      }),
    ];
    const urls: string[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = urlOf(input);
      urls.push(url);
      if (url === "https://t.me/s/testbar")
        return new Response(telegramHtml(105, 100), { status: 200 });
      if (url === "https://eitaa.com/testeitaa")
        return new Response(eitaaHtml(47880), { status: 200 });
      throw new Error(`Unexpected fetch: ${url}`);
    }) as unknown as typeof fetch;

    const result = await runStartupSync();

    expect(result).toEqual({ channels: 2, checked: 2, errors: 0, count: 2 });
    expect(urls.sort()).toEqual([
      "https://eitaa.com/testeitaa",
      "https://t.me/s/testbar",
    ]);
    expect(urls.some((url) => url.includes("before="))).toBe(false);
    expect(
      mock.updates.some(
        (update) =>
          update.table === "sources" &&
          update.values.error === "" &&
          update.values.hiMark === 105,
      ),
    ).toBe(true);
    expect(
      mock.updates.some(
        (update) =>
          update.table === "sources" &&
          update.values.error === "" &&
          update.values.hiMark === 47880,
      ),
    ).toBe(true);
  });

  it("retries once after a rate-limit error and clears the source error", async () => {
    mock.sources = [
      sourceRow({
        id: "tg:testbar",
        name: "کانال تست",
        language: "فارسی - ایران",
        hiMark: 100,
        loMark: 1,
      }),
    ];
    const urls: string[] = [];
    let calls = 0;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = urlOf(input);
      urls.push(url);
      calls += 1;
      if (url !== "https://t.me/s/testbar")
        throw new Error(`Unexpected fetch: ${url}`);
      if (calls === 1) {
        return new Response("limited", {
          status: 429,
          headers: { "retry-after": "2" },
        });
      }
      return new Response(telegramHtml(105, 100), { status: 200 });
    }) as unknown as typeof fetch;

    const running = runStartupSync();
    await vi.advanceTimersByTimeAsync(6000);
    const result = await running;

    expect(calls).toBe(2);
    expect(urls).toEqual(["https://t.me/s/testbar", "https://t.me/s/testbar"]);
    expect(result).toEqual({ channels: 1, checked: 1, errors: 0, count: 1 });
    expect(
      mock.updates.some(
        (update) =>
          update.table === "sources" &&
          update.values.error === "" &&
          update.values.hiMark === 105,
      ),
    ).toBe(true);
    expect(
      mock.updates.some(
        (update) =>
          typeof update.values.error === "string" &&
          update.values.error.includes("محدودیت نرخ"),
      ),
    ).toBe(false);
  });

  it("reads Rubika posts at startup when a bot token is configured", async () => {
    process.env.RUBIKA_BOT_TOKEN = "test-bot-token";
    mock.sources = [
      sourceRow({
        id: "rubika:testnews",
        name: "روبیکا",
        section: "روبیکا",
      }),
    ];
    const profileHtml = `<html><body>
      <div class="user-title">خبرهای فوری مهم</div>
      <span class="user-last-message">64,667 مشترک</span>
    </body></html>`;
    const urls: string[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = urlOf(input);
      urls.push(url);
      if (url === "https://rubika.ir/testnews")
        return new Response(profileHtml, { status: 200 });
      if (url.endsWith("/getUpdates")) {
        return new Response(
          JSON.stringify({
            status: "OK",
            next_offset_id: "offset-2",
            updates: [
              {
                type: "NewMessage",
                chat_id: "c0chat",
                new_message: {
                  message_id: "55",
                  text: "بار ۲۵ تن میلگرد از اصفهان به بندرعباس",
                  time: String((NOW - 3600000) / 1000),
                  is_edited: false,
                },
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/getChat"))
        return new Response(
          JSON.stringify({
            status: "OK",
            chat: {
              chat_id: "c0chat",
              chat_type: "Channel",
              title: "خبرهای فوری مهم",
              username: "testnews",
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      throw new Error(`Unexpected fetch: ${url}`);
    }) as unknown as typeof fetch;

    const result = await runStartupSync();

    expect(result).toEqual({ channels: 1, checked: 1, errors: 0, count: 1 });
    expect(urls).toContain("https://rubika.ir/testnews");
    expect(
      mock.updates.some(
        (update) =>
          update.table === "sources" &&
          update.values.error === "" &&
          update.values.count === 1 &&
          update.values.hiMark === NOW - 3600000,
      ),
    ).toBe(true);
  });
});
