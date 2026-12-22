import { load } from "cheerio";

// Public web readers for Bale, Eitaa and Rubika. They use only the public
// channel pages that any browser can open, with no API, token or login.
export type MessengerPlatform = "bale" | "eitaa" | "rubika";
export type ChannelProfile = {
  title: string;
  subscribers: number | null;
  description: string;
  avatar: string;
};
export type ChannelPost = {
  postId: string;
  published: number;
  date: string;
  text: string;
  url: string;
  mediaType: string;
  media: string[];
  links: string[];
  hashtags: string[];
  views: number | null;
  author: string;
  edited: boolean;
};
export type ParsedPage = {
  title: string;
  subscribers: number | null;
  description: string;
  posts: ChannelPost[];
};
export type MessengerFetch = {
  profile: ChannelProfile | null;
  page: ParsedPage;
  posts: ChannelPost[];
  backfillDone: boolean;
};

export class MessengerError extends Error {}

const USER_AGENT =
  "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36 KashfBar/1.0";
const PAGE_TIMEOUT_MS = 15000;

const BASE: Record<MessengerPlatform, string> = {
  bale: "https://ble.ir",
  eitaa: "https://eitaa.com",
  rubika: "https://rubika.ir",
};

export function parseCount(raw: string): number | null {
  const text = raw
    .replace(/[۰-۹]/g, (digit) => String(digit.charCodeAt(0) - 1776))
    .replace(/[٠-٩]/g, (digit) => String(digit.charCodeAt(0) - 1632))
    .replace(/٬/g, ",")
    .replace(/\s+/g, " ")
    .trim();
  const match = text.match(/([\d][\d.,]*)\s*(هزار|میلیون|K|M)?/i);
  if (!match) return null;
  const value = Number(match[1].replace(/,/g, ""));
  if (!Number.isFinite(value)) return null;
  const unit = (match[2] || "").toLowerCase();
  const factor =
    unit === "هزار" || unit === "k"
      ? 1000
      : unit === "میلیون" || unit === "m"
        ? 1000000
        : 1;
  return Math.round(value * factor);
}

