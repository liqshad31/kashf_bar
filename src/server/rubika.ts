import { createCipheriv, createDecipheriv, createSign } from "node:crypto";
import { MessengerError, type ChannelPost } from "./messengers";

// Optional Rubika readers. Without configuration the collector only reads the
// public profile page. A bot token reads new posts of channels where the bot
// is an admin, and an account session reads the latest posts from any public
// channel. Secrets come from environment variables and are never logged.

const BOT_BASE = "https://botapi.rubika.ir/v3";
const DC_URL = "https://getdcmess.iranlms.ir/";
const RUBIKA_BASE = "https://rubika.ir";
const API_TIMEOUT_MS = 15000;
const POLL_TTL_MS = 500;
const USER_AGENT =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 KashfBar/1.0";
const ACCOUNT_CLIENT = {
  app_name: "Main",
  app_version: "2.4.6",
  platform: "PWA",
  package: "m.rubika.ir",
  lang_code: "fa",
};
const ZERO_IV = Buffer.alloc(16, 0);

export type RubikaConfig =
  | { mode: "none" }
  | { mode: "bot"; token: string }
  | { mode: "account"; auth: string; privateKey: string }
  | { mode: "error"; message: string };

type BotChat = { username: string; title: string };

let botOffset = "";
let botPolledAt = 0;
let botPolling: Promise<void> | null = null;
const botPosts = new Map<string, Map<string, ChannelPost>>();
const botChats = new Map<string, BotChat>();
let accountApis: Promise<string[]> | null = null;

