import { useEffect, useState } from "react";
import { Sparkles, RefreshCw, Globe, Search } from "lucide-react";
import { fa } from "../lib/freight";
import { request } from "./Dialogs";

type Digest = { summary: string; highlights: string[] };
type Trend = { route: string; direction: string; note: string };
type Price = { route: string; price: string; currency: string; unit: string };
type PriceResult = { rates: Price[]; summary: string };
type Exec = { summary: string; keyPoints: string[] };
type Query = { answer: string; relevantIds: string[] };
type Dedup = {
  groups: { representative: number; members: number[] }[];
  ids: string[];
};
type WebProviderChoice = "tavily" | "firecrawl" | "both";
type WebInfo = {
  tavily: { configured: boolean; baseUrl: string };
  firecrawl: { configured: boolean; baseUrl: string };
  queries: string[];
};
type WebResult = {
  title: string;
  url: string;
  snippet: string;
  provider: "tavily" | "firecrawl";
  published?: number | null;
};
type WebCheck = {
  ok: boolean;
  results: {
    provider: "tavily" | "firecrawl";
    ok: boolean;
    message: string;
    latencyMs: number;
  }[];
};
type WebSearchResponse = {
  query: string;
  found: number;
  ingested: number;
  skipped: number;
  errors: string[];
  results: WebResult[];
};
type WebScanResponse = {
  found: number;
  ingested: number;
  skipped: number;
  errors: string[];
  results: WebResult[];
  queries: { query: string; found: number; errors: string[] }[];
};
type WebFetchResponse = {
  url: string;
  provider: "tavily" | "firecrawl";
  title: string;
  chars: number;
  preview: string;
  found: number;
  ingested: number;
  skipped: number;
  errors: string[];
  results: WebResult[];
};
type WebCrawlResponse = {
  id: string;
  status: string;
  total: number;
  completed: number;
  pages: number;
  ingested: number;
  skipped: number;
  pending: boolean;
  results: WebResult[];
};
const providerLabel = (value: string) =>
  value === "tavily"
    ? "جستجوی وب ۱"
    : value === "firecrawl"
      ? "جستجوی وب ۲"
      : "هر دو";

function WebResults({ results }: { results: WebResult[] }) {
  if (!results.length) return null;
  return (
    <ul>
      {results.map((item) => (
        <li key={item.provider + item.url}>
          <a href={item.url} target="_blank" rel="noreferrer">
            {item.title || item.url}
          </a>{" "}
          <small>({providerLabel(item.provider)})</small>
          {item.snippet && <p>{item.snippet}</p>}
        </li>
      ))}
    </ul>
  );
}

