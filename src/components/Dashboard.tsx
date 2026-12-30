import { useEffect, useMemo, useRef, useState } from "react";
import {
  Bell,
  Bookmark,
  CalendarDays,
  ChevronDown,
  CircleHelp,
  Download,
  FileInput,
  LayoutDashboard,
  Plus,
  Radio,
  RefreshCw,
  Sparkles,
  Truck,
} from "lucide-react";
import {
  ago,
  fa,
  isHiddenFleet,
  time,
  type Freight,
  type Snapshot,
  type Source,
  type Verdict,
} from "../lib/freight";
import { preview } from "../lib/preview";
import { Metrics, Trend, matches, type Filter } from "./Charts";
import { RouteMap } from "./RouteMap";
import { Board, download, matchSearch, Signals } from "./Board";
import { Sources } from "./Sources";
import { Details, InputForm, Modal, request } from "./Dialogs";
import { Insights } from "./Insights";
import { AgentWidget } from "./AgentWidget";
function Report() {
  return (
    <div className="stack report">
      <p>
        برای شروع، در «منابع پایش» یک کانال مجاز را فعال کنید یا از «ورود پیام»
        متن یا فایل JSON یک گفتگو را وارد کنید. نمای نمونه مستقل است و تغییراتش
        ذخیره نمی‌شود.
      </p>
      <details open>
        <summary>فعال با تأییدشده چه فرقی دارد؟</summary>
        <p>
          فعال یعنی پیام نشانه‌های درخواست حمل، مسیر مرتبط با ایران و مشخصات بار
          یا ناوگان دارد، امتیاز آن دست‌کم ۶۵ است و مهلتش نگذشته است. این امتیاز
          درصد اطمینان نیست. فقط پس از تماس و ثبت نتیجه، بار را تأییدشده بدانید.
        </p>
        <p>
          در نبود زمان صریح، مهلت داخلی ۱۸ ساعت، فوری داخلی ۶ ساعت و بین‌المللی
          ۴۸ ساعت از انتشار است. تأیید انسانی در نبود مهلت صریح، اعتبار را تا ۱۲
          ساعت پس از بررسی تعیین می‌کند. پیام مبهم را از صف بررسی باز کنید.
        </p>
      </details>
      <details>
        <summary>یافته‌های بررسی مخزن کشف</summary>
        <p>
          در نسخهٔ بررسی‌شده، تابع buildOpportunities در src/store.ts فقط تقاضای
          بین‌المللی را می‌پذیرفت. همچنین داده‌های ساختگی هنگام شروع اضافه
          می‌شدند و ورود دوبارهٔ شناسهٔ یکسان به شواهد نادیده گرفته می‌شد. این
          نسخه مسیر داخلی را هم می‌پذیرد، نمونه را جدا می‌کند و تغییر متن شناسهٔ
          تلگرامی را دوباره تحلیل می‌کند.
        </p>
        <p>
          گزارش نمونهٔ مخزن روی فقط ۵ سند، میانگین F1 دسته‌ها را ۰٫۶۲ ثبت کرده
          بود. این نتیجه معیار دقت نسخهٔ جدید یا فعال بودن واقعی بارها نیست.
        </p>
      </details>
      <details>
        <summary>پوشش و محدودیت منابع</summary>
        <p>
          فهرست کانال‌ها و دسته‌بندی آن‌ها از مخزن کشف‌بار (فایل channels.xlsx)
          گرفته شده است: ۱۸۲ کانال عمومی در سه بخش داخلی، منطقه‌ای و جهانی.
          ربات‌ها و لینک‌های دعوت با روش وب خوانده نمی‌شوند. هر پنج دقیقه حداکثر
          پنج منبع سررسیدشده بررسی می‌شوند. هر اجرا صفحه‌های تازه را تا نشانگر
          قبلی می‌خواند و یک صفحه از آرشیو قدیمی‌تر را تا مرز ۳۱ روز ادامه
          می‌دهد؛ پیام‌های تصویری، حذف‌شده، خصوصی یا گروه‌های بدون پیش‌نمایش وب
          دیده نمی‌شوند.
        </p>
        <p>
          متن هر پست با قواعد استخراج مخزن کشف‌بار در دسته‌های تقاضای صاحب بار،
          تقاضای واسطه، عرضه/سایر و غیرفارسی دسته‌بندی می‌شود و مبدأ، مقصد،
          کالا، وزن، کانتینر، روش حمل، اینکوترمز، کد تعرفه و شماره تماس از متن
          استخراج می‌گردد. عرضهٔ ناوگان به فهرست تقاضاها راه پیدا نمی‌کند.
        </p>
        <p>
          اخبار اقتصادی مهر و تهران تایمز فقط نشانهٔ بازارند. تحلیل پیام تلگرام
          با قواعد محلی است. برای پیام‌های مبهم تلگرام، دسته‌بندی موتور هوش
          مصنوعی فقط با تأیید کاربر و روی نسخهٔ پالایش‌شده درخواست می‌شود؛ نتیجه
          کنار قواعد نشان داده می‌شود و جایگزین آن نیست. نقشه حداکثر ۲۴ مسیر
          دارای مختصات شناخته‌شده را به‌صورت شماتیک نشان می‌دهد.
        </p>
      </details>
      <details>
        <summary>اولویت بهبود دقت</summary>
        <p>
          ابتدا وضعیت بارها را در زمان تماس ثبت کنید. سپس نمونه‌ای مستقل از
          پیام‌های مجاز داخلی و خارجی، شامل بازنشر، لغو و ناوگان خالی را با دو
          بررسی‌کننده برچسب بزنید. دقت فهرست فعال، نرخ کشف بار واقعی و زمان
          تأخیر را به تفکیک منبع بسنجید و بعد مهلت‌ها را تنظیم کنید.
        </p>
      </details>
    </div>
  );
}

