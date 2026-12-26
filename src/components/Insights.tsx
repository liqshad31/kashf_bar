import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Database,
  ExternalLink,
  FileSearch,
  FileText,
  Globe,
  Layers,
  Link2,
  LoaderCircle,
  MessageSquareText,
  Minus,
  RefreshCw,
  Search,
  Sparkles,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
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
type Tab = "web" | "analysis" | "data";

const providerLabel = (value: string) =>
  value === "tavily"
    ? "جستجوی وب ۱"
    : value === "firecrawl"
      ? "جستجوی وب ۲"
      : "هر دو";

const suggestions = [
  "تقاضاهای فعال تهران به بغداد این هفته",
  "بارهای صادراتی به عراق",
  "کامیون‌های خالی نزدیک مشهد",
];

function hostOf(value: string) {
  try {
    return new URL(value).hostname.replace(/^www\./, "");
  } catch {
    return value;
  }
}

function directionMeta(direction: string) {
  if (direction === "up")
    return { label: "افزایش", tone: "up", Icon: TrendingUp };
  if (direction === "down")
    return { label: "کاهش", tone: "down", Icon: TrendingDown };
  return { label: "پایدار", tone: "flat", Icon: Minus };
}

function crawlStatusLabel(status: string) {
  const value = status.toLowerCase();
  if (value === "completed") return "تکمیل‌شده";
  if (value === "failed" || value === "error") return "ناموفق";
  if (["pending", "processing", "in_progress", "running"].includes(value))
    return "در حال انجام";
  return status;
}

function Stats({
  found,
  ingested,
  skipped,
}: {
  found: number;
  ingested: number;
  skipped: number;
}) {
  return (
    <div className="insights-stats">
      <span className="insights-stat">
        <b>{fa(found)}</b>
        نتیجه
      </span>
      <span className="insights-stat success">
        <b>{fa(ingested)}</b>
        افزوده‌شده
      </span>
      <span className="insights-stat muted">
        <b>{fa(skipped)}</b>
        رد‌شده
      </span>
    </div>
  );
}

function ErrorList({ errors }: { errors: string[] }) {
  if (!errors.length) return null;
  return (
    <div className="insights-inline-error" role="alert">
      <AlertCircle />
      <span>{errors.join(" | ")}</span>
    </div>
  );
}

function WebResults({ results }: { results: WebResult[] }) {
  if (!results.length)
    return (
      <p className="insights-empty-inline">نتیجه‌ای برای نمایش وجود ندارد.</p>
    );
  return (
    <ul className="insights-results">
      {results.map((item, index) => (
        <li key={`${item.provider}-${item.url}-${index}`}>
          <div className="insights-result-head">
            <a href={item.url} target="_blank" rel="noreferrer">
              {item.title || item.url}
              <ExternalLink />
            </a>
            <span className="insights-source-chip">
              {providerLabel(item.provider)}
            </span>
          </div>
          <span className="insights-result-host" dir="ltr">
            {hostOf(item.url)}
          </span>
          {item.snippet && <p>{item.snippet}</p>}
        </li>
      ))}
    </ul>
  );
}

function SectionHead({
  icon,
  title,
  description,
}: {
  icon: ReactNode;
  title: string;
  description: string;
}) {
  return (
    <div className="insights-section-head">
      <span className="insights-icon-soft teal">{icon}</span>
      <div>
        <h3>{title}</h3>
        <p>{description}</p>
      </div>
    </div>
  );
}

