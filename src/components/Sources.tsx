import { useEffect, useState } from "react";
import {
  ExternalLink,
  FileUp,
  Globe,
  Plus,
  Radio,
  RefreshCw,
  Search,
  Send,
} from "lucide-react";
import { ago, fa, normalize, type Source } from "../lib/freight";
import {
  ColumnPicker,
  loadColumns,
  saveColumns,
  type ColumnOption,
} from "./ColumnPicker";

const sourceColumnOptions = [
  { key: "name", label: "نام منبع و دسته", group: "متغیرها" },
  { key: "type", label: "نوع", group: "متغیرها" },
  { key: "postsDemand", label: "پست استخراج‌شده / تقاضا", group: "متغیرها" },
  { key: "lastPost", label: "آخرین پست", group: "متغیرها" },
  { key: "checked", label: "آخرین بررسی", group: "متغیرها" },
  { key: "status", label: "وضعیت", group: "شاخص‌ها" },
  { key: "count", label: "تعداد پیام‌ها", group: "شاخص‌ها" },
  { key: "demand", label: "تعداد تقاضا", group: "شاخص‌ها" },
  { key: "posts", label: "تعداد پست‌ها", group: "شاخص‌ها" },
  { key: "subscribers", label: "تعداد اعضا", group: "شاخص‌ها" },
  { key: "reliability", label: "امتیاز اعتماد", group: "شاخص‌ها" },
  { key: "spam", label: "تعداد هرزنامه", group: "شاخص‌ها" },
  { key: "archive", label: "وضعیت آرشیو", group: "شاخص‌ها" },
  { key: "platform", label: "پلتفرم", group: "زیردسته‌ها" },
  { key: "section", label: "بخش", group: "زیردسته‌ها" },
  { key: "category", label: "دسته", group: "زیردسته‌ها" },
  { key: "groupName", label: "نام دسته", group: "زیردسته‌ها" },
  { key: "groupSelect", label: "انتخاب دسته", group: "زیردسته‌ها" },
  { key: "language", label: "زبان", group: "زیردسته‌ها" },
  { key: "declaredType", label: "نوع اعلام‌شده", group: "زیردسته‌ها" },
  { key: "id", label: "شناسه", group: "زیردسته‌ها" },
  { key: "discovered", label: "کشف‌شده", group: "زیردسته‌ها" },
] as const satisfies readonly ColumnOption[];

type SourceColumnKey = (typeof sourceColumnOptions)[number]["key"];
const sourceColumnDefaults: SourceColumnKey[] = [
  "name",
  "type",
  "postsDemand",
  "lastPost",
  "checked",
  "status",
];
const SOURCE_COLUMNS_KEY = "kashf.sources.columns.v1";
const sourceColumnLabels = Object.fromEntries(
  sourceColumnOptions.map((option) => [option.key, option.label]),
) as Record<SourceColumnKey, string>;

