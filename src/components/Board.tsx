import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import {
  Activity,
  ArrowLeft,
  Bookmark,
  ChevronLeft,
  ClipboardList,
  ExternalLink,
  FileText,
  ListFilter,
  Search,
  Truck,
} from "lucide-react";
import {
  ago,
  day,
  digits,
  fa,
  hour,
  isCompanyDemand,
  normalize,
  stateLabels,
  tgClassLabels,
  type Freight,
} from "../lib/freight";
import type { Filter } from "./Charts";
import { SourceIcon } from "./SourceIcon";
import {
  ColumnPicker,
  loadColumns,
  saveColumns,
  type ColumnOption,
} from "./ColumnPicker";

export const filters: Record<Filter, string> = {
  all: "همه وضعیت‌ها",
  active: "فعال",
  new: "جدید در ۲۴ ساعت",
  review: "نیازمند بررسی",
  international: "بین‌المللی فعال",
  expired: "منقضی",
  closed: "بسته",
  other: "غیرتقاضا",
  signal: "نشانه بازار",
};

const freightColumnOptions = [
  { key: "route", label: "مسیر حمل", group: "متغیرها" },
  { key: "origin", label: "مبدأ", group: "متغیرها" },
  { key: "destination", label: "مقصد", group: "متغیرها" },
  { key: "product", label: "نوع بار", group: "متغیرها" },
  { key: "vehicle", label: "نوع ناوگان", group: "متغیرها" },
  { key: "weight", label: "وزن", group: "متغیرها" },
  { key: "source", label: "منبع", group: "متغیرها" },
  { key: "published", label: "زمان انتشار", group: "متغیرها" },
  { key: "score", label: "امتیاز تشخیص", group: "شاخص‌ها" },
  { key: "status", label: "وضعیت", group: "شاخص‌ها" },
  { key: "classConfidence", label: "اطمینان دسته‌بندی", group: "شاخص‌ها" },
  { key: "engineScore", label: "امتیاز موتور", group: "شاخص‌ها" },
  { key: "expires", label: "اعتبار باقی‌مانده", group: "شاخص‌ها" },
  { key: "copies", label: "تعداد بازنشر", group: "شاخص‌ها" },
  { key: "confirmed", label: "تأیید انسانی", group: "شاخص‌ها" },
  { key: "scope", label: "دامنهٔ حمل", group: "زیردسته‌ها" },
  { key: "klass", label: "دستهٔ قواعد", group: "زیردسته‌ها" },
  { key: "commodity", label: "کالای استخراج‌شده", group: "زیردسته‌ها" },
  { key: "mode", label: "روش حمل", group: "زیردسته‌ها" },
  { key: "incoterm", label: "اینکوترمز", group: "زیردسته‌ها" },
  { key: "hsCode", label: "کد تعرفه", group: "زیردسته‌ها" },
  { key: "originCountry", label: "کشور مبدأ", group: "زیردسته‌ها" },
  { key: "destinationCountry", label: "کشور مقصد", group: "زیردسته‌ها" },
  { key: "aiIntent", label: "نوع تشخیص هوشمند", group: "زیردسته‌ها" },
] as const satisfies readonly ColumnOption[];

type FreightColumnKey = (typeof freightColumnOptions)[number]["key"];
const freightDefaults: FreightColumnKey[] = [
  "route",
  "product",
  "vehicle",
  "weight",
  "source",
  "published",
  "score",
  "status",
];
const FREIGHT_COLUMNS_KEY = "kashf.board.columns.v1";
const freightColumnLabels = Object.fromEntries(
  freightColumnOptions.map((option) => [option.key, option.label]),
) as Record<FreightColumnKey, string>;
const aiIntentLabels: Record<string, string> = {
  demand: "تقاضا",
  supply: "عرضه",
  inquiry: "استعلام",
  closed: "بسته",
  unknown: "نامشخص",
};
const modeLabels: Record<string, string> = {
  road: "جاده‌ای",
  rail: "ریلی",
  sea: "دریایی",
  air: "هوایی",
};

const numericFields = new Set<FreightColumnKey>([
  "score",
  "classConfidence",
  "engineScore",
  "copies",
]);

