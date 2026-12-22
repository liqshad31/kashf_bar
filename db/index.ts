import { drizzle } from "drizzle-orm/netlify-db";
import * as schema from "./schema.js";

type Database = ReturnType<typeof create>;

function create() {
  return drizzle({ schema });
}

let instance: Database | undefined;

function connect(): Database {
  if (!instance) instance = create();
  return instance;
}

// Resolve the connection only when a query runs, so the app can render its
// sample view and report 503 from the API when no database is configured.
export const db: Database = new Proxy({} as Database, {
  get(_target, property) {
    const real = connect() as unknown as Record<PropertyKey, unknown>;
    const value = real[property];
    return typeof value === "function" ? value.bind(real) : value;
  },
});