export function Insights() {
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("web");
  const [digest, setDigest] = useState<Digest | null>(null);
  const [trends, setTrends] = useState<Trend[] | null>(null);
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
  const [sweepPercent, setSweepPercent] = useState(0);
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
      .then((info) => setJarvis({ configured: Boolean(info.configured) }))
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

  const webReady = webInfo
    ? [webInfo.tavily.configured, webInfo.firecrawl.configured].filter(Boolean)
        .length
    : null;
  const readyQueries = webInfo?.queries.length ?? 0;
  const validUrl = /^https?:\/\//i.test(webUrl.trim());
  const validWebQuery = Boolean(webQuery.trim());
  const anyBusy = busy !== "";

  function testJarvis() {
    void run("check", async () => {
      setCheck(
        await request<{
          ok: boolean;
          message: string;
          latencyMs: number;
        }>({ action: "jarvis-check" }),
      );
    });
  }

  function testWeb() {
    void run("webcheck", async () => {
      setWebCheck(await request<WebCheck>({ action: "webintel-check" }));
    });
  }

  function searchWeb(ingest: boolean) {
    void run("websearch", async () => {
      setWebSearch(
        await request<WebSearchResponse>({
          action: "web-search",
          query: webQuery.trim(),
          provider: webProvider,
          limit: 8,
          ...(ingest ? { ingest: true, permission: true } : {}),
        }),
      );
    });
  }

  function sweepWeb() {
    const queries = webInfo?.queries ?? [];
    if (!queries.length) return;
    void run("websweep", async () => {
      setWebScan(null);
      setSweepPercent(0);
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
          setSweepPercent(Math.round((index / queries.length) * 100));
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
          total.results = [...total.results, ...result.results].slice(0, 40);
          total.queries = [...total.queries, ...result.queries];
          setWebScan({ ...total });
          setSweepPercent(
            Math.min(100, Math.round(((index + 2) / queries.length) * 100)),
          );
        }
      } finally {
        setSweepProgress("");
        setSweepPercent(0);
      }
    });
  }

  function fetchPage() {
    void run("webfetch", async () => {
      setWebFetch(
        await request<WebFetchResponse>({
          action: "web-fetch",
          url: webUrl.trim(),
          provider: webFetchProvider,
          ingest: true,
          permission: true,
        }),
      );
    });
  }

  function crawlSite() {
    void run("webcrawl", async () => {
      setWebCrawl(
        await request<WebCrawlResponse>({
          action: "web-crawl",
          url: webUrl.trim(),
          limit: crawlLimit,
          ingest: true,
          permission: true,
        }),
      );
    });
  }

  function checkCrawl() {
    if (!webCrawl) return;
    void run("webcrawl", async () => {
      setWebCrawl(
        await request<WebCrawlResponse>({
          action: "web-crawl-status",
          id: webCrawl.id,
          ingest: true,
          permission: true,
        }),
      );
    });
  }

  function submitQuery(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!query.trim() || anyBusy) return;
    void run("query", async () => {
      setQueryResult(
        await request<Query>({ action: "ai-query", question: query.trim() }),
      );
    });
  }

  return (
    <div className="insights-page">
      <section className="insights-hero">
        <div className="insights-hero-copy">
          <span className="insights-kicker">
            <Sparkles />
            مرکز فرمان هوشمند
          </span>
          <h2>دستیار هوشمند حمل بار</h2>
          <p>
            داده‌های حمل بار را جست‌وجو کن، از وب جمع‌آوری کن، خلاصه و روند بگیر
            و به زبان طبیعی بپرس. همهٔ تحلیل‌ها روی نسخهٔ پالایش‌شدهٔ پیام‌ها
            انجام می‌شود.
          </p>
          <div className="insights-facts">
            <span>پالایش خودکار داده</span>
            <span>فقط ۳۱ روز اخیر از وب</span>
            <span>نتیجهٔ قواعد جدا و در دسترس</span>
          </div>
        </div>
        <div className="insights-hero-side">
          <span
            className={`insights-pill ${
              jarvis === null ? "idle" : jarvis.configured ? "on" : "off"
            }`}
          >
            <i />
            موتور تحلیل{" "}
            {jarvis === null
              ? "…"
              : jarvis.configured
                ? "فعال"
                : "تنظیم‌نشده"}
          </span>
          <span
            className={`insights-pill ${
              webReady === null ? "idle" : webReady > 0 ? "on" : "off"
            }`}
          >
            <i />
            ابزارهای وب{" "}
            {webReady === null
              ? "…"
              : webReady > 0
                ? `${fa(webReady)} از ۲ آماده`
                : "تنظیم‌نشده"}
          </span>
          <span className="insights-pill neutral">
            <i />
            {fa(readyQueries)} جستجوی آماده
          </span>
        </div>
      </section>

      {error && (
        <div className="insights-alert" role="alert">
          <AlertCircle />
          <span>{error}</span>
          <button
            type="button"
            aria-label="بستن پیام خطا"
            onClick={() => setError("")}
          >
            ×
          </button>
        </div>
      )}

      <div className="insights-status-grid">
        <article className="insights-card insights-status-card">
          <div className="insights-status-top">
            <div className="insights-card-title">
              <span className="insights-icon-soft teal">
                <Sparkles />
              </span>
              <div>
                <h3>اتصال موتور تحلیل</h3>
                <p>
                  {jarvis === null
                    ? "در حال دریافت وضعیت…"
                    : jarvis.configured
                      ? "سرویس تحلیل برای اجرای درخواست‌ها آماده است."
                      : "سرویس تحلیل هنوز در تنظیمات پروژه ثبت نشده است."}
                </p>
              </div>
            </div>
            <button
              type="button"
              className="outline insights-compact-btn"
              disabled={anyBusy}
              onClick={testJarvis}
            >
              {busy === "check" ? (
                <LoaderCircle className="spin" />
              ) : (
                <Sparkles />
              )}
              {busy === "check" ? "در حال تست…" : "تست اتصال"}
            </button>
          </div>
          {check && (
            <div
              className={`insights-check-result ${check.ok ? "ok" : "fail"}`}
              role="status"
            >
              {check.ok ? <CheckCircle2 /> : <AlertCircle />}
              <div>
                <b>
                  {check.ok
                    ? "اتصال برقرار شد"
                    : "اتصال برقرار نشد"}
                </b>
                <p>
                  {check.message}
                  {check.ok
                    ? ` (${fa(Math.round(check.latencyMs / 1000))} ثانیه)`
                    : ""}
                </p>
              </div>
            </div>
          )}
        </article>

        <article className="insights-card insights-status-card">
          <div className="insights-status-top">
            <div className="insights-card-title">
              <span className="insights-icon-soft blue">
                <Globe />
              </span>
              <div>
                <h3>ابزارهای جستجوی وب</h3>
                <p>برای پیدا کردن و افزودن بارهای مرتبط از وب.</p>
              </div>
            </div>
            <button
              type="button"
              className="outline insights-compact-btn"
              disabled={anyBusy}
              onClick={testWeb}
            >
              {busy === "webcheck" ? (
                <LoaderCircle className="spin" />
              ) : (
                <Sparkles />
              )}
              {busy === "webcheck" ? "در حال تست…" : "تست اتصال"}
            </button>
          </div>
          <div className="insights-provider-list">
            {(["tavily", "firecrawl"] as const).map((provider) => {
              const configured = webInfo?.[provider]?.configured;
              const row = webCheck?.results.find(
                (item) => item.provider === provider,
              );
              return (
                <div className="insights-provider-row" key={provider}>
                  <div>
                    <b>{providerLabel(provider)}</b>
                    <span
                      className={`insights-provider-state ${
                        configured === undefined
                          ? "idle"
                          : configured
                            ? "on"
                            : "off"
                      }`}
                    >
                      {configured === undefined
                        ? "در حال بررسی…"
                        : configured
                          ? "کلید ثبت شده"
                          : "کلید ثبت نشده"}
                    </span>
                  </div>
                  {row && (
                    <span
                      className={`insights-provider-result ${
                        row.ok ? "ok" : "fail"
                      }`}
                    >
                      {row.ok ? (
                        <CheckCircle2 />
                      ) : (
                        <AlertCircle />
                      )}
                      {row.ok
                        ? `برقرار شد (${fa(Math.round(row.latencyMs / 1000))} ثانیه)`
                        : row.message}
                    </span>
                  )}
                </div>
              );
            })}
          </div>
        </article>
      </div>

      <div className="insights-tabs" role="tablist" aria-label="بخش‌های بینش هوش مصنوعی">
        <button
          type="button"
          role="tab"
          id="insights-tab-web"
          aria-controls="insights-panel-web"
          aria-selected={tab === "web"}
          className={`insights-tab ${tab === "web" ? "active" : ""}`}
          onClick={() => setTab("web")}
        >
          <Globe />
          کاوش و جمع‌آوری وب
        </button>
        <button
          type="button"
          role="tab"
          id="insights-tab-analysis"
          aria-controls="insights-panel-analysis"
          aria-selected={tab === "analysis"}
          className={`insights-tab ${tab === "analysis" ? "active" : ""}`}
          onClick={() => setTab("analysis")}
        >
          <Sparkles />
          تحلیل‌های هوشمند
        </button>
        <button
          type="button"
          role="tab"
          id="insights-tab-data"
          aria-controls="insights-panel-data"
          aria-selected={tab === "data"}
          className={`insights-tab ${tab === "data" ? "active" : ""}`}
          onClick={() => setTab("data")}
        >
          <Database />
          پرسش و مدیریت داده
        </button>
      </div>

      <div
        id={`insights-panel-${tab}`}
        role="tabpanel"
        aria-labelledby={`insights-tab-${tab}`}
        className="insights-panel"
      >
        {tab === "web" && (
          <div className="insights-tab-body">
            <SectionHead
              icon={<Globe />}
              title="جستجو و کاوش وب"
              description="نتیجه‌های مرتبط با حمل بار از وب و کانال‌های عمومی پیدا و با موتور تحلیل بررسی می‌شوند. فقط دادهٔ ۳۱ روز اخیر و مرتبط با حمل بار افزوده می‌شود."
            />

            <article className="insights-card">
              <div className="insights-card-head">
                <div className="insights-card-title">
                  <span className="insights-icon-soft teal">
                    <Search />
                  </span>
                  <div>
                    <h3>جستجوی آزاد</h3>
                    <p>عبارت دلخواه را در وب جست‌وجو کن.</p>
                  </div>
                </div>
                <span className="insights-tag">حداکثر ۸ نتیجه</span>
              </div>
              <div className="insights-search-row">
                <div className="insights-input-wrap">
                  <Search />
                  <input
                    value={webQuery}
                    onChange={(event) => setWebQuery(event.target.value)}
                    placeholder="مثال: بارگیری تهران به بغداد"
                    aria-label="عبارت جستجوی وب"
                  />
                </div>
                <select
                  aria-label="ابزار جستجوی وب"
                  value={webProvider}
                  onChange={(event) =>
                    setWebProvider(event.target.value as WebProviderChoice)
                  }
                >
                  <option value="both">هر دو ابزار</option>
                  <option value="tavily">جستجوی وب ۱</option>
                  <option value="firecrawl">جستجوی وب ۲</option>
                </select>
                <button
                  type="button"
                  className="outline"
                  disabled={anyBusy || !validWebQuery}
                  onClick={() => searchWeb(false)}
                >
                  {busy === "websearch" ? (
                    <LoaderCircle className="spin" />
                  ) : (
                    <Search />
                  )}
                  {busy === "websearch" ? "در حال جستجو…" : "جستجو"}
                </button>
                <button
                  type="button"
                  className="primary"
                  disabled={anyBusy || !validWebQuery}
                  onClick={() => searchWeb(true)}
                >
                  {busy === "websearch" ? (
                    <LoaderCircle className="spin" />
                  ) : (
                    <Sparkles />
                  )}
                  {busy === "websearch"
                    ? "در حال جستجو…"
                    : "جستجو و افزودن به داشبورد"}
                </button>
              </div>
              {webSearch && (
                <div className="insights-result-box">
                  <div className="insights-result-summary" role="status">
                    <b>
                      {webSearch.found > 0
                        ? "نتیجه‌های جستجو"
                        : "نتیجه‌ای پیدا نشد"}
                    </b>
                    <span dir="auto">{webSearch.query}</span>
                  </div>
                  <Stats
                    found={webSearch.found}
                    ingested={webSearch.ingested}
                    skipped={webSearch.skipped}
                  />
                  <ErrorList errors={webSearch.errors} />
                  <WebResults results={webSearch.results} />
                </div>
              )}
            </article>

            <article className="insights-card insights-sweep-card">
              <div className="insights-card-head">
                <div className="insights-card-title">
                  <span className="insights-icon-soft orange">
                    <Globe />
                  </span>
                  <div>
                    <h3>جمع‌آوری خودکار</h3>
                    <p>
                      {fa(readyQueries)} جستجوی آماده برای تقاضای داخلی، ترانزیت،
                      کرایه، کانال‌های عمومی و خبرهای حمل بار.
                    </p>
                  </div>
                </div>
                <select
                  aria-label="ابزار جمع‌آوری خودکار"
                  value={webProvider}
                  onChange={(event) =>
                    setWebProvider(event.target.value as WebProviderChoice)
                  }
                >
                  <option value="both">هر دو ابزار</option>
                  <option value="tavily">جستجوی وب ۱</option>
                  <option value="firecrawl">جستجوی وب ۲</option>
                </select>
                <button
                  type="button"
                  className="outline"
                  disabled={anyBusy || readyQueries === 0}
                  onClick={sweepWeb}
                >
                  {busy === "websweep" ? (
                    <LoaderCircle className="spin" />
                  ) : (
                    <Globe />
                  )}
                  {busy === "websweep"
                    ? sweepProgress || "در حال جستجو…"
                    : `جمع‌آوری خودکار (${fa(readyQueries)} جستجوی آماده)`}
                </button>
              </div>
              {busy === "websweep" && (
                <div className="insights-progress" role="status">
                  <div className="insights-progress-track">
                    <span
                      className="insights-progress-fill"
                      style={{ width: `${sweepPercent}%` }}
                    />
                  </div>
                  <span>{sweepProgress || "در حال جستجو…"}</span>
                </div>
              )}
              {webScan && (
                <div className="insights-result-box">
                  <Stats
                    found={webScan.found}
                    ingested={webScan.ingested}
                    skipped={webScan.skipped}
                  />
                  <ErrorList errors={webScan.errors} />
                  <WebResults results={webScan.results} />
                </div>
              )}
            </article>

            <article className="insights-card">
              <div className="insights-card-head">
                <div className="insights-card-title">
                  <span className="insights-icon-soft violet">
                    <Link2 />
                  </span>
                  <div>
                    <h3>دریافت صفحه و خزش سایت</h3>
                    <p>
                      یک نشانی وب را مستقیم دریافت کن یا چند صفحهٔ آن سایت را
                      بخز و به داشبورد اضافه کن.
                    </p>
                  </div>
                </div>
              </div>
              <div className="insights-url-row">
                <div className="insights-input-wrap" dir="ltr">
                  <Link2 />
                  <input
                    dir="ltr"
                    value={webUrl}
                    onChange={(event) => setWebUrl(event.target.value)}
                    placeholder="https://example.com/page"
                    aria-label="نشانی صفحهٔ وب"
                  />
                </div>
                <select
                  aria-label="ابزار دریافت صفحه"
                  value={webFetchProvider}
                  onChange={(event) =>
                    setWebFetchProvider(event.target.value as WebProviderChoice)
                  }
                >
                  <option value="firecrawl">جستجوی وب ۲</option>
                  <option value="tavily">جستجوی وب ۱</option>
                  <option value="both">هر دو ابزار</option>
                </select>
              </div>
              <div className="insights-actions-row">
                <button
                  type="button"
                  className="primary"
                  disabled={anyBusy || !validUrl}
                  onClick={fetchPage}
                >
                  {busy === "webfetch" ? (
                    <LoaderCircle className="spin" />
                  ) : (
                    <FileSearch />
                  )}
                  {busy === "webfetch"
                    ? "در حال دریافت…"
                    : "دریافت صفحه و افزودن"}
                </button>
                <span className="insights-actions-divider" />
                <label className="insights-limit-field">
                  تعداد صفحهٔ خزش
                  <input
                    type="number"
                    min={1}
                    max={30}
                    value={crawlLimit}
                    onChange={(event) =>
                      setCrawlLimit(
                        Math.min(
                          30,
                          Math.max(1, Number(event.target.value) || 1),
                        ),
                      )
                    }
                  />
                </label>
                <button
                  type="button"
                  className="outline"
                  disabled={anyBusy || !validUrl}
                  onClick={crawlSite}
                >
                  {busy === "webcrawl" ? (
                    <LoaderCircle className="spin" />
                  ) : (
                    <Layers />
                  )}
                  {busy === "webcrawl" ? "در حال خزش…" : "خزش سایت"}
                </button>
                {webCrawl?.pending && (
                  <button
                    type="button"
                    className="outline"
                    disabled={anyBusy}
                    onClick={checkCrawl}
                  >
                    <RefreshCw
                      className={busy === "webcrawl" ? "spin" : ""}
                    />
                    بررسی نتیجهٔ خزش
                  </button>
                )}
              </div>

              {webFetch && (
                <div className="insights-result-box">
                  <div className="insights-result-summary" role="status">
                    <b>{webFetch.title || webFetch.url}</b>
                    <span className="insights-source-chip">
                      {providerLabel(webFetch.provider)}
                    </span>
                  </div>
                  <Stats
                    found={webFetch.found}
                    ingested={webFetch.ingested}
                    skipped={webFetch.skipped}
                  />
                  <p className="insights-meta-line">
                    {fa(webFetch.chars)} نویسه از صفحه خوانده شد.
                  </p>
                  <ErrorList errors={webFetch.errors} />
                  <WebResults results={webFetch.results} />
                </div>
              )}

              {webCrawl && (
                <div className="insights-result-box">
                  <div className="insights-result-summary" role="status">
                    <b>خزش سایت: {crawlStatusLabel(webCrawl.status)}</b>
                    <span>
                      {fa(webCrawl.completed)} از {fa(webCrawl.total)} صفحه
                    </span>
                  </div>
                  {webCrawl.total > 0 && (
                    <div className="insights-progress-track">
                      <span
                        className="insights-progress-fill"
                        style={{
                          width: `${Math.min(
                            100,
                            Math.round(
                              (webCrawl.completed / webCrawl.total) * 100,
                            ),
                          )}%`,
                        }}
                      />
                    </div>
                  )}
                  <Stats
                    found={webCrawl.pages}
                    ingested={webCrawl.ingested}
                    skipped={webCrawl.skipped}
                  />
                  <WebResults results={webCrawl.results} />
                </div>
              )}
            </article>
          </div>
        )}

        {tab === "analysis" && (
          <div className="insights-tab-body">
            <SectionHead
              icon={<Sparkles />}
              title="تحلیل‌های هوشمند"
              description="از داده‌های موجود، خلاصه و روند بگیر. خروجی هر تحلیل فقط نمایش داده می‌شود و روی دادهٔ اصلی تغییری نمی‌دهد."
            />
            <div className="insights-analysis-grid">
              <article className="insights-card insights-analysis-card">
                <div className="insights-card-title">
                  <span className="insights-icon-soft teal">
                    <FileText />
                  </span>
                  <div>
                    <h3>خلاصهٔ روزانه</h3>
                    <p>چکیدهٔ مهم‌ترین رویدادهای حمل بار امروز.</p>
                  </div>
                </div>
                <button
                  type="button"
                  className="outline insights-action-btn"
                  disabled={anyBusy}
                  onClick={() =>
                    void run("digest", async () => {
                      setDigest(
                        await request<Digest>({ action: "ai-digest" }),
                      );
                    })
                  }
                >
                  {busy === "digest" ? (
                    <LoaderCircle className="spin" />
                  ) : (
                    <Sparkles />
                  )}
                  {busy === "digest" ? "در حال تحلیل…" : "دریافت خلاصه"}
                </button>
                {digest ? (
                  <div className="insights-analysis-result">
                    <p>{digest.summary}</p>
                    {digest.highlights.length > 0 && (
                      <ul className="insights-check-list">
                        {digest.highlights.map((highlight, index) => (
                          <li key={index}>
                            <CheckCircle2 />
                            <span>{highlight}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ) : (
                  <p className="insights-placeholder">
                    هنوز خلاصه‌ای دریافت نشده است.
                  </p>
                )}
              </article>

              <article className="insights-card insights-analysis-card">
                <div className="insights-card-title">
                  <span className="insights-icon-soft blue">
                    <TrendingUp />
                  </span>
                  <div>
                    <h3>تحلیل روند تقاضا</h3>
                    <p>مسیرهایی که تقاضای آن‌ها زیاد، کم یا پایدار شده است.</p>
                  </div>
                </div>
                <button
                  type="button"
                  className="outline insights-action-btn"
                  disabled={anyBusy}
                  onClick={() =>
                    void run("trends", async () => {
                      const result = await request<{ trends: Trend[] }>({
                        action: "ai-trends",
                      });
                      setTrends(result.trends);
                    })
                  }
                >
                  {busy === "trends" ? (
                    <LoaderCircle className="spin" />
                  ) : (
                    <Sparkles />
                  )}
                  {busy === "trends" ? "در حال تحلیل…" : "دریافت روندها"}
                </button>
                {trends ? (
                  trends.length > 0 ? (
                    <ul className="insights-trend-list">
                      {trends.map((trend, index) => {
                        const meta = directionMeta(trend.direction);
                        return (
                          <li
                            key={index}
                            className={`insights-trend-row ${meta.tone}`}
                          >
                            <span className="insights-trend-badge">
                              <meta.Icon />
                              {meta.label}
                            </span>
                            <div>
                              <b>{trend.route}</b>
                              {trend.note && <p>{trend.note}</p>}
                            </div>
                          </li>
                        );
                      })}
                    </ul>
                  ) : (
                    <p className="insights-placeholder">
                      روندی برای نمایش یافت نشد.
                    </p>
                  )
                ) : (
                  <p className="insights-placeholder">
                    هنوز روندی دریافت نشده است.
                  </p>
                )}
              </article>

              <article className="insights-card insights-analysis-card">
                <div className="insights-card-title">
                  <span className="insights-icon-soft orange">
                    <Database />
                  </span>
                  <div>
                    <h3>هوشمندی نرخ کرایه</h3>
                    <p>نرخ‌های گفته‌شده در مسیرها و جمع‌بندی آن‌ها.</p>
                  </div>
                </div>
                <button
                  type="button"
                  className="outline insights-action-btn"
                  disabled={anyBusy}
                  onClick={() =>
                    void run("prices", async () => {
                      setPrices(
                        await request<PriceResult>({ action: "ai-prices" }),
                      );
                    })
                  }
                >
                  {busy === "prices" ? (
                    <LoaderCircle className="spin" />
                  ) : (
                    <Sparkles />
                  )}
                  {busy === "prices" ? "در حال تحلیل…" : "دریافت نرخ‌ها"}
                </button>
                {prices ? (
                  <div className="insights-analysis-result">
                    {prices.summary && <p>{prices.summary}</p>}
                    {prices.rates.length > 0 ? (
                      <div className="insights-table-wrap">
                        <table className="insights-table">
                          <thead>
                            <tr>
                              <th>مسیر</th>
                              <th>نرخ</th>
                            </tr>
                          </thead>
                          <tbody>
                            {prices.rates.map((rate, index) => (
                              <tr key={index}>
                                <td>{rate.route}</td>
                                <td dir="auto">
                                  {rate.price} {rate.currency} / {rate.unit}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="insights-placeholder">
                        نرخی برای نمایش یافت نشد.
                      </p>
                    )}
                  </div>
                ) : (
                  <p className="insights-placeholder">
                    هنوز نرخی دریافت نشده است.
                  </p>
                )}
              </article>

              <article className="insights-card insights-analysis-card">
                <div className="insights-card-title">
                  <span className="insights-icon-soft violet">
                    <MessageSquareText />
                  </span>
                  <div>
                    <h3>خلاصهٔ اجرایی</h3>
                    <p>جمع‌بندی مدیریتی وضعیت بازار و نکته‌های کلیدی.</p>
                  </div>
                </div>
                <button
                  type="button"
                  className="outline insights-action-btn"
                  disabled={anyBusy}
                  onClick={() =>
                    void run("summary", async () => {
                      setExec(await request<Exec>({ action: "ai-summary" }));
                    })
                  }
                >
                  {busy === "summary" ? (
                    <LoaderCircle className="spin" />
                  ) : (
                    <Sparkles />
                  )}
                  {busy === "summary"
                    ? "در حال تحلیل…"
                    : "دریافت خلاصهٔ اجرایی"}
                </button>
                {exec ? (
                  <div className="insights-analysis-result">
                    <p>{exec.summary}</p>
                    {exec.keyPoints.length > 0 && (
                      <ul className="insights-check-list">
                        {exec.keyPoints.map((point, index) => (
                          <li key={index}>
                            <CheckCircle2 />
                            <span>{point}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ) : (
                  <p className="insights-placeholder">
                    هنوز خلاصه‌ای دریافت نشده است.
                  </p>
                )}
              </article>
            </div>
          </div>
        )}

        {tab === "data" && (
          <div className="insights-tab-body">
            <SectionHead
              icon={<Database />}
              title="پرسش و مدیریت داده"
              description="به زبان طبیعی از داده‌ها بپرس، پیام‌های اخیر را غنی‌سازی کن و تکراری‌های معنایی را پیدا کن."
            />

            <article className="insights-card insights-query-card">
              <div className="insights-card-title">
                <span className="insights-icon-soft teal">
                  <MessageSquareText />
                </span>
                <div>
                  <h3>پرسش به زبان طبیعی</h3>
                  <p>
                    سؤال خود را بنویس؛ پاسخ همراه با شناسهٔ موارد مرتبط نمایش
                    داده می‌شود.
                  </p>
                </div>
              </div>
              <form className="insights-query-form" onSubmit={submitQuery}>
                <div className="insights-input-wrap">
                  <MessageSquareText />
                  <input
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    placeholder="مثال: تقاضاهای فعال تهران-بغداد این هفته"
                    aria-label="پرسش به زبان طبیعی"
                  />
                </div>
                <button
                  type="submit"
                  className="primary"
                  disabled={anyBusy || !query.trim()}
                >
                  {busy === "query" ? (
                    <LoaderCircle className="spin" />
                  ) : (
                    <Sparkles />
                  )}
                  {busy === "query" ? "در حال بررسی…" : "پرسش"}
                </button>
              </form>
              <div className="insights-suggestions" aria-label="نمونه پرسش‌ها">
                {suggestions.map((item) => (
                  <button
                    type="button"
                    key={item}
                    className="insights-chip"
                    onClick={() => setQuery(item)}
                  >
                    {item}
                  </button>
                ))}
              </div>
              {queryResult ? (
                <div className="insights-analysis-result">
                  <p>{queryResult.answer}</p>
                  {queryResult.relevantIds.length > 0 && (
                    <div className="insights-ids">
                      <span>شناسه‌های مرتبط</span>
                      <div>
                        {queryResult.relevantIds.map((id, index) => (
                          <code key={`${id}-${index}`}>{id}</code>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                <p className="insights-placeholder">
                  هنوز پرسشی ثبت نشده است.
                </p>
              )}
            </article>

            <div className="insights-data-grid">
              <article className="insights-card insights-data-card">
                <div className="insights-card-title">
                  <span className="insights-icon-soft blue">
                    <RefreshCw />
                  </span>
                  <div>
                    <h3>غنی‌سازی پیام‌ها</h3>
                    <p>
                      استخراج هوشمند فیلدهای حمل بار از ۲۰ پیام اخیر برای
                      تکمیل اطلاعات داشبورد.
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  className="outline insights-action-btn"
                  disabled={anyBusy}
                  onClick={() =>
                    void run("enrich", async () => {
                      const result = await request<{ enriched: number }>({
                        action: "ai-enrich-all",
                        limit: 20,
                      });
                      setEnriched(result.enriched);
                    })
                  }
                >
                  {busy === "enrich" ? (
                    <LoaderCircle className="spin" />
                  ) : (
                    <RefreshCw />
                  )}
                  {busy === "enrich"
                    ? "در حال غنی‌سازی…"
                    : "غنی‌سازی ۲۰ پیام اخیر"}
                </button>
                {enriched !== null && (
                  <div className="insights-check-result ok" role="status">
                    <CheckCircle2 />
                    <div>
                      <b>
                        {enriched > 0
                          ? "غنی‌سازی انجام شد"
                          : "پیامی برای غنی‌سازی نبود"}
                      </b>
                      <p>{fa(enriched)} پیام غنی شد.</p>
                    </div>
                  </div>
                )}
              </article>

              <article className="insights-card insights-data-card">
                <div className="insights-card-title">
                  <span className="insights-icon-soft violet">
                    <Layers />
                  </span>
                  <div>
                    <h3>حذف تکراری‌های معنایی</h3>
                    <p>
                      پیام‌هایی که یک مفهوم را با عبارت‌های متفاوت گفته‌اند پیدا
                      و گروه‌بندی می‌شوند.
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  className="outline insights-action-btn"
                  disabled={anyBusy}
                  onClick={() =>
                    void run("dedup", async () => {
                      setDedup(
                        await request<Dedup>({
                          action: "ai-dedup",
                          permission: true,
                        }),
                      );
                    })
                  }
                >
                  {busy === "dedup" ? (
                    <LoaderCircle className="spin" />
                  ) : (
                    <Sparkles />
                  )}
                  {busy === "dedup" ? "در حال بررسی…" : "بررسی تکراری‌ها"}
                </button>
                {dedup ? (
                  dedup.groups.length > 0 ? (
                    <ul className="insights-dedup-list">
                      {dedup.groups.map((group, index) => (
                        <li key={index}>
                          <div className="insights-dedup-head">
                            <span className="insights-tag">نماینده</span>
                            <bdi>{dedup.ids[group.representative] ?? "—"}</bdi>
                          </div>
                          <p>
                            اعضا:{" "}
                            {group.members
                              .map((member) => dedup.ids[member] ?? "—")
                              .join("، ")}
                          </p>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <div className="insights-check-result ok" role="status">
                      <CheckCircle2 />
                      <div>
                        <b>تکراری معنایی یافت نشد</b>
                        <p>همهٔ پیام‌ها متمایز هستند.</p>
                      </div>
                    </div>
                  )
                ) : (
                  <p className="insights-placeholder">
                    هنوز بررسی نشده است.
                  </p>
                )}
              </article>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