/** Clear in-memory cursors. Used by tests. */
export function resetRubikaState() {
  botOffset = "";
  botPolledAt = 0;
  botPolling = null;
  botPosts.clear();
  botChats.clear();
  accountApis = null;
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

function clean(value: unknown) {
  return String(value ?? "")
    .replace(/\u00a0/g, " ")
    .replace(/[ \t]+/g, " ")
    .replace(/\n\s*\n+/g, "\n")
    .trim();
}

function unique(values: string[]) {
  return [...new Set(values.filter(Boolean))];
}

function hashtagsOf(text: string) {
  return unique(
    Array.from(text.matchAll(/#[\p{L}\p{N}_\u200c]+/gu), (match) => match[0]),
  );
}

function linksOf(text: string) {
  return unique(
    Array.from(text.matchAll(/https?:\/\/[^\s<>"']+/g), (match) =>
      match[0].replace(/[.,;:!?)\]]+$/, ""),
    ),
  );
}

function normalizeTime(raw: unknown): number {
  const value = Number(raw);
  if (!Number.isFinite(value) || value <= 0) return 0;
  return value < 1e12 ? Math.trunc(value * 1000) : Math.trunc(value);
}

function mediaInfo(file: unknown) {
  const info = asRecord(file);
  const name = String(info.file_name ?? info.name ?? "");
  const type = String(info.type ?? "");
  if (/image|photo/i.test(type) || /\.(jpe?g|png|gif|webp)$/i.test(name))
    return { mediaType: "photo", media: [] as string[] };
  if (/video/i.test(type) || /\.(mp4|mov|mkv|webm)$/i.test(name))
    return { mediaType: "video", media: [] as string[] };
  if (/voice|music|audio/i.test(type) || /\.(mp3|ogg|wav|m4a)$/i.test(name))
    return { mediaType: "audio", media: [] as string[] };
  if (name || Object.keys(info).length) return { mediaType: "file", media: [] };
  return { mediaType: "text", media: [] as string[] };
}

function postFromMessage(
  message: Record<string, unknown>,
  username: string,
  author: string,
): ChannelPost | null {
  const postId = String(message.message_id ?? "").trim();
  const text = clean(message.text ?? message.caption);
  const published = normalizeTime(message.time);
  if (!postId || !text || !published) return null;
  const { mediaType, media } = mediaInfo(message.file);
  return {
    postId,
    published,
    date: new Date(published).toISOString(),
    text,
    url: `${RUBIKA_BASE}/${encodeURIComponent(username)}/${encodeURIComponent(postId)}`,
    mediaType,
    media,
    links: linksOf(text),
    hashtags: hashtagsOf(text),
    views: null,
    author,
    edited: Boolean(message.is_edited),
  };
}

/** Read the optional Rubika credentials from the environment. */
export function rubikaConfig(): RubikaConfig {
  let auth = (process.env.RUBIKA_ACCOUNT_AUTH || "").trim();
  let privateKey = (process.env.RUBIKA_ACCOUNT_PRIVATE_KEY || "")
    .replace(/\\n/g, "\n")
    .trim();
  const session = (process.env.RUBIKA_ACCOUNT_SESSION || "").trim();
  if (session) {
    try {
      const parsed: unknown = JSON.parse(
        Buffer.from(session, "base64").toString("utf8"),
      );
      if (Array.isArray(parsed)) {
        auth = auth || String(parsed[1] ?? "");
        privateKey = privateKey || String(parsed[4] ?? "");
      } else {
        const object = asRecord(parsed);
        auth = auth || String(object.auth ?? object[1] ?? "");
        privateKey =
          privateKey || String(object.private_key ?? object.privateKey ?? "");
      }
    } catch {
      return { mode: "error", message: "نشست حساب روبیکا نامعتبر است." };
    }
  }
  const token = (process.env.RUBIKA_BOT_TOKEN || "").trim();
  if (auth || privateKey) {
    if (/^[a-z]{32}$/.test(auth) && privateKey)
      return { mode: "account", auth, privateKey };
    if (token) return { mode: "bot", token };
    return {
      mode: "error",
      message:
        "تنظیمات حساب روبیکا ناقص است؛ RUBIKA_ACCOUNT_AUTH و RUBIKA_ACCOUNT_PRIVATE_KEY لازم است.",
    };
  }
  if (token) return { mode: "bot", token };
  return { mode: "none" };
}

export function rubikaConfigured() {
  return rubikaConfig().mode !== "none";
}

// ------------------------------------------------------------------- Bot API
async function botCall<T>(
  token: string,
  method: string,
  input: Record<string, unknown>,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(
      `${BOT_BASE}/${encodeURIComponent(token)}/${method}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(input),
        signal: AbortSignal.timeout(API_TIMEOUT_MS),
      },
    );
  } catch {
    throw new MessengerError("اتصال به روبیکا برقرار نشد.");
  }
  if (response.status === 429)
    throw new MessengerError(
      "سرویس محدودیت نرخ اعلام کرد؛ بررسی بعدی به تعویق افتاد.",
    );
  if (!response.ok)
    throw new MessengerError(
      `دریافت از روبیکا ناموفق بود (HTTP ${response.status}).`,
    );
  let result: Record<string, unknown>;
  try {
    result = asRecord(await response.json());
  } catch {
    throw new MessengerError("پاسخ روبیکا نامعتبر بود.");
  }
  const status = String(result.status || "");
  if (status && status !== "OK") {
    if (/INVALID_ACCESS|INVALID_AUTH|INVALID_TOKEN|ACCESS_DENIED/i.test(status))
      throw new MessengerError("توکن بات روبیکا پذیرفته نشد.");
    throw new MessengerError(`دریافت از روبیکا ناموفق بود (${status}).`);
  }
  return result as T;
}

async function pollBot(token: string, force: boolean) {
  if (botPolling) return botPolling;
  if (!force && Date.now() - botPolledAt < POLL_TTL_MS) return;
  const run = (async () => {
    const payload: Record<string, unknown> = { limit: 100 };
    if (botOffset) payload.offset_id = botOffset;
    const result = await botCall<{
      updates?: unknown[];
      next_offset_id?: string;
    }>(token, "getUpdates", payload);
    const updates = Array.isArray(result.updates) ? result.updates : [];
    const freshChats = new Map<string, BotChat>();
    for (const raw of updates) {
      const update = asRecord(raw);
      const type = String(update.type || "");
      if (type && type !== "NewMessage" && type !== "UpdatedMessage") continue;
      const chatId = String(update.chat_id || "");
      const message = asRecord(update.new_message ?? update.updated_message);
      if (!chatId || !Object.keys(message).length) continue;
      let info = botChats.get(chatId) || freshChats.get(chatId);
      if (!info) {
        try {
          const chatResult = await botCall<{ chat?: unknown }>(
            token,
            "getChat",
            { chat_id: chatId },
          );
          const chat = asRecord(chatResult.chat);
          const username = String(chat.username || "")
            .replace(/^@/, "")
            .toLowerCase();
          if (username) {
            info = { username, title: clean(chat.title) };
            botChats.set(chatId, info);
            freshChats.set(chatId, info);
          }
        } catch {
          // A chat the bot cannot inspect is skipped; other chats still work.
        }
      }
      if (!info) continue;
      const post = postFromMessage(message, info.username, info.title);
      if (!post) continue;
      let bucket = botPosts.get(info.username);
      if (!bucket) {
        bucket = new Map();
        botPosts.set(info.username, bucket);
      }
      bucket.set(post.postId, post);
    }
    if (typeof result.next_offset_id === "string" && result.next_offset_id)
      botOffset = result.next_offset_id;
    botPolledAt = Date.now();
  })();
  botPolling = run;
  try {
    await run;
  } finally {
    botPolling = null;
  }
}

/** New channel posts received by the Rubika bot for one channel. */
export async function fetchRubikaBotPosts(
  username: string,
  options: { force?: boolean } = {},
): Promise<ChannelPost[]> {
  const config = rubikaConfig();
  if (config.mode !== "bot")
    throw new MessengerError("توکن بات روبیکا تنظیم نشده است.");
  await pollBot(config.token, Boolean(options.force));
  const posts = [...(botPosts.get(username.toLowerCase())?.values() ?? [])];
  posts.sort((first, second) => first.published - second.published);
  return posts;
}

// --------------------------------------------------------------- Account API
export function passphrase(auth: string): string {
  if (!/^[a-z]{32}$/.test(auth))
    throw new MessengerError("کلید نشست حساب روبیکا باید ۳۲ نویسه باشد.");
  const chunks = auth.match(/\S{8}/g) || [];
  const order = chunks[2] + chunks[0] + chunks[3] + chunks[1];
  let result = "";
  for (const character of order)
    result += String.fromCharCode(
      ((character.charCodeAt(0) - 97 + 9) % 26) + 97,
    );
  return result;
}

export function decodeAuth(auth: string): string {
  let result = "";
  for (const character of auth) {
    const code = character.charCodeAt(0);
    if (character >= "a" && character <= "z")
      result += String.fromCharCode(((32 - (code - 97)) % 26) + 97);
    else if (character >= "A" && character <= "Z")
      result += String.fromCharCode(((29 - (code - 65)) % 26) + 65);
    else if (character >= "0" && character <= "9")
      result += String.fromCharCode(((13 - (code - 48)) % 10) + 48);
    else result += character;
  }
  return result;
}

export function encryptData(text: string, key: string): string {
  const cipher = createCipheriv(
    "aes-256-cbc",
    Buffer.from(key, "utf8"),
    ZERO_IV,
  );
  return Buffer.concat([cipher.update(text, "utf8"), cipher.final()]).toString(
    "base64",
  );
}

export function decryptData(data: string, key: string): unknown {
  const normalized = data.replace(/-/g, "+").replace(/_/g, "/");
  const decipher = createDecipheriv(
    "aes-256-cbc",
    Buffer.from(key, "utf8"),
    ZERO_IV,
  );
  const decoded = Buffer.concat([
    decipher.update(Buffer.from(normalized, "base64")),
    decipher.final(),
  ]).toString("utf8");
  return JSON.parse(decoded);
}

function signData(privateKey: string, data: string) {
  try {
    return createSign("RSA-SHA256")
      .update(data, "utf8")
      .sign(privateKey, "base64");
  } catch {
    throw new MessengerError("کلید خصوصی حساب روبیکا نامعتبر است.");
  }
}

async function accountApiUrls(): Promise<string[]> {
  const override = (process.env.RUBIKA_ACCOUNT_API_URL || "").trim();
  if (override) return [override.endsWith("/") ? override : `${override}/`];
  if (!accountApis) {
    accountApis = (async () => {
      let response: Response;
      try {
        response = await fetch(DC_URL, {
          signal: AbortSignal.timeout(API_TIMEOUT_MS),
          headers: { "User-Agent": USER_AGENT },
        });
      } catch {
        throw new MessengerError("اتصال به روبیکا برقرار نشد.");
      }
      if (!response.ok)
        throw new MessengerError(
          `دریافت از روبیکا ناموفق بود (HTTP ${response.status}).`,
        );
      let json: Record<string, unknown>;
      try {
        json = asRecord(await response.json());
      } catch {
        throw new MessengerError("پاسخ روبیکا نامعتبر بود.");
      }
      const data = asRecord(json.data);
      const api = asRecord(data.API);
      const ordered: string[] = [];
      const add = (code: unknown) => {
        if (code == null) return;
        const url = api[String(code)];
        if (typeof url !== "string" || !url) return;
        const normalized = `${url.replace(/\/+$/, "")}/`;
        if (!ordered.includes(normalized)) ordered.push(normalized);
      };
      add(data.default_api);
      if (Array.isArray(data.default_apis)) data.default_apis.forEach(add);
      Object.keys(api).forEach(add);
      if (!ordered.length)
        throw new MessengerError("نشانی سرویس روبیکا پیدا نشد.");
      return ordered;
    })().catch((error) => {
      accountApis = null;
      throw error;
    });
  }
  return accountApis;
}

async function accountCall(
  config: Extract<RubikaConfig, { mode: "account" }>,
  method: string,
  input: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  const key = passphrase(config.auth);
  const dataEnc = encryptData(
    JSON.stringify({ client: ACCOUNT_CLIENT, method, input }),
    key,
  );
  const body = JSON.stringify({
    api_version: "6",
    auth: decodeAuth(config.auth),
    data_enc: dataEnc,
    sign: signData(config.privateKey, dataEnc),
  });
  const endpoints = await accountApiUrls();
  let lastError: MessengerError | null = null;
  for (const endpoint of endpoints) {
    let response: Response;
    try {
      response = await fetch(endpoint, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "User-Agent": USER_AGENT,
        },
        body,
        signal: AbortSignal.timeout(API_TIMEOUT_MS),
      });
    } catch {
      lastError = new MessengerError("اتصال به روبیکا برقرار نشد.");
      continue;
    }
    if (response.status === 429)
      throw new MessengerError(
        "سرویس محدودیت نرخ اعلام کرد؛ بررسی بعدی به تعویق افتاد.",
      );
    if (!response.ok) {
      lastError = new MessengerError(
        `دریافت از روبیکا ناموفق بود (HTTP ${response.status}).`,
      );
      continue;
    }
    let outer: Record<string, unknown>;
    try {
      outer = asRecord(await response.json());
    } catch {
      lastError = new MessengerError("پاسخ روبیکا نامعتبر بود.");
      continue;
    }
    let result: Record<string, unknown> = outer;
    if (typeof outer.data_enc === "string") {
      try {
        result = asRecord(decryptData(outer.data_enc, key));
      } catch {
        lastError = new MessengerError("رمزگشایی پاسخ روبیکا ناموفق بود.");
        continue;
      }
    }
    const status = String(result.status ?? outer.status ?? "");
    if (status && status !== "OK") {
      const detail = String(result.status_det ?? outer.status_det ?? "");
      if (
        /INVALID_ACCESS|INVALID_AUTH|ACCESS_DENIED|SESSION/i.test(
          `${status} ${detail}`,
        )
      )
        throw new MessengerError(
          "نشست حساب روبیکا پذیرفته نشد یا منقضی شده است.",
        );
      throw new MessengerError(
        `دریافت از روبیکا ناموفق بود (${detail || status}).`,
      );
    }
    return asRecord(result.data);
  }
  throw lastError ?? new MessengerError("ارتباط با روبیکا برقرار نشد.");
}

async function accountGuid(
  config: Extract<RubikaConfig, { mode: "account" }>,
  username: string,
): Promise<string> {
  const data = await accountCall(config, "getObjectByUsername", {
    username: username.replace(/^@/, ""),
  });
  const object = asRecord(
    data.channel ?? data.group ?? data.user ?? data.bot ?? data,
  );
  const guid = String(
    object.channel_guid ??
      object.object_guid ??
      object.group_guid ??
      data.channel_guid ??
      "",
  );
  if (!guid.startsWith("c0"))
    throw new MessengerError(
      "کانال روبیکا با این نشانی پیدا نشد یا صفحهٔ عمومی ندارد.",
    );
  return guid;
}

/** Latest posts of a public channel using a Rubika account session. */
export async function fetchRubikaAccountPosts(
  username: string,
): Promise<ChannelPost[]> {
  const config = rubikaConfig();
  if (config.mode !== "account")
    throw new MessengerError("حساب روبیکا تنظیم نشده است.");
  const guid = await accountGuid(config, username);
  const data = await accountCall(config, "getMessages", {
    object_guid: guid,
    sort: "FromMax",
    max_id: "",
    limit: 20,
  });
  const messages = Array.isArray(data.messages) ? data.messages : [];
  const posts: ChannelPost[] = [];
  for (const raw of messages) {
    const post = postFromMessage(asRecord(raw), username, username);
    if (post) posts.push(post);
  }
  posts.sort((first, second) => first.published - second.published);
  return posts;
}
