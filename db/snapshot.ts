import { mkdir, readFile, rename, writeFile } from "node:fs/promises";
import path from "node:path";

export type LocalSqlExecutor = {
  query<T = Record<string, unknown>>(
    sql: string,
    params?: unknown[],
  ): Promise<{ rows: T[] }>;
};

export const LOCAL_TABLES = [
  "sources",
  "messages",
  "telegram_posts",
  "channel_posts",
  "freight_events",
] as const;
export type LocalTable = (typeof LOCAL_TABLES)[number];

const ORDER_BY: Record<LocalTable, string> = {
  sources: "id",
  messages: "published, id",
  telegram_posts: "published, id",
  channel_posts: "published, id",
  freight_events: "id",
};

const GLOBAL_KEY = "__kashfLocalDbExecutor";
type GlobalWithLocalDb = typeof globalThis & {
  [GLOBAL_KEY]?: LocalSqlExecutor;
};

export function registerLocalExecutor(executor: LocalSqlExecutor) {
  (globalThis as GlobalWithLocalDb)[GLOBAL_KEY] = executor;
}

export function unregisterLocalExecutor() {
  delete (globalThis as GlobalWithLocalDb)[GLOBAL_KEY];
}

export function hasLocalExecutor() {
  return Boolean((globalThis as GlobalWithLocalDb)[GLOBAL_KEY]);
}

function localExecutor() {
  return (globalThis as GlobalWithLocalDb)[GLOBAL_KEY];
}

/** Directory with the committed JSON data files (one file per table). */
export function snapshotDirectory() {
  return process.env.LOCAL_DB_DIR || path.join(process.cwd(), "data", "db");
}

function plain(value: unknown): unknown {
  if (typeof value === "bigint") return Number(value);
  if (value instanceof Date) return value.getTime();
  if (Array.isArray(value)) return value.map(plain);
  if (value && typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [key, item] of Object.entries(value as Record<string, unknown>))
      out[key] = plain(item);
    return out;
  }
  return value;
}

function importValue(value: unknown, dataType: string) {
  if (value === undefined || value === null) return null;
  if (dataType === "jsonb" || dataType === "json")
    return typeof value === "string" ? value : JSON.stringify(value);
  return value;
}

export type SnapshotTables = Partial<
  Record<LocalTable, Record<string, unknown>[]>
>;

let queue: Promise<unknown> = Promise.resolve();
let tempCounter = 0;

function enqueue<T>(task: () => Promise<T>): Promise<T> {
  const run = queue.then(task, task);
  queue = run.catch(() => undefined);
  return run;
}

/**
 * Save all tables to data/db/*.json using a SQL executor. Used at startup and
 * shutdown by the local database plugin.
 */
export function persistLocalSnapshot(
  executor?: LocalSqlExecutor,
): Promise<boolean> {
  return enqueue(async () => {
    const db = executor ?? localExecutor();
    if (!db) return false;
    const tables: SnapshotTables = {};
    for (const table of LOCAL_TABLES) {
      const { rows } = await db.query<Record<string, unknown>>(
        `select * from "${table}" order by ${ORDER_BY[table]}`,
      );
      tables[table] = rows;
    }
    return writeFiles(tables);
  });
}

/**
 * Save rows that were read through the app database connection. Files are only
 * rewritten when their content changes, so repeated reads do not touch disk.
 */
export function persistLocalRows(tables: SnapshotTables): Promise<boolean> {
  return enqueue(() => writeFiles(tables));
}

async function writeFiles(tables: SnapshotTables) {
  const directory = snapshotDirectory();
  await mkdir(directory, { recursive: true });
  const files: Record<string, string> = {};
  const counts: Record<string, number> = {};
  for (const table of LOCAL_TABLES) {
    const cleaned = (tables[table] ?? []).map((row) => plain(row));
    files[table] = JSON.stringify(cleaned, null, 2) + "\n";
    counts[table] = cleaned.length;
  }
  let changed = false;
  for (const table of LOCAL_TABLES) {
    const file = path.join(directory, `${table}.json`);
    let previous: string | null = null;
    try {
      previous = await readFile(file, "utf8");
    } catch {
      previous = null;
    }
    if (previous === files[table]) continue;
    changed = true;
    // A unique temp name keeps parallel writers from mixing their content.
    const temp = `${file}.${process.pid}.${++tempCounter}.tmp`;
    await writeFile(temp, files[table], "utf8");
    await rename(temp, file);
  }
  if (changed) {
    const meta = { version: 1, savedAt: new Date().toISOString(), counts };
    const metaFile = path.join(directory, "meta.json");
    const tempMeta = `${metaFile}.${process.pid}.${++tempCounter}.tmp`;
    await writeFile(
      tempMeta,
      JSON.stringify(meta, null, 2) + "\n",
      "utf8",
    );
    await rename(tempMeta, metaFile);
  }
  return changed;
}

/**
 * Load data/db/*.json into an empty local database after migrations run.
 * Existing rows are kept; import is skipped when the database already has data.
 */
export async function restoreLocalSnapshot(): Promise<{
  restored: number;
  tables: Record<string, number>;
}> {
  const db = localExecutor();
  if (!db) return { restored: 0, tables: {} };
  const existing = await db.query<{ count: number | string | bigint }>(
    `select count(*)::int as count from "sources"`,
  );
  if (Number(existing.rows[0]?.count ?? 0) > 0)
    return { restored: 0, tables: {} };
  const directory = snapshotDirectory();
  const tables: Record<string, number> = {};
  let restored = 0;
  for (const table of LOCAL_TABLES) {
    let raw: string;
    try {
      raw = await readFile(path.join(directory, `${table}.json`), "utf8");
    } catch {
      continue;
    }
    let rows: unknown;
    try {
      rows = JSON.parse(raw);
    } catch {
      throw new Error(`Data file ${table}.json is not valid JSON.`);
    }
    if (!Array.isArray(rows) || !rows.length) continue;
    const columnsResult = await db.query<{
      column_name: string;
      data_type: string;
    }>(
      `select column_name, data_type from information_schema.columns
       where table_schema = 'public' and table_name = $1
       order by ordinal_position`,
      [table],
    );
    const columns = columnsResult.rows;
    if (!columns.length)
      throw new Error(`Table ${table} was not created by migrations.`);
    const names = columns.map((column) => `"${column.column_name}"`).join(", ");
    const placeholders = columns.map((_, index) => `$${index + 1}`).join(", ");
    const statement = `insert into "${table}" (${names}) values (${placeholders}) on conflict do nothing`;
    for (const row of rows) {
      if (!row || typeof row !== "object" || Array.isArray(row)) continue;
      const record = row as Record<string, unknown>;
      const values = columns.map((column) =>
        importValue(record[column.column_name], column.data_type),
      );
      await db.query(statement, values);
      restored++;
    }
    tables[table] = rows.length;
  }
  if (restored > 0) {
    await db
      .query(
        `select setval(
           pg_get_serial_sequence('freight_events', 'id'),
           coalesce((select max(id) from "freight_events"), 1),
           exists(select 1 from "freight_events")
         )`,
      )
      .catch(() => {});
  }
  return { restored, tables };
}