function clean(value: string) {
  return value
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

async function fetchHtml(url: string): Promise<string> {
  let response: Response;
  try {
    response = await fetch(url, {
      redirect: "follow",
      signal: AbortSignal.timeout(PAGE_TIMEOUT_MS),
      headers: {
        "User-Agent": USER_AGENT,
        Accept: "text/html,application/xhtml+xml",
        "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.6",
      },
    });
  } catch {
    throw new MessengerError("دریافت صفحه ناموفق بود. اتصال شبکه را بررسی کنید.");
  }
  if (response.status === 429) {
    const retry = response.headers.get("retry-after");
    throw new MessengerError(
      `سرویس محدودیت نرخ اعلام کرد${retry ? ` (${retry} ثانیه)` : ""}؛ بررسی بعدی به تعویق افتاد.`,
    );
  }
  if (response.status === 404)
    throw new MessengerError("صفحهٔ کانال پیدا نشد (HTTP 404).");
  if (!response.ok)
    throw new MessengerError(`دریافت ناموفق (HTTP ${response.status}).`);
  const body = await response.text();
  if (body.length > 2_500_000)
    throw new MessengerError("اندازهٔ پاسخ بیش از حد مجاز است.");
  return body;
}

function visibleText(html: string, selector: string) {
  const $ = load(html);
  const node = $(selector);
  return clean(node.text());
}

// ------------------------------------------------------------------ Bale
export function parseBaleProfile(html: string): ChannelProfile | null {
  const $ = load(html);
  const title = clean($("title").text()).replace(/^بله\s*\|\s*کانال\s*/, "");
  if (!title || title === "بله") return null;
  const body = clean(
    $("body").clone().find("script,style").remove().end().text(),
  );
  const member = body.match(
    /([\d۰-۹٠-٩][\d۰-۹٠-٩.,٬]*\s*(?:هزار|میلیون|K|M)?)\s*عضو/,
  );
  const description = clean($('meta[name="description"]').attr("content") || "");
  const avatar =
    $("img")
      .map((_, node) => $(node).attr("src") || "")
      .get()
      .find((src) => /picture|avatar|profile|cdn|iranlms/i.test(src)) || "";
  return {
    title,
    subscribers: member ? parseCount(member[1]) : null,
    description,
    avatar,
  };
}

export function parseBalePreview(html: string, username: string): ParsedPage {
  const $ = load(html);
  const title = clean($("title").text()).replace(/^بله\s*\|\s*کانال\s*/, "");
  const posts: ChannelPost[] = [];
  $("[data-sid]").each((_, node) => {
    const block = $(node);
    const sid = block.attr("data-sid") || "";
    const match = sid.match(/^(.+)-(\d{13})$/);
    if (!match) return;
    const postId = match[1];
    const published = Number(match[2]);
    const pieces = block
      .find('[class*="Text_text"]')
      .map((__, piece) => clean($(piece).text()))
      .get()
      .filter(Boolean);
    const text = clean(unique(pieces).join("\n"));
    if (!text) return;
    const media = unique(
      block
        .find("img, video")
        .map((__, media_) => {
          const element = $(media_);
          return (
            element.attr("src") ||
            element.attr("poster") ||
            element.find("source").attr("src") ||
            ""
          );
        })
        .get()
        .filter((src) => src.startsWith("http")),
    );
    const links = unique(
      block
        .find("a[href]")
        .map((__, anchor) => $(anchor).attr("href") || "")
        .get()
        .filter((href) => /^https?:\/\//.test(href)),
    );
    posts.push({
      postId,
      published,
      date: new Date(published).toISOString(),
      text,
      url: `${BASE.bale}/${username}/${encodeURIComponent(postId)}/${match[2]}`,
      mediaType: media.length ? "photo" : "text",
      media,
      links,
      hashtags: hashtagsOf(text),
      views: null,
      author: title,
      edited: false,
    });
  });
  posts.sort((first, second) => first.published - second.published);
  return { title, subscribers: null, description: "", posts };
}

export async function fetchBale(username: string): Promise<MessengerFetch> {
  const [profileHtml, previewHtml] = await Promise.all([
    fetchHtml(`${BASE.bale}/${encodeURIComponent(username)}`),
    fetchHtml(`${BASE.bale}/s/${encodeURIComponent(username)}`),
  ]);
  const profile = parseBaleProfile(profileHtml);
  const page = parseBalePreview(previewHtml, username);
  if (!profile && !page.title)
    throw new MessengerError("کانال بله با این نشانی پیدا نشد.");
  if (page.title) page.title = page.title;
  if (profile && !page.title) page.title = profile.title;
  return {
    profile,
    page,
    posts: page.posts,
    // The public preview shows only the latest messages and has no older-page cursor.
    backfillDone: true,
  };
}

// ----------------------------------------------------------------- Eitaa
export function parseEitaaPage(html: string, username: string): ParsedPage {
  const $ = load(html);
  const rawTitle =
    clean($(".etme_channel_info_header_title").first().text()) ||
    clean($("title").text()).replace(/^ایتا\s*-\s*/, "");
  const subscribersNode = $(".etme_channel_info_counter").filter((_, node) =>
    /دنبال.?کننده/.test($(node).text()),
  );
  const subscribers = subscribersNode.length
    ? parseCount(subscribersNode.first().text())
    : null;
  const description = clean(
    $(".etme_page_description").first().text() || "",
  ).slice(0, 500);
  const posts: ChannelPost[] = [];
  $(".js-widget_message_wrap").each((_, node) => {
    const block = $(node);
    const holder = block.find(".js-widget_message").first();
    const dataPost = holder.attr("data-post") || "";
    const postId = dataPost.includes("/")
      ? dataPost.slice(dataPost.lastIndexOf("/") + 1)
      : dataPost;
    if (!postId) return;
    const time = block.find("time[datetime], .time[datetime]").first();
    const published = Date.parse(time.attr("datetime") || "");
    if (!Number.isFinite(published)) return;
    const textNode = block.find(".js-message_text").first().clone();
    textNode.find("br").replaceWith("\n");
    const text = clean(textNode.text());
    if (!text) return;
    const media = unique(
      block
        .find(
          ".etme_widget_message_photo_wrap, .js-message_photo, a[style*='background-image']",
        )
        .map((__, photo) => {
          const element = $(photo);
          const style = element.attr("style") || "";
          const fromStyle = style.match(/background-image:\s*url\(['"]?([^'")]+)/i);
          return element.attr("href")?.startsWith("http")
            ? element.attr("href")!
            : fromStyle?.[1] || "";
        })
        .get()
        .filter((src) => src.startsWith("http")),
    );
    const video = block.find("video, .etme_widget_message_video_wrap").length > 0;
    const links = unique(
      textNode
        .find("a[href]")
        .map((__, anchor) => $(anchor).attr("href") || "")
        .get()
        .filter((href) => /^https?:\/\//.test(href)),
    );
    const viewsText = block.find(".etme_widget_message_views").first().text();
    posts.push({
      postId,
      published,
      date: new Date(published).toISOString(),
      text,
      url: `${BASE.eitaa}/s/${username}/${postId}`,
      mediaType: video ? "video" : media.length ? "photo" : "text",
      media,
      links,
      hashtags: hashtagsOf(text),
      views: parseCount(viewsText),
      author: clean(block.find(".etme_widget_message_author").first().text()) || rawTitle,
      edited: false,
    });
  });
  posts.sort((first, second) => first.published - second.published);
  return { title: rawTitle, subscribers, description, posts };
}

export async function fetchEitaaPage(
  username: string,
  before?: number | null,
): Promise<ParsedPage & { hi: number | null; lo: number | null; before: number | null }> {
  const url =
    `${BASE.eitaa}/${encodeURIComponent(username)}` +
    (before ? `?before=${before}` : "");
  const page = parseEitaaPage(await fetchHtml(url), username);
  const ids = page.posts
    .map((post) => Number(post.postId))
    .filter((id) => Number.isFinite(id));
  return {
    ...page,
    hi: ids.length ? Math.max(...ids) : null,
    lo: ids.length ? Math.min(...ids) : null,
    before: ids.length ? Math.min(...ids) : null,
  };
}

// ---------------------------------------------------------------- Rubika
export function parseRubikaProfile(html: string): ChannelProfile | null {
  const $ = load(html);
  const title = clean($(".user-title").first().text()) || visibleText(html, ".l-title");
  if (!title) return null;
  const subscribers = parseCount($(".user-last-message").first().text());
  const description = clean($(".l-desc").first().text()).slice(0, 500);
  const avatar =
    $("img.dialog-avatar")
      .map((_, node) => $(node).attr("src") || "")
      .get()
      .find((src) => src.startsWith("http")) || "";
  return { title, subscribers, description, avatar };
}

export async function fetchRubika(username: string): Promise<MessengerFetch> {
  const html = await fetchHtml(`${BASE.rubika}/${encodeURIComponent(username)}`);
  const profile = parseRubikaProfile(html);
  if (!profile)
    throw new MessengerError(
      "کانال روبیکا با این نشانی پیدا نشد یا صفحهٔ عمومی ندارد.",
    );
  return {
    profile,
    page: {
      title: profile.title,
      subscribers: profile.subscribers,
      description: profile.description,
      posts: [],
    },
    posts: [],
    backfillDone: true,
  };
}