type Props = {
  list: Source[];
  now: number;
  busy: boolean;
  enable: (source: Source) => void;
  categorize: (ids: string[], group: string) => void;
  enableMany: (sources: Source[], enabled: boolean) => void;
  syncMany: (ids: string[]) => void;
  add: () => void;
  sync: (id: string) => void;
  signals: () => void;
  discover?: () => void;
  discovered?: { username: string; mentions: number }[];
  addDiscovered?: (username: string) => void;
};
export function Sources({
  list,
  now,
  busy,
  enable,
  categorize,
  enableMany,
  syncMany,
  add,
  sync,
  signals,
  discover,
  discovered,
  addDiscovered,
}: Props) {
  const [search, setSearch] = useState("");
  const [state, setState] = useState("all");
  const [section, setSection] = useState("all");
  const [group, setGroup] = useState("all");
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [assignGroup, setAssignGroup] = useState("");
  const [pendingEnable, setPendingEnable] = useState<Source[] | null>(null);
  const [permitted, setPermitted] = useState(false);
  const [newChannel, setNewChannel] = useState("");
  const [platform, setPlatform] = useState<"tg" | "bale" | "eitaa" | "rubika">(
    "tg",
  );
  const [invalid, setInvalid] = useState(false);
  const [columns, setColumns] = useState<SourceColumnKey[]>(
    sourceColumnDefaults,
  );
  useEffect(() => {
    setColumns(
      loadColumns(
        SOURCE_COLUMNS_KEY,
        sourceColumnDefaults,
        sourceColumnOptions,
      ),
    );
  }, []);
  const customizedColumns = columns.some(
    (key, index) => key !== sourceColumnDefaults[index],
  );
  function chooseColumn(index: number, value: string) {
    const next = columns.map((key, position) =>
      position === index ? (value as SourceColumnKey) : key,
    );
    setColumns(next);
    saveColumns(SOURCE_COLUMNS_KEY, next);
  }
  function resetColumns() {
    setColumns([...sourceColumnDefaults]);
    saveColumns(SOURCE_COLUMNS_KEY, sourceColumnDefaults);
  }
  const sections = [
    ...new Set(list.map((source) => source.section).filter(Boolean)),
  ] as string[];
  const groups = [
    ...new Set(list.map((source) => source.groupName).filter(Boolean)),
  ] as string[];
  const activeGroup =
    group === "all" || group === "none" || groups.includes(group)
      ? group
      : "all";
  const inGroup = (source: Source) =>
    activeGroup === "all" ||
    (activeGroup === "none"
      ? !source.groupName
      : source.groupName === activeGroup);
  const filtered = list.filter(
    (source) =>
      normalize(
        source.name +
          " " +
          source.id +
          " " +
          (source.category || "") +
          " " +
          (source.section || "") +
          " " +
          (source.groupName || ""),
      ).includes(normalize(search)) &&
      (state === "all" ||
        (state === "on"
          ? source.enabled
          : state === "off"
            ? !source.enabled
            : source.error)) &&
      (section === "all" || source.section === section) &&
      inGroup(source),
  );
  const chosenSources = list.filter((source) => chosen.has(source.id));
  const chosenOff = chosenSources.filter((source) => !source.enabled);
  const chosenOn = chosenSources.filter((source) => source.enabled);
  const groupOff = filtered.filter((source) => !source.enabled);
  const groupOn = filtered.filter((source) => source.enabled);
  const allChosen =
    filtered.length > 0 && filtered.every((source) => chosen.has(source.id));
  const toggleChosen = (id: string) =>
    setChosen((previous) => {
      const next = new Set(previous);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const toggleAll = () =>
    setChosen((previous) => {
      const next = new Set(previous);
      if (allChosen) filtered.forEach((source) => next.delete(source.id));
      else filtered.forEach((source) => next.add(source.id));
      return next;
    });
  const chooseGroup = () =>
    setChosen((previous) => {
      const next = new Set(previous);
      filtered.forEach((source) => next.add(source.id));
      return next;
    });
  const requestEnable = (items: Source[]) => {
    if (!items.length) return;
    const needsPermission = items.some((source) =>
      /^(?:tg|bale|eitaa|rubika):/.test(source.id),
    );
    if (!needsPermission) {
      enableMany(items, true);
      setChosen(new Set());
      return;
    }
    setPermitted(false);
    setPendingEnable(items);
  };
  const platformOf = (source: Source) => {
    if (source.id.startsWith("tg:")) return "tg";
    if (source.id.startsWith("bale:")) return "bale";
    if (source.id.startsWith("eitaa:")) return "eitaa";
    if (source.id.startsWith("rubika:")) return "rubika";
    return "";
  };
  const platformNames: Record<string, string> = {
    tg: "تلگرام",
    bale: "بله",
    eitaa: "ایتا",
    rubika: "روبیکا",
  };
  const placeholders: Record<string, string> = {
    tg: "@channel یا t.me/channel",
    bale: "@channel یا ble.ir/channel",
    eitaa: "@channel یا eitaa.com/channel",
    rubika: "@channel یا rubika.ir/channel",
  };
  const telegramCount = list.filter((source) =>
    source.id.startsWith("tg:"),
  ).length;
  const renderCell = (source: Source, field: SourceColumnKey) => {
    const platformId = platformOf(source);
    const telegram = platformId === "tg";
    const messenger = Boolean(platformId);
    const linkBase: Record<string, string> = {
      tg: "https://t.me/",
      bale: "https://ble.ir/",
      eitaa: "https://eitaa.com/",
      rubika: "https://rubika.ir/",
    };
    const handle = source.id.includes(":")
      ? source.id.slice(source.id.indexOf(":") + 1)
      : "";
    const archive =
      messenger &&
      platformId !== "rubika" &&
      (source.posts || 0) > 0
        ? source.backfillDone
          ? "آرشیو کامل"
          : "آرشیو ادامه دارد"
        : "";
    switch (field) {
      case "name":
        return (
          <div className="source-label">
            {telegram ? (
              <span className="telegram">
                <Send />
              </span>
            ) : (
              <Globe />
            )}
            <div>
              <bdi>{source.name}</bdi>
              {messenger && (
                <a
                  dir="ltr"
                  href={`${linkBase[platformId]}${handle}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  @{handle}
                </a>
              )}
              {(source.category || source.section) && (
                <div className="source-meta">
                  {[
                    source.category,
                    source.section,
                    source.subscribers ? `${fa(source.subscribers)} عضو` : "",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                  {archive ? ` · ${archive}` : ""}
                  {source.reliability != null && (
                    <span className="reliability">
                      اعتماد: {fa(source.reliability)}
                    </span>
                  )}
                  {source.discovered && (
                    <span className="discovered">کشف‌شده</span>
                  )}
                </div>
              )}
              <select
                className="group-select"
                aria-label={`دستهٔ ${source.name}`}
                value={source.groupName || ""}
                disabled={busy}
                onChange={(event) =>
                  categorize([source.id], event.target.value)
                }
              >
                <option value="">بدون دسته</option>
                {groups.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </select>
            </div>
          </div>
        );
      case "type":
        return source.id.startsWith("web:")
          ? "جستجوی وب"
          : messenger
            ? platformNames[platformId]
            : "خوراک خبری";
      case "postsDemand":
        return messenger
          ? source.posts
            ? `${fa(source.posts)} / ${fa(source.demand || 0)}`
            : source.checked
              ? fa(source.count)
              : "—"
          : source.checked
            ? fa(source.count)
            : "—";
      case "lastPost":
        return (
          <span className="muted">
            {messenger && source.lastPost ? ago(now, source.lastPost) : "—"}
          </span>
        );
      case "checked":
        return source.checked ? ago(now, source.checked) : "—";
      case "status":
        return !source.enabled ? (
          <span className="state">غیرفعال</span>
        ) : source.error ? (
          <span className="state closed">{source.error}</span>
        ) : (
          <span className={`state ${source.checked ? "active" : "review"}`}>
            {source.checked ? "بررسی شد" : "در انتظار بررسی"}
          </span>
        );
      case "count":
        return fa(source.count);
      case "demand":
        return fa(source.demand || 0);
      case "posts":
        return source.posts != null ? fa(source.posts) : "—";
      case "subscribers":
        return source.subscribers != null ? fa(source.subscribers) : "—";
      case "reliability":
        return source.reliability != null ? fa(source.reliability) : "—";
      case "spam":
        return fa(source.spamCount || 0);
      case "archive":
        return archive || "—";
      case "platform":
        return messenger
          ? platformNames[platformId]
          : source.id.startsWith("web:")
            ? "وب"
            : "خوراک";
      case "section":
        return source.section || "—";
      case "category":
        return source.category || "—";
      case "groupName":
        return source.groupName || "—";
      case "groupSelect":
        return (
          <select
            className="group-select"
            aria-label={`دستهٔ ${source.name}`}
            value={source.groupName || ""}
            disabled={busy}
            onChange={(event) => categorize([source.id], event.target.value)}
          >
            <option value="">بدون دسته</option>
            {groups.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
        );
      case "language":
        return source.language || "—";
      case "declaredType":
        return source.declaredType || "—";
      case "id":
        return <span dir="ltr">{source.id}</span>;
      case "discovered":
        return (
          <span className={`state ${source.discovered ? "review" : ""}`}>
            {source.discovered ? "کشف‌شده" : "فهرست ثابت"}
          </span>
        );
      default:
        return "—";
    }
  };
  return (
    <>
      <section className="panel setup source-setup">
        <div className="source-setup-copy">
          <span className="insights-icon-soft teal">
            <Radio />
          </span>
          <div>
            <h2>پایش کانال‌های عمومی تلگرام، بله، ایتا و روبیکا</h2>
            <p>
            فقط کانال‌های مجاز را فعال کنید. خواندن از صفحهٔ عمومی وب و بدون API
            یا توکن انجام می‌شود. برای بله آخرین ۱۰ پیام، برای ایتا صفحات قبلی
            به‌تدریج تا ۳۱ روز خوانده می‌شوند.             در روبیکا فقط مشخصات کانال از
            صفحهٔ عمومی در دسترس است و پست‌ها بدون ورود خوانده نمی‌شوند.
            </p>
          </div>
        </div>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            let selected = platform;
            let raw = newChannel.trim();
            const link = raw.match(
              /^(?:https?:\/\/)?(?:www\.)?(t\.me|ble\.ir|eitaa\.com|rubika\.ir)\/(?:s\/)?(.+)$/i,
            );
            if (link) {
              selected =
                link[1].toLowerCase() === "t.me"
                  ? "tg"
                  : link[1].includes("ble")
                    ? "bale"
                    : link[1].includes("eitaa")
                      ? "eitaa"
                      : "rubika";
              raw = link[2];
            }
            const name = raw.replace(/^@/, "").replace(/\/$/, "");
            const valid =
              selected === "tg"
                ? /^[a-z][a-z0-9_]{4,31}$/.test(name.toLowerCase()) &&
                  !name.toLowerCase().endsWith("bot")
                : /^[A-Za-z0-9_]{3,32}$/.test(name);
            if (
              !valid ||
              list.some(
                (entry) => entry.id === `${selected}:${name}` && entry.enabled,
              )
            ) {
              setInvalid(true);
              return;
            }
            enable({
              id: `${selected}:${selected === "tg" ? name.toLowerCase() : name}`,
              name: "@" + name,
              checked: null,
              enabled: false,
              error: "",
              count: 0,
            });
            setNewChannel("");
            setInvalid(false);
          }}
        >
          <select
            aria-label="پیام‌رسان"
            value={platform}
            onChange={(event) =>
              setPlatform(
                event.target.value as "tg" | "bale" | "eitaa" | "rubika",
              )
            }
          >
            <option value="tg">تلگرام</option>
            <option value="bale">بله</option>
            <option value="eitaa">ایتا</option>
            <option value="rubika">روبیکا</option>
          </select>
          <input
            dir="ltr"
            placeholder={placeholders[platform]}
            aria-label="شناسه کانال"
            value={newChannel}
            onChange={(event) => setNewChannel(event.target.value)}
          />
          <button className="primary" disabled={busy}>
            <Plus />
            افزودن کانال
          </button>
        </form>
        {invalid && (
          <p role="alert">شناسهٔ کانال نامعتبر یا از قبل فعال است.</p>
        )}
      </section>
      {discovered && discovered.length > 0 && (
        <section className="panel discovered-channels">
          <div className="panel-heading">
            <div className="panel-title-group">
              <span className="insights-icon-soft blue">
                <Search />
              </span>
              <h2>کانال‌های کشف‌شده</h2>
            </div>
          </div>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>شناسه</th>
                  <th>تعداد اشاره</th>
                  <th>افزودن</th>
                </tr>
              </thead>
              <tbody>
                {discovered
                  .filter(
                    (candidate) =>
                      !list.some(
                        (source) => source.id === "tg:" + candidate.username,
                      ),
                  )
                  .map((candidate) => (
                    <tr key={candidate.username}>
                      <td dir="ltr">@{candidate.username}</td>
                      <td>{fa(candidate.mentions)}</td>
                      <td>
                        <button
                          className="primary"
                          disabled={busy}
                          onClick={() =>
                            addDiscovered && addDiscovered(candidate.username)
                          }
                        >
                          <Plus />
                          افزودن و فعال‌سازی
                        </button>
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
          {discovered.filter(
            (candidate) =>
              !list.some((source) => source.id === "tg:" + candidate.username),
          ).length === 0 && (
            <div className="empty">همهٔ کانال‌های کشف‌شده اضافه شده‌اند.</div>
          )}
        </section>
      )}
      <section className="panel sources">
        <div className="panel-heading">
          <div className="panel-title-group">
            <span className="insights-icon-soft teal">
              <Radio />
            </span>
            <h2>
              منابع پایش{" "}
              <small>
                {fa(list.filter((source) => source.enabled).length)} فعال از{" "}
                {fa(list.length)} · {fa(telegramCount)} کانال فهرست کشف‌بار در{" "}
                {fa(sections.length)} بخش · {fa(groups.length)} دسته
              </small>
            </h2>
          </div>
          <div className="board-heading-actions">
            {customizedColumns && (
              <button className="text-button" onClick={resetColumns}>
                بازنشانی ستون‌ها
              </button>
            )}
            <button className="text-button" onClick={signals}>
              نشانه‌های بازار <ExternalLink />
            </button>
          </div>
        </div>
        <div className="filters">
          <label className="search">
            <Search />
            <input
              placeholder="جستجو در نام، شناسه، دسته یا بخش"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </label>
          <select
            aria-label="دسته کانال‌ها"
            value={activeGroup}
            onChange={(event) => setGroup(event.target.value)}
          >
            <option value="all">همه دسته‌ها</option>
            <option value="none">بدون دسته</option>
            {groups.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
          <select
            aria-label="بخش کانال‌ها"
            value={section}
            onChange={(event) => setSection(event.target.value)}
          >
            <option value="all">همه بخش‌ها</option>
            {sections.map((item) => (
              <option key={item} value={item}>
                {item}
              </option>
            ))}
          </select>
          <select
            aria-label="وضعیت منبع"
            value={state}
            onChange={(event) => setState(event.target.value)}
          >
            <option value="all">همه منابع</option>
            <option value="on">فعال</option>
            <option value="off">غیرفعال</option>
            <option value="error">دارای خطا</option>
          </select>
          <button className="outline" onClick={add}>
            <FileUp />
            ورود پیام یا فایل
          </button>
          {discover && (
            <button className="outline" onClick={discover} disabled={busy}>
              <Search />
              کشف کانال‌های جدید
            </button>
          )}
        </div>
        {activeGroup !== "all" && filtered.length > 0 && (
          <div className="bulk-bar">
            <strong>
              {activeGroup === "none" ? "بدون دسته" : `دستهٔ ${activeGroup}`}:{" "}
              {fa(filtered.length)} منبع
            </strong>
            <button className="outline" disabled={busy} onClick={chooseGroup}>
              انتخاب همهٔ این دسته
            </button>
            <button
              className="outline"
              disabled={busy || !groupOff.length}
              onClick={() => requestEnable(groupOff)}
            >
              فعال‌سازی این دسته
            </button>
            <button
              className="outline"
              disabled={busy || !groupOn.length}
              onClick={() => enableMany(groupOn, false)}
            >
              غیرفعال‌سازی این دسته
            </button>
            <button
              className="outline"
              disabled={busy || !groupOn.length}
              onClick={() => syncMany(groupOn.map((source) => source.id))}
            >
              <RefreshCw />
              به‌روزرسانی این دسته
            </button>
          </div>
        )}
        {chosen.size > 0 && (
          <div className="bulk-bar">
            <strong>{fa(chosen.size)} منبع انتخاب شد</strong>
            <input
              list="source-group-options"
              aria-label="نام دسته"
              placeholder="نام دستهٔ جدید یا موجود"
              value={assignGroup}
              onChange={(event) => setAssignGroup(event.target.value)}
            />
            <datalist id="source-group-options">
              {groups.map((item) => (
                <option key={item} value={item} />
              ))}
            </datalist>
            <button
              className="outline"
              disabled={busy}
              onClick={() => categorize([...chosen], assignGroup.trim())}
            >
              دسته‌بندی انتخاب‌شده‌ها
            </button>
            <button
              className="outline"
              disabled={busy || !chosenOff.length}
              onClick={() => requestEnable(chosenOff)}
            >
              فعال‌سازی
            </button>
            <button
              className="outline"
              disabled={busy || !chosenOn.length}
              onClick={() => enableMany(chosenOn, false)}
            >
              غیرفعال‌سازی
            </button>
            <button
              className="outline"
              disabled={busy || !chosenOn.length}
              onClick={() => syncMany(chosenOn.map((source) => source.id))}
            >
              <RefreshCw />
              به‌روزرسانی
            </button>
            <button
              className="text-button"
              onClick={() => setChosen(new Set())}
            >
              لغو انتخاب
            </button>
          </div>
        )}
        {pendingEnable && (
          <form
            className="bulk-bar confirm"
            onSubmit={(event) => {
              event.preventDefault();
              enableMany(pendingEnable, true);
              setChosen(new Set());
              setPendingEnable(null);
            }}
          >
            <strong>فعال‌سازی پایش {fa(pendingEnable.length)} منبع</strong>
            <label className="check">
              <input
                type="checkbox"
                required
                checked={permitted}
                onChange={(event) => setPermitted(event.target.checked)}
              />
              مجوز لازم برای دسترسی، پردازش و نگهداری پیام‌ها طبق شرایط منبع را
              دارم. در روبیکا فقط مشخصات کانال خوانده می‌شود.
            </label>
            <button className="primary" disabled={busy || !permitted}>
              تأیید و فعال‌سازی
            </button>
            <button
              type="button"
              className="text-button"
              onClick={() => setPendingEnable(null)}
            >
              انصراف
            </button>
          </form>
        )}
        <div className="scroll">
          <table
            className={`customizable-table ${customizedColumns ? "is-customized" : ""}`}
          >
            <caption className="table-caption">
              برای تغییر دادهٔ هر ستون، عنوان همان ستون را انتخاب کنید.
            </caption>
            <thead>
              <tr>
                <th className="check-col">
                  <input
                    type="checkbox"
                    aria-label="انتخاب همهٔ منابع نمایش‌داده‌شده"
                    checked={allChosen}
                    onChange={toggleAll}
                  />
                </th>
                {columns.map((key, index) => (
                  <th key={index}>
                    <ColumnPicker
                      value={key}
                      options={sourceColumnOptions}
                      onChange={(value) => chooseColumn(index, value)}
                      ariaLabel={`عنوان و دادهٔ ستون ${fa(index + 2)}`}
                    />
                  </th>
                ))}
                <th>پایش</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((source) => (
                <tr key={source.id}>
                  <td className="check-col">
                    <input
                      type="checkbox"
                      aria-label={`انتخاب ${source.name}`}
                      checked={chosen.has(source.id)}
                      onChange={() => toggleChosen(source.id)}
                    />
                  </td>
                  {columns.map((key, index) => (
                    <td
                      key={index}
                      data-label={sourceColumnLabels[key]}
                      className={
                        key === "lastPost"
                          ? "muted"
                          : key === "status" && source.enabled && source.error
                            ? "problem"
                            : undefined
                      }
                    >
                      {renderCell(source, key)}
                    </td>
                  ))}
                  <td>
                    <div className="actions">
                      <button
                        className="toggle"
                        role="switch"
                        aria-label={`پایش ${source.name}`}
                        aria-checked={source.enabled}
                        disabled={busy}
                        onClick={() => enable(source)}
                      >
                        <i />
                      </button>
                      {source.enabled && (
                        <button
                          className="bare"
                          disabled={busy}
                          aria-label="بررسی منبع"
                          onClick={() => sync(source.id)}
                        >
                          <RefreshCw />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!filtered.length && <div className="empty">منبعی یافت نشد.</div>}
      </section>
    </>
  );
}
