import {
  pgTable,
  text,
  integer,
  bigint,
  boolean,
  jsonb,
  index,
  serial,
  real,
} from "drizzle-orm/pg-core";
import type { Analysis, Verdict } from "../src/lib/freight";
import type { ExtractedFields, TgClass } from "../src/server/classifier";

const millis = (name: string) => bigint(name, { mode: "number" });

export const sources = pgTable("sources", {
  id: text().primaryKey(),
  name: text().notNull(),
  enabled: boolean().notNull().default(false),
  checked: millis("checked"),
  due: millis("due").notNull().default(0),
  error: text().notNull().default(""),
  count: integer().notNull().default(0),
  // Channel catalogue metadata from kashfe_bar/data/channels.xlsx
  section: text().notNull().default(""),
  category: text().notNull().default(""),
  // User-assigned monitoring group, used for category filters and bulk actions
  groupName: text("group_name").notNull().default(""),
  language: text().notNull().default(""),
  declaredType: text("declared_type").notNull().default(""),
  note: text().notNull().default(""),
  // Telegram web collector state (resumable update/backfill cursors)
  subscribers: integer(),
  hiMark: millis("hi_mark"),
  loMark: millis("lo_mark"),
  backfillDone: boolean("backfill_done").notNull().default(false),
  posts: integer().notNull().default(0),
  demand: integer().notNull().default(0),
  lastPost: millis("last_post"),
  // Source monitoring additions
  reliability: real(),
  spamCount: integer("spam_count").notNull().default(0),
  discovered: boolean().notNull().default(false),
});

export const messages = pgTable(
  "messages",
  {
    id: text().primaryKey(),
    source: text().notNull(),
    text: text().notNull(),
    url: text().notNull(),
    published: millis("published").notNull(),
    analysis: jsonb().$type<Analysis>().notNull(),
    saved: boolean().notNull().default(false),
    verdict: text().$type<Verdict>(),
    reviewed: millis("reviewed"),
    note: text().notNull().default(""),
  },
  (table) => [index("publication_idx").on(table.published)],
);

export const telegramPosts = pgTable(
  "telegram_posts",
  {
    id: text().primaryKey(),
    source: text().notNull(),
    msgId: integer("msg_id").notNull(),
    published: millis("published").notNull(),
    date: text().notNull(),
    text: text().notNull(),
    mediaType: text("media_type").notNull().default("text"),
    media: jsonb().$type<string[]>().notNull(),
    links: jsonb().$type<string[]>().notNull(),
    hashtags: jsonb().$type<string[]>().notNull(),
    views: integer(),
    forwards: integer(),
    replies: integer(),
    author: text(),
    forwardedFrom: text("forwarded_from"),
    replyTo: integer("reply_to"),
    edited: boolean().notNull().default(false),
    url: text().notNull(),
    klass: text().$type<TgClass>(),
    confidence: real(),
    fields: jsonb().$type<ExtractedFields | null>(),
    ingested: boolean().notNull().default(false),
    fetched: millis("fetched").notNull(),
    // Source monitoring additions
    spam: boolean().notNull().default(false),
    translation: text(),
  },
  (table) => [
    index("telegram_posts_source_idx").on(table.source, table.published),
  ],
);

export const channelPosts = pgTable(
  "channel_posts",
  {
    id: text().primaryKey(),
    source: text().notNull(),
    platform: text().notNull(),
    postId: text("post_id").notNull(),
    published: millis("published").notNull(),
    date: text().notNull(),
    text: text().notNull(),
    url: text().notNull(),
    mediaType: text("media_type").notNull().default("text"),
    media: jsonb().$type<string[]>().notNull(),
    links: jsonb().$type<string[]>().notNull(),
    hashtags: jsonb().$type<string[]>().notNull(),
    views: integer(),
    author: text(),
    edited: boolean().notNull().default(false),
    klass: text().$type<TgClass>(),
    confidence: real(),
    ingested: boolean().notNull().default(false),
    fetched: millis("fetched").notNull(),
  },
  (table) => [
    index("channel_posts_source_idx").on(table.source, table.published),
  ],
);

export const events = pgTable(
  "freight_events",
  {
    id: serial().primaryKey(),
    message: text().notNull(),
    at: millis("at").notNull(),
    action: text().notNull(),
    detail: text().notNull(),
  },
  (table) => [index("history_idx").on(table.message)],
);