type ColumnFilter =
  | { kind: "values"; values: string[] }
  | { kind: "range"; min?: number; max?: number };

type Filters = Partial<Record<FreightColumnKey, ColumnFilter>>;

function isNumericField(field: FreightColumnKey) {
  return numericFields.has(field);
}

function numericHint(field: FreightColumnKey) {
  if (field === "classConfidence" || field === "engineScore")
    return "درصد از ۰ تا ۱۰۰";
  if (field === "score") return "امتیاز از ۰ تا ۱۰۰";
  return "تعداد";
}

function freightNumericValue(field: FreightColumnKey, item: Freight) {
  if (field === "score") return item.score;
  if (field === "classConfidence")
    return typeof item.classConfidence === "number"
      ? Math.round(item.classConfidence * 100)
      : null;
  if (field === "engineScore")
    return item.engine
      ? Math.round(item.engine.engineScore * 100)
      : null;
  if (field === "copies") return item.copies;
  return null;
}

function freightFilterValue(
  field: FreightColumnKey,
  item: Freight,
  now: number,
) {
  const extracted = item.extracted;
  switch (field) {
    case "route":
      return `${item.origin || "نامشخص"} ← ${item.destination || "نامشخص"}`;
    case "origin":
      return item.origin || "نامشخص";
    case "destination":
      return item.destination || "نامشخص";
    case "product":
      return item.product || "—";
    case "vehicle":
      return item.vehicle || "—";
    case "weight":
      return digits(item.weight) || "—";
    case "source":
      return item.sourceName || "—";
    case "published": {
      const age = Math.max(0, now - item.published);
      if (age <= hour) return "۱ ساعت اخیر";
      if (age <= day) return "۲۴ ساعت اخیر";
      if (age <= 7 * day) return "۷ روز اخیر";
      return "بیش از ۷ روز";
    }
    case "expires": {
      const left = item.expires - now;
      if (left <= 0) return "منقضی";
      if (left <= 6 * hour) return "کمتر از ۶ ساعت";
      if (left <= day) return "۶ تا ۲۴ ساعت";
      return "بیش از ۲۴ ساعت";
    }
    case "status":
      return item.confirmed ? "تأیید شده" : stateLabels[item.status];
    case "confirmed":
      return item.confirmed ? "تأیید شده" : "تأیید نشده";
    case "scope":
      return item.scope === "domestic"
        ? "داخلی"
        : item.scope === "international"
          ? "بین‌المللی"
          : "نامشخص";
    case "klass":
      return item.klass ? tgClassLabels[item.klass] : "—";
    case "commodity":
      return extracted?.commodity || extracted?.commodityText || "—";
    case "mode":
      return extracted?.mode
        ? modeLabels[extracted.mode] || extracted.mode
        : "—";
    case "incoterm":
      return extracted?.incoterm || "—";
    case "hsCode":
      return extracted?.hsCode || "—";
    case "originCountry":
      return extracted?.originCountry || "—";
    case "destinationCountry":
      return extracted?.destinationCountry || "—";
    case "aiIntent":
      return item.aiIntent
        ? aiIntentLabels[item.aiIntent] || item.aiIntent
        : "—";
    default:
      return "—";
  }
}

function isFilterActive(filter?: ColumnFilter) {
  if (!filter) return false;
  if (filter.kind === "values") return filter.values.length > 0;
  return filter.min !== undefined || filter.max !== undefined;
}

function filterSummary(filter: ColumnFilter) {
  if (filter.kind === "values") {
    if (filter.values.length <= 2) return filter.values.join("، ");
    return `${filter.values.slice(0, 2).join("، ")} +${fa(filter.values.length - 2)}`;
  }
  if (filter.min !== undefined && filter.max !== undefined)
    return `از ${fa(filter.min)} تا ${fa(filter.max)}`;
  if (filter.min !== undefined) return `از ${fa(filter.min)} به بالا`;
  return `تا ${fa(filter.max ?? 0)}`;
}