export function Insights() {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [digest, setDigest] = useState<Digest | null>(null);
  const [trends, setTrends] = useState<Trend[]>([]);
  const [prices, setPrices] = useState<PriceResult | null>(null);
  const [exec, setExec] = useState<Exec | null>(null);
  const [query, setQuery] = useState("");
  const [queryResult, setQueryResult] = useState<Query | null>(null);
  const [dedup, setDedup] = useState<Dedup | null>(null);
  const [enriched, setEnriched] = useState<number | null>(null);
  const [jarvis, setJarvis] = useState<{
    configured: boolean;
  } | null>(null);
  const [check, setCheck] = useState<{
    ok: boolean;
    message: string;
    latencyMs: number;
  } | null>(null);
  const [webInfo, setWebInfo] = useState<WebInfo | null>(null);
  const [webCheck, setWebCheck] = useState<WebCheck | null>(null);
  const [webQuery, setWebQuery] = useState("");
  const [webProvider, setWebProvider] = useState<WebProviderChoice>("both");
  const [webSearch, setWebSearch] = useState<WebSearchResponse | null>(null);
  const [webScan, setWebScan] = useState<WebScanResponse | null>(null);
  const [sweepProgress, setSweepProgress] = useState("");
  const [webUrl, setWebUrl] = useState("");
  const [webFetchProvider, setWebFetchProvider] =
    useState<WebProviderChoice>("firecrawl");
  const [webFetch, setWebFetch] = useState<WebFetchResponse | null>(null);
  const [crawlLimit, setCrawlLimit] = useState(10);
  const [webCrawl, setWebCrawl] = useState<WebCrawlResponse | null>(null);

  useEffect(() => {
    request<{ configured: boolean }>({
      action: "jarvis-info",
    })
      .then(setJarvis)
      .catch(() => {});
    request<WebInfo>({ action: "webintel-info" })
      .then(setWebInfo)
      .catch(() => {});
  }, []);

  async function run(key: string, task: () => Promise<void>) {
    setBusy(key);
    setError("");
    try {
      await task();
    } catch (e) {
      setError(e instanceof Error ? e.message : "خطا");
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="stack">
      <h2>بینش هوش مصنوعی</h2>
      <p className="notice">
        همهٔ تحلیل‌ها با موتور هوش مصنوعی روی نسخهٔ پالایش‌شدهٔ پیام‌ها انجام
        می‌شود.
      </p>
      {error && (
        <p className="warning" role="alert">
          {error}
        </p>
      )}

      <section className="stack">
        <div className="toolbar">
          <h3>اتصال موتور هوش مصنوعی</h3>
          <button
            className="outline"
            disabled={busy !== ""}
            onClick={() =>
              run("check", async () => {
                setCheck(
                  await request<{
                    ok: boolean;
                    message: string;
                    latencyMs: number;
                  }>({ action: "jarvis-check" }),
                );
              })
            }
          >
            <Sparkles /> {busy === "check" ? "در حال تست…" : "تست اتصال"}
          </button>
        </div>
        {jarvis && (
          <p className="notice">
            {jarvis.configured
              ? "سرویس هوش مصنوعی فعال است."
              : "سرویس هوش مصنوعی در تنظیمات پروژه ثبت نشده است."}
          </p>
        )}
        {check && (
          <p className={check.ok ? "notice" : "warning"} role="status">
            {check.ok
              ? `اتصال برقرار شد — ${check.message} (${fa(Math.round(check.latencyMs / 1000))} ثانیه)`
              : `اتصال برقرار نشد — ${check.message}`}
          </p>
        )}
      </section>

      <section className="stack">
        <div className="toolbar">
          <h3>
            <Globe /> جستجو و کاوش وب
          </h3>
          <button
            className="outline"
            disabled={busy !== ""}
            onClick={() =>
              run("webcheck", async () => {
                setWebCheck(
                  await request<WebCheck>({ action: "webintel-check" }),
                );
              })
            }
          >
            <Sparkles /> {busy === "webcheck" ? "در حال تست…" : "تست اتصال"}
          </button>
        </div>
        {webInfo && (
          <p className="notice">
            {providerLabel("tavily")}:{" "}
            {webInfo.tavily.configured
              ? "کلید ثبت شده است."
              : "کلید ثبت نشده است."}{" "}
            — {providerLabel("firecrawl")}:{" "}
            {webInfo.firecrawl.configured
              ? "کلید ثبت شده است."
              : "کلید ثبت نشده است."}
          </p>
        )}
        {webCheck && (
          <div role="status">
            {webCheck.results.map((row) => (
              <p key={row.provider} className={row.ok ? "notice" : "warning"}>
                {providerLabel(row.provider)}:{" "}
                {row.ok
                  ? `اتصال برقرار شد — ${row.message} (${fa(Math.round(row.latencyMs / 1000))} ثانیه)`
                  : `اتصال برقرار نشد — ${row.message}`}
              </p>
            ))}
          </div>
        )}
        <p className="notice">
          نتیجه‌های مرتبط با حمل بار از وب و کانال‌های عمومی پیدا و با موتور
          تحلیل بررسی می‌شوند. فقط دادهٔ ۳۱ روز اخیر و مرتبط با حمل بار افزوده
          می‌شود.
        </p>
        <div className="toolbar">
          <input
            value={webQuery}
            onChange={(event) => setWebQuery(event.target.value)}
            placeholder="مثال: بارگیری تهران به بغداد"
            style={{ flex: 1 }}
            aria-label="عبارت جستجوی وب"
          />
          <select
            aria-label="ابزار جستجوی وب"
            value={webProvider}
            onChange={(event) =>
              setWebProvider(event.target.value as WebProviderChoice)
            }
          >
            <option value="both">هر دو</option>
            <option value="tavily">جستجوی وب ۱</option>
            <option value="firecrawl">جستجوی وب ۲</option>
          </select>
          <button
            className="outline"
            disabled={busy !== "" || !webQuery.trim()}
            onClick={() =>
              run("websearch", async () => {
                setWebSearch(
                  await request<WebSearchResponse>({
                    action: "web-search",
                    query: webQuery.trim(),
                    provider: webProvider,
                    limit: 8,
                  }),
                );
              })
            }
          >
            <Search /> {busy === "websearch" ? "…" : "جستجو"}
          </button>
          <button
            className="primary"
            disabled={busy !== "" || !webQuery.trim()}
            onClick={() =>
              run("websearch", async () => {
                setWebSearch(
                  await request<WebSearchResponse>({
                    action: "web-search",
                    query: webQuery.trim(),
                    provider: webProvider,
                    limit: 8,
                    ingest: true,
                    permission: true,
                  }),
                );
              })
            }
          >
            جستجو و افزودن به داشبورد
          </button>
        </div>
        {webSearch && (
          <>
            <p className="notice" role="status">
              {fa(webSearch.found)} نتیجه پیدا شد؛ {fa(webSearch.ingested)} مورد
              افزوده شد و {fa(webSearch.skipped)} مورد رد شد.
              {webSearch.errors.length
                ? ` خطا: ${webSearch.errors.join(" | ")}`
                : ""}
            </p>
            <WebResults results={webSearch.results} />
          </>
        )}
        <div className="toolbar">
          <button
            className="outline"
            disabled={busy !== "" || !(webInfo?.queries.length ?? 0)}
            onClick={() => {
              const queries = webInfo?.queries ?? [];
              if (!queries.length) return;
              run("websweep", async () => {
                setWebScan(null);
                const total: WebScanResponse = {
                  found: 0,
                  ingested: 0,
                  skipped: 0,
                  errors: [],
                  results: [],
                  queries: [],
                };
                try {
                  for (let index = 0; index < queries.length; index += 2) {
                    setSweepProgress(
                      `در حال جستجوی ${fa(Math.min(index + 2, queries.length))} از ${fa(queries.length)}…`,
                    );
                    const result = await request<WebScanResponse>({
                      action: "web-scan",
                      queries: queries.slice(index, index + 2),
                      provider: webProvider,
                      limit: 6,
                      permission: true,
                    });
                    total.found += result.found;
                    total.ingested += result.ingested;
                    total.skipped += result.skipped;
                    total.errors = [
                      ...new Set([...total.errors, ...result.errors]),
                    ].slice(0, 6);
                    total.results = [...total.results, ...result.results].slice(
                      0,
                      40,
                    );
                    total.queries = [...total.queries, ...result.queries];
                    setWebScan({ ...total });
                  }
                } finally {
                  setSweepProgress("");
                }
              });
            }}
          >
            <Globe />{" "}
            {busy === "websweep"
              ? sweepProgress || "در حال جستجو…"
              : `جمع‌آوری خودکار (${fa(webInfo?.queries.length ?? 0)} جستجوی آماده)`}
          </button>
          {webScan && (
            <span role="status">
              {fa(webScan.found)} نتیجه، {fa(webScan.ingested)} مورد افزوده،{" "}
              {fa(webScan.skipped)} مورد رد شد.
            </span>
          )}
        </div>
        {webScan && webScan.errors.length > 0 && (
          <p className="warning">خطاهای بخشی: {webScan.errors.join(" | ")}</p>
        )}
        {webScan && <WebResults results={webScan.results} />}
        <div className="toolbar">
          <input
            dir="ltr"
            value={webUrl}
            onChange={(event) => setWebUrl(event.target.value)}
            placeholder="https://example.com/page"
            style={{ flex: 1 }}
            aria-label="نشانی صفحهٔ وب"
          />
          <select
            aria-label="ابزار دریافت صفحه"
            value={webFetchProvider}
            onChange={(event) =>
              setWebFetchProvider(event.target.value as WebProviderChoice)
            }
          >
            <option value="firecrawl">جستجوی وب ۲</option>
            <option value="tavily">جستجوی وب ۱</option>
            <option value="both">هر دو</option>
          </select>
          <button
            className="outline"
            disabled={busy !== "" || !/^https?:\/\//i.test(webUrl.trim())}
            onClick={() =>
              run("webfetch", async () => {
                setWebFetch(
                  await request<WebFetchResponse>({
                    action: "web-fetch",
                    url: webUrl.trim(),
                    provider: webFetchProvider,
                    ingest: true,
                    permission: true,
                  }),
                );
              })
            }
          >
            <Globe /> {busy === "webfetch" ? "…" : "دریافت صفحه و افزودن"}
          </button>
        </div>
        {webFetch && (
          <p className="notice" role="status">
            {webFetch.title || webFetch.url} ({providerLabel(webFetch.provider)}
            ) — {fa(webFetch.chars)} نویسه؛ {fa(webFetch.ingested)} مورد افزوده
            و {fa(webFetch.skipped)} مورد رد شد.
            {webFetch.errors.length
              ? ` خطا: ${webFetch.errors.join(" | ")}`
              : ""}
          </p>
        )}
        <div className="toolbar">
          <label>
            تعداد صفحهٔ خزش:{" "}
            <input
              type="number"
              min={1}
              max={30}
              value={crawlLimit}
              onChange={(event) =>
                setCrawlLimit(
                  Math.min(30, Math.max(1, Number(event.target.value) || 1)),
                )
              }
              style={{ width: 72 }}
            />
          </label>
          <button
            className="outline"
            disabled={busy !== "" || !/^https?:\/\//i.test(webUrl.trim())}
            onClick={() =>
              run("webcrawl", async () => {
                setWebCrawl(
                  await request<WebCrawlResponse>({
                    action: "web-crawl",
                    url: webUrl.trim(),
                    limit: crawlLimit,
                    ingest: true,
                    permission: true,
                  }),
                );
              })
            }
          >
            <Globe /> {busy === "webcrawl" ? "…" : "خزش سایت"}
          </button>
          {webCrawl?.pending && (
            <button
              className="outline"
              disabled={busy !== ""}
              onClick={() =>
                run("webcrawl", async () => {
                  setWebCrawl(
                    await request<WebCrawlResponse>({
                      action: "web-crawl-status",
                      id: webCrawl.id,
                      ingest: true,
                      permission: true,
                    }),
                  );
                })
              }
            >
              بررسی نتیجهٔ خزش
            </button>
          )}
        </div>
        {webCrawl && (
          <p className="notice" role="status">
            خزش {webCrawl.status} — {fa(webCrawl.completed)} از{" "}
            {fa(webCrawl.total)} صفحه؛ {fa(webCrawl.ingested)} مورد افزوده و{" "}
            {fa(webCrawl.skipped)} مورد رد شد.
          </p>
        )}
        {webCrawl && <WebResults results={webCrawl.results} />}
      </section>

      <div className="toolbar">
        <button
          className="outline"
          disabled={busy !== ""}
          onClick={() =>
            run("enrich", async () => {
              const r = await request<{ enriched: number }>({
                action: "ai-enrich-all",
                limit: 20,
              });
              setEnriched(r.enriched);
            })
          }
        >
          <RefreshCw className={busy === "enrich" ? "spin" : ""} />
          {busy === "enrich" ? "در حال غنی‌سازی…" : "غنی‌سازی ۲۰ پیام اخیر"}
        </button>
        {enriched !== null && <span>{fa(enriched)} پیام غنی شد.</span>}
      </div>

      <section className="stack">
        <div className="toolbar">
          <h3>خلاصهٔ روزانه</h3>
          <button
            className="outline"
            disabled={busy !== ""}
            onClick={() =>
              run("digest", async () => {
                setDigest(await request<Digest>({ action: "ai-digest" }));
              })
            }
          >
            <Sparkles /> {busy === "digest" ? "…" : "دریافت"}
          </button>
        </div>
        {digest && (
          <>
            <p>{digest.summary}</p>
            <ul>
              {digest.highlights.map((h, i) => (
                <li key={i}>{h}</li>
              ))}
            </ul>
          </>
        )}
      </section>

      <section className="stack">
        <div className="toolbar">
          <h3>تحلیل روند تقاضا</h3>
          <button
            className="outline"
            disabled={busy !== ""}
            onClick={() =>
              run("trends", async () => {
                const r = await request<{ trends: Trend[] }>({
                  action: "ai-trends",
                });
                setTrends(r.trends);
              })
            }
          >
            <Sparkles /> {busy === "trends" ? "…" : "دریافت"}
          </button>
        </div>
        {trends.length > 0 && (
          <ul>
            {trends.map((t, i) => (
              <li key={i}>
                {t.route} —{" "}
                {t.direction === "up"
                  ? "افزایش"
                  : t.direction === "down"
                    ? "کاهش"
                    : "پایدار"}
                : {t.note}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="stack">
        <div className="toolbar">
          <h3>نرخ کرایه (price intelligence)</h3>
          <button
            className="outline"
            disabled={busy !== ""}
            onClick={() =>
              run("prices", async () => {
                setPrices(await request<PriceResult>({ action: "ai-prices" }));
              })
            }
          >
            <Sparkles /> {busy === "prices" ? "…" : "دریافت"}
          </button>
        </div>
        {prices && (
          <>
            <p>{prices.summary}</p>
            <table>
              <tbody>
                {prices.rates.map((r, i) => (
                  <tr key={i}>
                    <td>{r.route}</td>
                    <td>
                      {r.price} {r.currency} / {r.unit}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </section>

      <section className="stack">
        <div className="toolbar">
          <h3>خلاصهٔ اجرایی</h3>
          <button
            className="outline"
            disabled={busy !== ""}
            onClick={() =>
              run("summary", async () => {
                setExec(await request<Exec>({ action: "ai-summary" }));
              })
            }
          >
            <Sparkles /> {busy === "summary" ? "…" : "دریافت"}
          </button>
        </div>
        {exec && (
          <>
            <p>{exec.summary}</p>
            <ul>
              {exec.keyPoints.map((k, i) => (
                <li key={i}>{k}</li>
              ))}
            </ul>
          </>
        )}
      </section>

      <section className="stack">
        <div className="toolbar">
          <h3>پرسش به زبان طبیعی</h3>
        </div>
        <div className="toolbar">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="مثال: تقاضاهای فعال تهران-بغداد این هفته"
            style={{ flex: 1 }}
          />
          <button
            className="primary"
            disabled={busy !== "" || !query.trim()}
            onClick={() =>
              run("query", async () => {
                setQueryResult(
                  await request<Query>({ action: "ai-query", question: query }),
                );
              })
            }
          >
            {busy === "query" ? "…" : "پرسش"}
          </button>
        </div>
        {queryResult && (
          <>
            <p>{queryResult.answer}</p>
            {queryResult.relevantIds.length > 0 && (
              <p>شناسه‌های مرتبط: {queryResult.relevantIds.join(", ")}</p>
            )}
          </>
        )}
      </section>

      <section className="stack">
        <div className="toolbar">
          <h3>حذف تکراری‌های معنایی</h3>
          <button
            className="outline"
            disabled={busy !== ""}
            onClick={() =>
              run("dedup", async () => {
                setDedup(
                  await request<Dedup>({
                    action: "ai-dedup",
                    permission: true,
                  }),
                );
              })
            }
          >
            <Sparkles /> {busy === "dedup" ? "…" : "بررسی"}
          </button>
        </div>
        {dedup && dedup.groups.length > 0 && (
          <ul>
            {dedup.groups.map((g, i) => (
              <li key={i}>
                نمایندهٔ {dedup.ids[g.representative]} — اعضاء:{" "}
                {g.members.map((m) => dedup.ids[m]).join(", ")}
              </li>
            ))}
          </ul>
        )}
        {dedup && dedup.groups.length === 0 && <p>تکراری معنایی یافت نشد.</p>}
      </section>
    </div>
  );
}