const navigation = [
  ["home", "داشبورد", LayoutDashboard],
  ["list", "تقاضاهای بار", Truck],
  ["sources", "منابع پایش", Radio],
  ["saved", "نشان‌شده‌ها", Bookmark],
  ["insights", "بینش AI", Sparkles],
] as const;
type Page = (typeof navigation)[number][0] | "market" | "insights";
type Popup =
  "details" | "input" | "report" | "alerts" | "enable" | "mode" | null;
type SyncResult = {
  count: number;
  checked: number;
  errors: number;
  updated?: number;
};

export function Dashboard({ initialTime }: { initialTime: number }) {
  const [snapshot, setSnapshot] = useState<Snapshot>({
    now: initialTime,
    items: [],
    sources: [],
  });
  const [mode, setMode] = useState<"auto" | "real" | "preview">("auto");

  function mergeItems(previous: Freight[], incoming: Freight[]) {
    const map = new Map<string, Freight>();
    for (const item of previous) map.set(item.id, item);
    for (const item of incoming) map.set(item.id, item);
    return [...map.values()].sort(
      (first, second) => second.published - first.published,
    );
  }
  const [changes, setChanges] = useState<Record<string, Partial<Freight>>>({});
  const [page, setPage] = useState<Page>("home");
  const [popup, setPopup] = useState<Popup>(null);
  const [choice, setChoice] = useState<Source>();
  const [selected, setSelected] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const [scope, setScope] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [failure, setFailure] = useState("");
  const [ready, setReady] = useState(false);
  const [discoveredCandidates, setDiscoveredCandidates] = useState<
    { username: string; mentions: number }[]
  >([]);
  const sequence = useRef(0);
  const { now, sources } = snapshot;
  const real = useMemo(
    () =>
      snapshot.items
        .filter(
          (item) =>
            item.status !== "signal" && !isHiddenFleet(item.vehicle),
        )
        .sort((first, second) => second.published - first.published),
    [snapshot],
  );
  const sample =
    (mode === "preview" || (mode === "auto" && !real.length)) &&
    page !== "sources" &&
    page !== "market";
  const demo = useMemo(
    () =>
      preview(initialTime).map((item) =>
        changes[item.id] ? { ...item, ...changes[item.id] } : item,
      ),
    [initialTime, changes],
  );
  const rows = sample ? demo : real;
  const clock = sample ? initialTime : now;
  const selectedItem = rows.find((item) => item.id === selected);
  const pending = rows.filter((item) => item.status === "review");
  const failed = sources.filter((source) => source.enabled && source.error);
  const visible = rows.filter((item) =>
    page === "home"
      ? item.status !== "signal"
      : (page !== "saved" || item.saved) &&
        matches(item, filter, clock) &&
        (!scope || scope === item.scope) &&
        (!search || matchSearch(item, search)),
  );
  const newest = Math.max(0, ...sources.map((item) => item.checked || 0));
  const heading = {
    home: "داشبورد پایش بار",
    list: "تقاضاهای بار",
    saved: "نشان‌شده‌ها",
    sources: "مدیریت منابع پایش",
    market: "پایش بازار",
    insights: "بینش هوش مصنوعی",
  }[page];

  async function refresh(signal?: AbortSignal) {
    const version = ++sequence.current;
    const data = await request<Snapshot>(undefined, signal);
    if (
      !Array.isArray(data.items) ||
      !Array.isArray(data.sources) ||
      !Number.isFinite(data.now)
    )
      throw new Error("ساختار اطلاعات نامعتبر است.");
    if (version === sequence.current && !signal?.aborted) {
      setSnapshot((previous) => {
        const merged = mergeItems(previous.items, data.items);
        const next: Snapshot = { ...data, items: merged };
        try {
          window.localStorage.setItem(
            "kashf.snapshot.v1",
            JSON.stringify(next),
          );
        } catch {}
        return next;
      });
      setReady(true);
      setFailure("");
    }
    return data;
  }
  useEffect(() => {
    const controller = new AbortController();
    try {
      const cached = window.localStorage.getItem("kashf.snapshot.v1");
      if (cached) {
        const parsed = JSON.parse(cached) as Snapshot;
        if (
          Array.isArray(parsed.items) &&
          Array.isArray(parsed.sources) &&
          Number.isFinite(parsed.now)
        ) {
          setSnapshot(parsed);
          setReady(true);
        }
      }
      const savedMode = window.localStorage.getItem("kashf.mode.v1");
      if (savedMode === "real" || savedMode === "preview") setMode(savedMode);
    } catch {}
    const tick = () =>
      refresh(controller.signal).catch((error) => {
        if (!controller.signal.aborted) setFailure(error.message);
      });
    tick();
    const timer = setInterval(() => {
      if (!document.hidden) tick();
    }, 90000);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, []);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(""), 5500);
    return () => clearTimeout(timer);
  }, [notice]);
  useEffect(() => {
    try {
      window.localStorage.setItem("kashf.mode.v1", mode);
    } catch {}
  }, [mode]);
  function show(next: Popup) {
    setError("");
    setPopup(next);
  }
  function navigate(next: Page, value: Filter = "all") {
    setFilter(value);
    setScope("");
    setSearch("");
    setPage(next);
    show(null);
    window.scrollTo(0, 0);
  }
  function open(item: Freight) {
    setSelected(item.id);
    show("details");
  }
  function openFromAgent(id: string) {
    const item = rows.find((row) => row.id === id) || real.find((row) => row.id === id);
    if (!item) return;
    if (sample) setMode("real");
    open(item);
  }
  async function run(task: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await task();
    } catch (error) {
      setError(error instanceof Error ? error.message : "خطا در انجام درخواست");
    } finally {
      setBusy(false);
    }
  }
  function discover() {
    run(async () => {
      const result = await request<{
        candidates: { username: string; mentions: number }[];
      }>({
        action: "discover-channels",
      });
      setDiscoveredCandidates(result.candidates || []);
      await refresh();
      setNotice(
        result.candidates?.length
          ? `${fa(result.candidates.length)} کانال جدید کشف شد.`
          : "کانال جدیدی کشف نشد.",
      );
    });
  }
  function addDiscovered(username: string) {
    const source = {
      id: "tg:" + username,
      name: "@" + username,
      checked: null,
      enabled: false,
      error: "",
      count: 0,
      discovered: true,
    } as Source;
    enable(source);
  }
  function sync(id?: string) {
    run(async () => {
      const result = await request<SyncResult>({ action: "sync", id });
      await refresh();
      setNotice(
        result.checked
          ? `${fa(result.checked)} منبع بررسی شد؛ ${fa(result.count)} پیام جدید یا ویرایش‌شده${result.errors ? `، ${fa(result.errors)} خطا در دریافت` : ""}.`
          : "منبع فعال تازه‌ای برای بررسی نیست. بین دو درخواست یک دقیقه فاصله بگذارید.",
      );
    });
  }
  function enable(source: Source, permitted = false) {
    if (
      /^(?:tg|bale|eitaa|rubika):/.test(source.id) &&
      !source.enabled &&
      !permitted
    ) {
      setChoice(source);
      show("enable");
      return;
    }
    run(async () => {
      const result = await request<SyncResult>({
        action: "enable",
        id: source.id,
        enabled: !source.enabled,
        permission: permitted,
        discovered: source.discovered === true,
      });
      await refresh();
      show(null);
      setNotice(
        source.enabled
          ? "پایش منبع متوقف شد."
          : result.errors
            ? "منبع ثبت شد، اما دریافت ناموفق بود. وضعیت آن را بررسی کنید."
            : `پایش فعال شد. ${fa(result.count)} پیام ثبت شد.`,
      );
    });
  }
  function categorize(ids: string[], group: string) {
    run(async () => {
      await request<{ updated: number }>({ action: "categorize", ids, group });
      await refresh();
      setNotice(
        group
          ? `${fa(ids.length)} منبع در دستهٔ «${group}» قرار گرفت.`
          : `دستهٔ ${fa(ids.length)} منبع حذف شد.`,
      );
    });
  }
  function enableMany(items: Source[], enabled: boolean) {
    if (!items.length) return;
    run(async () => {
      const result = await request<SyncResult>({
        action: "enable-many",
        ids: items.map((source) => source.id),
        enabled,
        permission: enabled,
      });
      await refresh();
      setNotice(
        enabled
          ? `پایش ${fa(items.length)} منبع فعال شد. ${result.checked ? `${fa(result.checked)} منبع همین حالا بررسی شد؛ بقیه در نوبت پایش زمان‌بندی‌شده‌اند.` : "در نوبت پایش زمان‌بندی‌شده است."}${result.errors ? ` ${fa(result.errors)} خطا در دریافت.` : ""}`
          : `پایش ${fa(items.length)} منبع متوقف شد.`,
      );
    });
  }
  function syncMany(ids: string[]) {
    if (!ids.length) return;
    run(async () => {
      const result = await request<SyncResult>({ action: "sync-many", ids });
      await refresh();
      setNotice(
        result.checked
          ? `${fa(result.checked)} منبع بررسی شد؛ ${fa(result.count)} پیام جدید یا ویرایش‌شده${result.errors ? `، ${fa(result.errors)} خطا در دریافت` : ""}.${result.checked < ids.length ? " در هر درخواست حداکثر ۵ منبع فعال بررسی می‌شود؛ برای بقیه دوباره به‌روزرسانی را بزنید." : ""}`
          : "منبع فعالی در انتخاب نیست.",
      );
    });
  }
  function updateDemo(item: Freight, patch: Partial<Freight>) {
    setChanges((previous) => ({
      ...previous,
      [item.id]: { ...previous[item.id], ...patch },
    }));
  }
  function save(item: Freight) {
    if (sample) {
      updateDemo(item, { saved: !item.saved });
      setNotice(
        item.saved ? "نشان نمونه حذف شد." : "در نشان‌شده‌های نمونه قرار گرفت.",
      );
      return;
    }
    run(async () => {
      await request({ action: "save", id: item.id, saved: !item.saved });
      await refresh();
    });
  }
  function review(verdict: Verdict, note: string) {
    if (!selectedItem) return;
    run(async () => {
      if (sample)
        updateDemo(selectedItem, {
          status: verdict || selectedItem.analysis.status,
          verdict,
          note,
          confirmed: verdict === "active",
        });
      else {
        await request({ action: "review", id: selectedItem.id, verdict, note });
        await refresh();
      }
      show(null);
      setNotice(
        sample ? "نتیجه در نمای نمونه تغییر کرد." : "نتیجهٔ بررسی ثبت شد.",
      );
    });
  }
  const toList = (filter: Filter) => navigate("list", filter);
  const add = () => show("input");
  const activeSources = sources.filter((source) => source.enabled).length;
  const activeRows = rows.filter((row) => row.status === "active").length;
  const signalRows = snapshot.items.filter((item) => item.status === "signal");
  const PageIcon = {
    home: LayoutDashboard,
    list: Truck,
    saved: Bookmark,
    sources: Radio,
    market: Radio,
    insights: Sparkles,
  }[page];
  const heroKicker = {
    home: "مرکز پایش بار",
    list: "فهرست تقاضاها",
    saved: "موارد نشان‌شده",
    sources: "منابع پایش",
    market: "نشانه‌های بازار",
    insights: "بینش هوش مصنوعی",
  }[page];
  const heroPills =
    page === "home"
      ? [`${fa(activeRows)} تقاضای فعال`, `${fa(activeSources)} منبع فعال`]
      : page === "sources"
        ? [`${fa(activeSources)} منبع فعال`, `${fa(sources.length)} منبع`]
        : page === "market"
          ? [`${fa(signalRows.length)} نشانهٔ بازار`]
          : [`${fa(visible.length)} مورد`];
  const pageActions = (
    <div className="toolbar page-hero-actions">
      {page === "sources" || page === "market" ? (
        <button
          className="outline"
          onClick={page === "market" ? () => navigate("sources") : add}
        >
          {page === "market" ? (
            <>
              <ArrowBack />
              منابع پایش
            </>
          ) : (
            <>
              <FileInput />
              ورود پیام
            </>
          )}
        </button>
      ) : (
        <button
          className="outline"
          disabled={!visible.length}
          onClick={() => download(visible, sample)}
        >
          <Download />
          خروجی CSV
        </button>
      )}
      {page === "list" || page === "saved" ? (
        <button className="primary" onClick={add}>
          <Plus />
          ورود پیام
        </button>
      ) : (
        <button className="primary" onClick={() => sync()} disabled={busy}>
          <RefreshCw className={busy ? "spin" : ""} />
          {busy ? "در حال بررسی…" : "به‌روزرسانی"}
        </button>
      )}
    </div>
  );
  return (
    <>
      <header className="top">
        <div className="wrap top-inner">
          <button className="brand" onClick={() => navigate("home")}>
            <img
              src="/asana-logistics-logo.svg"
              width="152"
              height="64"
              alt="ASANA Logistics"
            />
          </button>
          <nav>
            {navigation.map(([key, label, Icon]) => (
              <button
                key={key}
                aria-current={
                  page === key || (key === "sources" && page === "market")
                    ? "page"
                    : undefined
                }
                onClick={() => navigate(key)}
              >
                <Icon />
                {label}
              </button>
            ))}
          </nav>
          <div className="utilities">
            <span className="today">
              <CalendarDays />
              {new Intl.DateTimeFormat("fa-IR", {
                weekday: "long",
                day: "numeric",
                month: "long",
                year: "numeric",
                timeZone: "Asia/Tehran",
              }).format(now)}
            </span>
            <button
              className="bare bell"
              onClick={() => show("alerts")}
              aria-label="اعلان‌ها"
            >
              <Bell />
              {!!(pending.length || failed.length) && <i />}
            </button>
            <button
              className="help"
              onClick={() => show("report")}
              aria-label="راهنما و گزارش فنی"
              title="راهنما و گزارش فنی"
            >
              <CircleHelp />
            </button>
          </div>
        </div>
      </header>
      <main className="wrap">
        {page === "insights" ? (
          <div className="intro">
            <div>
              <div className="heading">
                <h1>{heading}</h1>
                <button
                  onClick={() => show("mode")}
                  className={`mode ${sample ? "sample" : ""}`}
                >
                  {sample ? "نمای نمونه" : "داده واقعی"}
                  <ChevronDown />
                </button>
              </div>
              <div className="subheading">
                <span className={`dot ${failure ? "red" : ""}`} />
                {sample ? "داده‌های آزمایشی" : "وضعیت بر اساس محتوای پیام‌ها"}
                <i />
                {sample
                  ? `زمان نمایش: ${time(clock)}`
                  : newest
                    ? `آخرین پایش: ${ago(now, newest)}`
                    : "در انتظار نخستین پایش"}
              </div>
            </div>
            {pageActions}
          </div>
        ) : (
          <section className="page-hero">
            <div className="page-hero-copy">
              <span className="page-hero-kicker">
                <PageIcon />
                {heroKicker}
              </span>
              <div className="page-hero-title-row">
                <h1>{heading}</h1>
                {page !== "sources" && page !== "market" && (
                  <button
                    onClick={() => show("mode")}
                    className={`mode ${sample ? "sample" : ""}`}
                  >
                    {sample ? "نمای نمونه" : "داده واقعی"}
                    <ChevronDown />
                  </button>
                )}
              </div>
              <div className="page-hero-status">
                <span className={`dot ${failure ? "red" : ""}`} />
                <span>
                  {page === "sources" || page === "market"
                    ? "پایش زمان‌بندی‌شدهٔ منابع فعال"
                    : sample
                      ? "داده‌های آزمایشی"
                      : "وضعیت بر اساس محتوای پیام‌ها"}
                </span>
                <i />
                <span>
                  {sample
                    ? `زمان نمایش: ${time(clock)}`
                    : newest
                      ? `آخرین پایش: ${ago(now, newest)}`
                      : "در انتظار نخستین پایش"}
                </span>
              </div>
            </div>
            <div className="page-hero-side">
              <div className="page-hero-pills">
                {heroPills.map((pill, index) => (
                  <span
                    key={pill}
                    className={`insights-pill ${
                      index === 0 ? "on" : "neutral"
                    }`}
                  >
                    <i />
                    {pill}
                  </span>
                ))}
              </div>
              {pageActions}
            </div>
          </section>
        )}
        {failure && (
          <div className="warning" role="alert">
            {failure}{" "}
            <button
              onClick={() =>
                run(async () => {
                  await refresh();
                })
              }
            >
              تلاش دوباره
            </button>
          </div>
        )}
        {error && !popup && (
          <div className="warning" role="alert">
            {error}
          </div>
        )}
        {snapshot.truncated && !sample && (
          <div className="warning">
            نمایش محدود به ۳۰۰۰ پیام با اولویت نشان‌شده‌ها و پیام‌های اخیر است.
          </div>
        )}
        {!sample && ready && !real.length && page === "home" && (
          <div className="notice">
            هنوز پیامی برای تحلیل وارد نشده است.{" "}
            <button onClick={() => navigate("sources")}>فعال‌سازی کانال</button>{" "}
            یا <button onClick={add}>ورود پیام</button>
          </div>
        )}
        {page === "home" && (
          <>
            <Metrics rows={rows} now={clock} open={toList} />
            <div className="charts">
              <Trend rows={rows} now={clock} />
              <RouteMap rows={rows} open={open} />
            </div>
          </>
        )}
        {page === "sources" ? (
          <Sources
            list={sources}
            now={now}
            busy={busy}
            enable={enable}
            categorize={categorize}
            enableMany={enableMany}
            syncMany={syncMany}
            add={add}
            sync={sync}
            signals={() => navigate("market")}
            discover={discover}
            discovered={discoveredCandidates}
            addDiscovered={addDiscovered}
          />
        ) : page === "market" ? (
          <Signals
            rows={snapshot.items.filter((item) => item.status === "signal")}
            now={now}
          />
        ) : page === "insights" ? (
          <Insights />
        ) : (
          <Board
            key={page}
            rows={visible}
            now={clock}
            saved={page === "saved"}
            compact={page === "home"}
            open={open}
            save={save}
            all={() => toList("all")}
            filter={filter}
            change={setFilter}
            search={search}
            query={setSearch}
            scope={scope}
            region={setScope}
            add={add}
          />
        )}
        <footer>
          <span>کشف‌بار · زمان‌ها به وقت تهران</span>
          <button onClick={() => show("report")}>راهنما و گزارش فنی</button>
        </footer>
      </main>
      {popup && (
        <Modal
          title={
            {
              details: "جزئیات تقاضا",
              mode: "انتخاب داده‌های داشبورد",
              input: "ورود پیام و تحلیل بار",
              report: "راهنما و گزارش فنی",
              enable: "فعال‌سازی پایش کانال عمومی",
              alerts: "اعلان‌ها",
            }[popup]
          }
          close={() => show(null)}
        >
          {popup === "mode" && (
            <div className="stack">
              <p>
                نمای نمونه از اطلاعات ساختگی و جدا از پایگاه داده استفاده
                می‌کند. برای دیدن آگهی‌های واقعی، یک کانال مجاز را فعال کنید یا
                پیام وارد کنید.
              </p>
              <button
                className="primary"
                onClick={() => {
                  setMode("real");
                  navigate("home");
                }}
              >
                نمایش داده‌های واقعی ({fa(real.length)} پیام تجمیع‌شده)
              </button>
              <button
                className="outline"
                onClick={() => {
                  setMode("preview");
                  navigate("home");
                }}
              >
                نمایش نمونه
              </button>
              <button className="outline" onClick={() => navigate("sources")}>
                مدیریت منابع پایش
              </button>
              <button className="text-button" onClick={add}>
                ورود پیام یا فایل <FileInput />
              </button>
            </div>
          )}
          {popup === "details" &&
            (selectedItem ? (
              <Details
                key={selectedItem.id}
                sample={sample}
                item={selectedItem}
                save={() => save(selectedItem)}
                review={review}
                busy={busy}
              />
            ) : (
              <p>این تقاضا دیگر در فهرست نیست.</p>
            ))}
          {popup === "enable" && choice && (
            <form
              className="stack"
              onSubmit={(event) => {
                event.preventDefault();
                enable(choice, true);
              }}
            >
              <strong dir="ltr">
                {choice.id.includes(":")
                  ? `@${choice.id.slice(choice.id.indexOf(":") + 1)}`
                  : choice.id}
              </strong>
              <p>
                متن و زمان پیام‌های قابل دسترس در پیش‌نمایش عمومی وب با موتور
                محلی بررسی و در پایگاه دادهٔ تیم ثبت می‌شود. پیام‌های این کانال
                به‌صورت خودکار به هوش مصنوعی فرستاده نمی‌شوند؛ فقط برای پیام‌های
                مبهم و با تأیید شما، نسخهٔ پالایش‌شده برای دسته‌بندی فرستاده
                می‌شود. در روبیکا فقط مشخصات کانال از صفحهٔ عمومی خوانده می‌شود؛
                پست‌های کانال بدون ورود در دسترس نیستند.
              </p>
              <label className="check">
                <input required type="checkbox" />
                مجوز لازم برای دسترسی، پردازش و نگهداری پیام‌ها طبق شرایط منبع
                را دارم.
              </label>
              <button className="primary" disabled={busy}>
                {busy ? "در حال دریافت…" : "فعال‌سازی و دریافت"}
              </button>
            </form>
          )}
          {popup === "alerts" && (
            <div className="stack">
              {sample && (
                <p>
                  موارد بررسی در این نما نمونه هستند. خطاهای منابع مربوط به پایش
                  واقعی است.
                </p>
              )}
              <button className="outline" onClick={() => toList("review")}>
                {fa(pending.length)} تقاضا در انتظار بررسی
              </button>
              {failed.map((source) => (
                <button
                  key={source.id}
                  className="notice"
                  onClick={() => navigate("sources")}
                >
                  {source.name} · {source.error}
                </button>
              ))}
              {!failed.length && <p>خطای فعالی در منابع ثبت نشده است.</p>}
            </div>
          )}
          {popup === "report" && <Report />}
          {popup === "input" && (
            <InputForm
              busy={busy}
              submit={(entries, file) =>
                run(async () => {
                  const result = await request<{ count: number; id: string }>(
                    file
                      ? { action: "import", entries, permission: true }
                      : { action: "manual", ...entries[0] },
                  );
                  const data = await refresh();
                  setMode("real");
                  navigate("list");
                  const item = data.items.find(
                    (entry) => entry.id === result.id,
                  );
                  if (!file && item) open(item);
                  else
                    setNotice(
                      `${fa(result.count)} پیام پردازش شد. موارد تکراری تجمیع می‌شوند.`,
                    );
                })
              }
            />
          )}
          {error && (
            <p className="warning" role="alert">
              {error}
            </p>
          )}
        </Modal>
      )}
      {notice && !popup && (
        <div className="toast" role="status">
          {notice}
        </div>
      )}
      <AgentWidget
        openItem={openFromAgent}
        onDataChanged={() => {
          refresh().catch(() => {});
        }}
      />
    </>
  );
}

function ArrowBack() {
  return <Radio />;
}