function FreightColumnFilter({
  field,
  rows,
  now,
  filter,
  onChange,
}: {
  field: FreightColumnKey;
  rows: Freight[];
  now: number;
  filter?: ColumnFilter;
  onChange: (filter: ColumnFilter | undefined) => void;
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [position, setPosition] = useState<CSSProperties>({});
  const rootRef = useRef<HTMLSpanElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const label = freightColumnLabels[field];
  const numeric = isNumericField(field);
  const active = isFilterActive(filter);
  const selected = filter?.kind === "values" ? filter.values : [];
  const range: { min?: number; max?: number } =
    filter?.kind === "range" ? filter : {};
  const options = useMemo(() => {
    if (!open || numeric) return [];
    const counts = new Map<string, number>();
    for (const item of rows) {
      const value = freightFilterValue(field, item, now);
      counts.set(value, (counts.get(value) || 0) + 1);
    }
    return [...counts.entries()]
      .map(([value, count]) => ({ value, count }))
      .sort(
        (first, second) =>
          second.count - first.count ||
          first.value.localeCompare(second.value, "fa"),
      );
  }, [open, numeric, field, rows, now]);
  const visibleOptions = search.trim()
    ? options.filter((option) =>
        normalize(option.value).includes(normalize(search.trim())),
      )
    : options;

  function openMenu() {
    const rect = rootRef.current?.getBoundingClientRect();
    if (!rect) return;
    const width = 280;
    const left = Math.min(
      Math.max(8, rect.right - width),
      window.innerWidth - width - 8,
    );
    const below = window.innerHeight - rect.bottom;
    const style: CSSProperties = { left };
    if (below >= 240) {
      style.top = rect.bottom + 6;
      style.maxHeight = Math.min(360, below - 16);
    } else {
      style.bottom = window.innerHeight - rect.top + 6;
      style.maxHeight = Math.min(360, rect.top - 16);
    }
    setSearch("");
    setPosition(style);
    setOpen(true);
  }

  useEffect(() => {
    if (!open) return;
    const close = (event: Event) => {
      const target = event.target as Node | null;
      if (
        target &&
        (rootRef.current?.contains(target) || menuRef.current?.contains(target))
      )
        return;
      setOpen(false);
    };
    const keydown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        rootRef.current?.querySelector("button")?.focus();
      }
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", keydown);
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", keydown);
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
    };
  }, [open]);

  function setValues(next: string[]) {
    if (next.length === 0) onChange(undefined);
    else onChange({ kind: "values", values: next });
  }

  function changeRange(key: "min" | "max", raw: string) {
    const value = raw.trim() === "" ? undefined : Number(raw);
    const next: { kind: "range"; min?: number; max?: number } = {
      kind: "range",
    };
    if (key === "min") {
      if (value !== undefined && Number.isFinite(value)) next.min = value;
      if (range.max !== undefined) next.max = range.max;
    } else {
      if (range.min !== undefined) next.min = range.min;
      if (value !== undefined && Number.isFinite(value)) next.max = value;
    }
    if (next.min === undefined && next.max === undefined) onChange(undefined);
    else onChange(next);
  }

  return (
    <span className="column-filter-wrap" ref={rootRef}>
      <button
        type="button"
        className={`column-filter-button ${active ? "active" : ""}`}
        aria-label={`فیلتر ستون ${label}`}
        aria-haspopup="dialog"
        aria-expanded={open}
        title={`فیلتر ${label}`}
        onClick={() => {
          if (open) setOpen(false);
          else openMenu();
        }}
      >
        <ListFilter aria-hidden="true" />
      </button>
      {open && (
        <div
          ref={menuRef}
          className="column-filter-menu"
          role="dialog"
          aria-label={`فیلتر ${label}`}
          style={{ ...position, width: 280 }}
        >
          <div className="column-filter-head">
            <b>فیلتر {label}</b>
            {active && (
              <button
                type="button"
                className="column-filter-clear"
                onClick={() => onChange(undefined)}
              >
                پاک کردن
              </button>
            )}
          </div>
          {numeric ? (
            <div className="column-filter-range-box">
              <div className="column-filter-range">
                <label>
                  از
                  <input
                    type="number"
                    inputMode="numeric"
                    value={range.min ?? ""}
                    placeholder="حداقل"
                    onChange={(event) =>
                      changeRange("min", event.target.value)
                    }
                  />
                </label>
                <label>
                  تا
                  <input
                    type="number"
                    inputMode="numeric"
                    value={range.max ?? ""}
                    placeholder="حداکثر"
                    onChange={(event) =>
                      changeRange("max", event.target.value)
                    }
                  />
                </label>
              </div>
              <p className="column-filter-hint">
                {numericHint(field)}؛ خالی‌گذاشتن هر خانه یعنی بدون محدودیت.
              </p>
            </div>
          ) : (
            <>
              <label className="column-filter-search">
                <Search />
                <input
                  autoFocus
                  value={search}
                  placeholder="جستجو در مقادیر…"
                  aria-label={`جستجو در مقادیر ${label}`}
                  onChange={(event) => setSearch(event.target.value)}
                />
              </label>
              <div className="column-filter-actions">
                <button
                  type="button"
                  className="text-button"
                  disabled={!visibleOptions.length}
                  onClick={() =>
                    setValues(
                      visibleOptions.map((option) => option.value),
                    )
                  }
                >
                  انتخاب همه
                </button>
                {selected.length > 0 && (
                  <button
                    type="button"
                    className="text-button"
                    onClick={() => setValues([])}
                  >
                    حذف انتخاب‌ها
                  </button>
                )}
              </div>
              <div className="column-filter-options">
                {visibleOptions.length ? (
                  visibleOptions.map((option) => {
                    const checked = selected.includes(option.value);
                    return (
                      <label
                        className="column-filter-option"
                        key={option.value}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() =>
                            setValues(
                              checked
                                ? selected.filter(
                                    (value) => value !== option.value,
                                  )
                                : [...selected, option.value],
                            )
                          }
                        />
                        <span>{option.value}</span>
                        <b>{fa(option.count)}</b>
                      </label>
                    );
                  })
                ) : (
                  <p className="column-filter-empty">موردی یافت نشد.</p>
                )}
              </div>
            </>
          )}
        </div>
      )}
    </span>
  );
}

