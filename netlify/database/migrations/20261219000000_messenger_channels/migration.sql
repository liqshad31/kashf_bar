CREATE TABLE IF NOT EXISTS "channel_posts" (
	"id" text PRIMARY KEY NOT NULL,
	"source" text NOT NULL,
	"platform" text NOT NULL,
	"post_id" text NOT NULL,
	"published" bigint NOT NULL,
	"date" text NOT NULL,
	"text" text NOT NULL,
	"url" text NOT NULL,
	"media_type" text DEFAULT 'text' NOT NULL,
	"media" jsonb NOT NULL,
	"links" jsonb NOT NULL,
	"hashtags" jsonb NOT NULL,
	"views" integer,
	"author" text,
	"edited" boolean DEFAULT false NOT NULL,
	"klass" text,
	"confidence" real,
	"ingested" boolean DEFAULT false NOT NULL,
	"fetched" bigint NOT NULL
);
--> statement-breakpoint
CREATE INDEX IF NOT EXISTS "channel_posts_source_idx" ON "channel_posts" ("source","published");
