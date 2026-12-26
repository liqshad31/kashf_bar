import path from "node:path";
import { defineConfig, type Plugin } from "vite";
import { tanstackStart } from "@tanstack/react-start/plugin/vite";
import viteReact from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import netlify from "@netlify/vite-plugin-tanstack-start";
import { NetlifyDB } from "@netlify/database-dev";
import {
  persistLocalSnapshot,
  registerLocalExecutor,
  restoreLocalSnapshot,
  unregisterLocalExecutor,
} from "./db/snapshot.ts";

type LocalServer = {
  config: {
    root: string;
    logger: {
      info: (message: string) => void;
      warn: (message: string) => void;
      error: (message: string) => void;
    };
  };
  httpServer: {
    once: (event: string, listener: () => void) => void;
    address?: () => unknown;
    listening?: boolean;
  } | null;
};

// Start an in-process PostgreSQL (PGlite) for local development and preview.
// Data lives in committed JSON files under data/db and is loaded on startup,
// then saved after requests, so no external database or background process is
// needed. On Netlify, NETLIFY_DB_URL is provided by the platform and this
// plugin is not used.
function localDatabase() {
  async function start(server: LocalServer) {
    const logger = server.config.logger;
    const db = new NetlifyDB({ logger: () => {} });
    try {
      let url = await db.start();
      // The server may bind to ::1 while Node connects to localhost over IPv4.
      // Use the address the server actually bound.
      const bound = (
        db as unknown as {
          server?: { address?: () => unknown };
        }
      ).server?.address?.();
      if (bound && typeof bound === "object" && "address" in bound) {
        const host = String((bound as { address: unknown }).address);
        if (host !== "localhost")
          url = url.replace(
            "@localhost:",
            `@${host.includes(":") ? `[${host}]` : host}:`,
          );
      }
      await db.applyMigrations(
        path.join(server.config.root, "netlify", "database", "migrations"),
      );
      registerLocalExecutor(db);
      const restored = await restoreLocalSnapshot();
      process.env.NETLIFY_DB_URL = url;
      process.env.NETLIFY_DB_DRIVER = "server";
      process.env.KASHF_LOCAL_DB = "1";
      logger.info(
        restored.restored
          ? `Local database ready: restored ${restored.restored} rows from data/db.`
          : "Local database ready (data/db).",
      );
      const http = server.httpServer;
      const kickStartupSync = () => {
        const address = http?.address?.();
        const port =
          typeof address === "object" && address && "port" in address
            ? Number((address as { port: number }).port)
            : 3000;
        const timer = setTimeout(() => {
          // First GET initializes the monitor and starts the background startup sync.
          void fetch(`http://127.0.0.1:${port}/api/monitor`).catch(() => {});
        }, 500);
        timer.unref?.();
      };
      if (http?.listening) kickStartupSync();
      else http?.once("listening", kickStartupSync);
      const persistTimer = setInterval(() => {
        void persistLocalSnapshot().catch((error) =>
          logger.warn(`Saving local database failed: ${String(error)}`),
        );
      }, 30000);
      persistTimer.unref?.();
      server.httpServer?.once("close", () => {
        clearInterval(persistTimer);
        void (async () => {
          try {
            await persistLocalSnapshot();
          } catch (error) {
            logger.warn(`Saving local database failed: ${String(error)}`);
          }
          unregisterLocalExecutor();
          await db.stop().catch(() => {});
        })();
      });
    } catch (error) {
      unregisterLocalExecutor();
      await db.stop().catch(() => {});
      logger.error(`Local database failed to start: ${String(error)}`);
    }
  }
  const plugin: Plugin = {
    name: "kashf-local-database",
    configureServer(server) {
      return start(server as unknown as LocalServer);
    },
    configurePreviewServer(server) {
      return start(server as unknown as LocalServer);
    },
  };
  return plugin;
}

const config = defineConfig({
  resolve: { tsconfigPaths: true },
  plugins: [
    tailwindcss(),
    localDatabase(),
    netlify({ dev: { database: { enabled: false } } }),
    tanstackStart(),
    viteReact(),
  ],
});

export default config;