function FreightCell({
  field,
  item,
  now,
}: {
  field: FreightColumnKey;
  item: Freight;
  now: number;
}) {
  const extracted = item.extracted;
  switch (field) {
    case "route":
      return (
        <button
          className="route-link"
          title={`${item.origin || "نامشخص"} ← ${item.destination || "نامشخص"}`}
        >
          <span>
            <Truck />
          </span>
          {item.origin || "نامشخص"} <ArrowLeft />{" "}
          {item.destination || "نامشخص"}
        </button>
      );
    case "origin":
      return item.origin || "—";
    case "destination":
      return item.destination || "—";
    case "product":
      return item.product || "—";
    case "vehicle":
      return item.vehicle || "—";
    case "weight":
      return digits(item.weight) || "—";
    case "source":
      return (
        <span className="source-label">
          <SourceIcon id={item.source} />
          <bdi>{item.sourceName}</bdi>
          {isCompanyDemand(item) && (
            <span
              className="demand-badge"
              title="اعلام تقاضای حمل بار از طرف شرکت"
            >
              تقاضا
            </span>
          )}
        </span>
      );
    case "published":
      return <span className="muted">{ago(now, item.published)}</span>;
    case "score":
      return (
        <span className={"score " + (item.score < 65 ? "low" : "")}>
          {fa(item.score)}
          <span>
            <i style={{ width: `${item.score}%` }} />
          </span>
        </span>
      );
    case "status":
      return <Status item={item} />;
    case "classConfidence":
      return typeof item.classConfidence === "number"
        ? `${fa(Math.round(item.classConfidence * 100))}٪`
        : "—";
    case "engineScore":
      return item.engine
        ? `${fa(Math.round(item.engine.engineScore * 100))}٪`
        : "—";
    case "expires": {
      const left = item.expires - now;
      if (left <= 0) return <span className="state closed">منقضی</span>;
      const minutes = Math.max(1, Math.round(left / 60000));
      if (minutes < 60)
        return <span className="column-chip">{fa(minutes)} دقیقه مانده</span>;
      const hours = Math.round(left / hour);
      if (hours < 24)
        return <span className="column-chip">{fa(hours)} ساعت مانده</span>;
      return (
        <span className="column-chip">
          {fa(Math.round(left / (24 * hour)))} روز مانده
        </span>
      );
    }
    case "copies":
      return <span className="column-number">{fa(item.copies)}</span>;
    case "confirmed":
      return (
        <span className={`state ${item.confirmed ? "active" : ""}`}>
          {item.confirmed ? "تأیید شده" : "تأیید نشده"}
        </span>
      );
    case "scope":
      return (
        <span className="column-chip">
          {item.scope === "domestic"
            ? "داخلی"
            : item.scope === "international"
              ? "بین‌المللی"
              : "نامشخص"}
        </span>
      );
    case "klass":
      return item.klass ? (
        <span className="column-chip">{tgClassLabels[item.klass]}</span>
      ) : (
        "—"
      );
    case "commodity":
      return extracted?.commodity || extracted?.commodityText || "—";
    case "mode":
      return extracted?.mode
        ? modeLabels[extracted.mode] || extracted.mode
        : "—";
    case "incoterm":
      return extracted?.incoterm || "—";
    case "hsCode":
      return extracted?.hsCode ? (
        <span dir="ltr">{extracted.hsCode}</span>
      ) : (
        "—"
      );
    case "originCountry":
      return extracted?.originCountry || "—";
    case "destinationCountry":
      return extracted?.destinationCountry || "—";
    case "aiIntent":
      return item.aiIntent ? (
        <span className="column-chip">
          {aiIntentLabels[item.aiIntent] || item.aiIntent}
        </span>
      ) : (
        "—"
      );
    default:
      return "—";
  }
}

export function Status({ item }: { item: Freight }) {
  return (
    <span className={`state ${item.status}`}>
      <i />
      {item.confirmed ? "تأیید شده" : stateLabels[item.status]}
    </span>
  );
}

export function download(rows: Freight[], sample: boolean) {
  const table = [
    [
      "مبدأ",
      "مقصد",
      "کالا",
      "وزن",
      "ناوگان",
      "وضعیت",
      "امتیاز",
      "منبع",
      "زمان انتشار UTC",
      "پایان اعتبار UTC",
      "پیوند",
      "یادداشت",
    ],
    ...rows.map((item) => [
      item.origin,
      item.destination,
      item.product,
      item.weight,
      item.vehicle,
      stateLabels[item.status],
      String(item.score),
      item.sourceName,
      new Date(item.published).toISOString(),
      new Date(item.expires).toISOString(),
      item.url,
      item.note,
    ]),
  ];
  const csv = table
    .map((row) =>
      row
        .map(
          (field) =>
            `"${field.replace(/^\s*[=+@-]/, (value) => "'" + value).replace(/"/g, '""')}"`,
        )
        .join(","),
    )
    .join("\r\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob(["\ufeff", csv], { type: "text/csv;charset=utf-8" }),
  );
  link.download = `kashfbar-${sample ? "sample-" : ""}${new Date().toISOString().slice(0, 10)}.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
}

type BoardProps = {
  rows: Freight[];
  now: number;
  compact: boolean;
  open: (item: Freight) => void;
  save: (item: Freight) => void;
  all: () => void;
  filter: Filter;
  change: (value: Filter) => void;
  search: string;
  query: (value: string) => void;
  scope: string;
  region: (scope: string) => void;
  add: () => void;
  saved: boolean;
};
export function Board({
  rows,
  now,
  compact,
  open,
  save,
  all,
  filter,
  change,
  search,
  query,
  scope,
  region,
  add,
  saved,
}: BoardProps) {
  const [limit, setLimit] = useState(compact ? 10 : 30);
  const [columns, setColumns] = useState<FreightColumnKey[]>(freightDefaults);
  const [filtersState, setFiltersState] = useState<Filters>({});
  useEffect(() => {
    setColumns(
      loadColumns(
        FREIGHT_COLUMNS_KEY,
        freightDefaults,
        freightColumnOptions,
      ),
    );
  }, []);
  const customized = columns.some(
    (key, index) => key !== freightDefaults[index],
  );
  function updateFilter(
    field: FreightColumnKey,
    filter: ColumnFilter | undefined,
  ) {
    setFiltersState((previous) => {
      const next = { ...previous };
      if (isFilterActive(filter)) next[field] = filter!;
      else delete next[field];
      return next;
    });
  }
  function clearFilters() {
    setFiltersState({});
  }
  function chooseColumn(index: number, value: string) {
    const nextField = value as FreightColumnKey;
    const previousField = columns[index];
    const next = columns.map((key, position) =>
      position === index ? nextField : key,
    );
    setColumns(next);
    saveColumns(FREIGHT_COLUMNS_KEY, next);
    if (previousField !== nextField)
      setFiltersState((previous) => {
        if (!previous[previousField]) return previous;
        const updated = { ...previous };
        delete updated[previousField];
        return updated;
      });
  }
  function resetColumns() {
    setColumns([...freightDefaults]);
    saveColumns(FREIGHT_COLUMNS_KEY, freightDefaults);
    clearFilters();
  }
  const activeFilters: { field: FreightColumnKey; filter: ColumnFilter }[] = [];
  for (const field of columns) {
    const filter = filtersState[field];
    if (
      isFilterActive(filter) &&
      !activeFilters.some((entry) => entry.field === field)
    )
      activeFilters.push({ field, filter: filter! });
  }
  const hasFilters = activeFilters.length > 0;
  const visibleRows = rows.filter((item) =>
    columns.every((field) => {
      const filter = filtersState[field];
      if (!isFilterActive(filter)) return true;
      if (filter!.kind === "values")
        return filter!.values.includes(
          freightFilterValue(field, item, now),
        );
      const value = freightNumericValue(field, item);
      if (value === null) return false;
      if (filter!.min !== undefined && value < filter!.min) return false;
      if (filter!.max !== undefined && value > filter!.max) return false;
      return true;
    }),
  );
  return (
    <section className="panel board">
      <div className="panel-heading">
        <div className="panel-title-group">
          <span className="insights-icon-soft teal">
            <ClipboardList />
          </span>
          <h2>
            {compact ? "جدیدترین تقاضاها" : "فهرست تقاضاها"}
            {(!compact || hasFilters) && (
              <small>
                {hasFilters
                  ? `${fa(visibleRows.length)} از ${fa(rows.length)} مورد`
                  : `${fa(rows.length)} مورد`}
              </small>
            )}
          </h2>
        </div>
        <div className="board-heading-actions">
          {customized && (
            <button className="text-button" onClick={resetColumns}>
              بازنشانی ستون‌ها
            </button>
          )}
          {compact ? (
            <button className="text-button" onClick={all}>
              مشاهده همه <ArrowLeft />
            </button>
          ) : (
            <button className="text-button" onClick={add}>
              ورود پیام <FileText />
            </button>
          )}
        </div>
      </div>
      {!compact && (
        <div className="filters">
          <label className="search">
            <Search />
            <input
              placeholder="جستجوی شهر، نوع بار، ناوگان یا منبع"
              value={search}
              onChange={(event) => query(event.target.value)}
            />
          </label>
          <select
            aria-label="محدوده حمل"
            value={scope}
            onChange={(event) => region(event.target.value)}
          >
            <option value="">همه مسیرها</option>
            <option value="domestic">داخلی</option>
            <option value="international">بین‌المللی</option>
          </select>
          <select
            aria-label="وضعیت"
            value={filter}
            onChange={(event) => change(event.target.value as Filter)}
          >
            {Object.entries(filters).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </div>
      )}
      {hasFilters && (
        <div className="column-filter-bar">
          <span className="column-filter-bar-title">
            <ListFilter /> فیلترهای فعال
          </span>
          {activeFilters.map(({ field, filter }) => (
            <span className="column-filter-chip" key={field}>
              <b>{freightColumnLabels[field]}:</b>
              <span>{filterSummary(filter)}</span>
              <button
                type="button"
                aria-label={`حذف فیلتر ${freightColumnLabels[field]}`}
                onClick={() => updateFilter(field, undefined)}
              >
                ×
              </button>
            </span>
          ))}
          <button
            type="button"
            className="text-button"
            onClick={clearFilters}
          >
            پاک کردن همه
          </button>
        </div>
      )}
      <div className="scroll">
        <table
          className={`customizable-table ${customized ? "is-customized" : ""}`}
        >
          <caption className="table-caption">
            برای تغییر دادهٔ هر ستون، عنوان همان ستون را انتخاب کنید. برای
            محدودکردن سطرها، نماد فیلتر کنار هر عنوان را بزنید.
          </caption>
          <thead>
            <tr>
              {columns.map((key, index) => (
                <th key={index}>
                  <div className="column-head">
                    <ColumnPicker
                      value={key}
                      options={freightColumnOptions}
                      onChange={(value) => chooseColumn(index, value)}
                      ariaLabel={`عنوان و دادهٔ ستون ${fa(index + 1)}`}
                    />
                    <FreightColumnFilter
                      field={key}
                      rows={rows}
                      now={now}
                      filter={filtersState[key]}
                      onChange={(filter) => updateFilter(key, filter)}
                    />
                  </div>
                </th>
              ))}
              <th aria-label="عملیات" />
            </tr>
          </thead>
          <tbody>
            {visibleRows.slice(0, limit).map((item) => (
              <tr key={item.id} onClick={() => open(item)}>
                {columns.map((key, index) => (
                  <td
                    key={index}
                    data-label={freightColumnLabels[key]}
                    className={key === "published" ? "muted" : undefined}
                  >
                    <FreightCell field={key} item={item} now={now} />
                  </td>
                ))}
                <td>
                  <div className="actions">
                    <button
                      aria-label={item.saved ? "حذف نشان" : "نشان کردن"}
                      aria-pressed={item.saved}
                      className="bare"
                      onClick={(event) => {
                        event.stopPropagation();
                        save(item);
                      }}
                    >
                      <Bookmark fill={item.saved ? "currentColor" : "none"} />
                    </button>
                    <ChevronLeft />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!visibleRows.length && (
        <div className="empty">
          <Truck />
          <strong>
            {rows.length > 0
              ? "موردی با فیلترهای فعلی پیدا نشد"
              : saved
                ? "مورد نشان‌شده‌ای با این مشخصات نیست"
                : "تقاضایی با این مشخصات یافت نشد"}
          </strong>
          <p>
            {rows.length > 0
              ? "فیلترها را تغییر دهید یا پاک کنید."
              : saved
                ? "از کنار هر تقاضا، نماد نشان را انتخاب کنید."
                : "فیلترها را تغییر دهید یا پیام جدیدی وارد کنید."}
          </p>
          {rows.length > 0 ? (
            <button className="outline" onClick={clearFilters}>
              پاک کردن فیلترها
            </button>
          ) : !saved ? (
            <button className="outline" onClick={add}>
              ورود پیام
            </button>
          ) : null}
        </div>
      )}
      {visibleRows.length > limit && (
        <button className="more" onClick={() => setLimit(limit + 30)}>
          نمایش موارد بیشتر
        </button>
      )}
    </section>
  );
}

export function matchSearch(item: Freight, search: string) {
  return normalize(
    [
      item.origin,
      item.destination,
      item.vehicle,
      item.product,
      item.sourceName,
      item.text,
    ].join(" "),
  ).includes(normalize(search));
}

export function Signals({ rows, now }: { rows: Freight[]; now: number }) {
  const [term, setTerm] = useState("");
  const list = rows.filter((row) => matchSearch(row, term));
  return (
    <section className="panel signals">
      <div className="panel-heading">
        <div className="panel-title-group">
          <span className="insights-icon-soft orange">
            <Activity />
          </span>
          <div>
            <h2>نشانه‌های بازار</h2>
            <p className="panel-subtitle">
              خبر اقتصادی به‌تنهایی به معنای وجود بار فعال نیست و در شمارش
              تقاضاها وارد نمی‌شود.
            </p>
          </div>
        </div>
        <label className="search">
          <Search />
          <input
            placeholder="جستجو در اخبار"
            value={term}
            onChange={(event) => setTerm(event.target.value)}
          />
        </label>
      </div>
      <div className="signal-grid">
        {list.map((row) => (
          <a href={row.url} key={row.id} target="_blank" rel="noreferrer">
            <div>
              <strong dir="auto">{row.text.split(" — ")[0]}</strong>
              <p>
                {row.sourceName} · {ago(now, row.published)}
              </p>
            </div>
            <span className="signal-arrow">
              <ExternalLink />
            </span>
          </a>
        ))}
      </div>
      {!list.length && <div className="empty">خبر مرتبطی در دسترس نیست.</div>}
    </section>
  );
}
