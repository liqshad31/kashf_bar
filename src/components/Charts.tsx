import { useId, useState } from "react";
import {
  Activity,
  ArrowDownRight,
  ArrowUpRight,
  ChevronDown,
  CircleDashed,
  Globe2,
  PackageCheck,
  Truck,
} from "lucide-react";
import { day, fa, hour, time, type Freight } from "../lib/freight";

function curve(values: number[], width: number, height: number, max: number) {
  const step = width / (values.length - 1);
  const points = values.map((value, index) => [
    index * step,
    height - (height * value) / max,
  ]);
  return points.reduce((path, [left, top], index) => {
    if (index === 0) return `M0 ${top}`;
    const [previous, start] = points[index - 1];
    const slope = (position: number) => {
      const before = points[position]?.[1] - points[position - 1]?.[1];
      const after = points[position + 1]?.[1] - points[position]?.[1];
      return before * after > 0 ? (before + after) / 6 : 0;
    };
    return `${path} C${previous + step / 3} ${start + slope(index - 1)},${left - step / 3} ${top - slope(index)},${left} ${top}`;
  }, "");
}

function Spark({ values }: { values: number[] }) {
  const id = useId();
  const path = curve(values, 105, 41, Math.max(1, ...values));
  return (
    <svg
      className="spark"
      viewBox="-2 -3 109 50"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={id} x2="0" y2="1">
          <stop stopColor="currentColor" stopOpacity=".24" />
          <stop offset="1" stopColor="currentColor" stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={`${path} L105 47 H0Z`} fill={`url(#${id})`} />
      <path
        d={path}
        stroke="currentColor"
        strokeWidth="2.1"
        fill="none"
        strokeLinecap="round"
      />
    </svg>
  );
}

export type Filter =
  | "active"
  | "new"
  | "review"
  | "international"
  | "all"
  | "closed"
  | "other"
  | "signal"
  | "expired";
export function matches(row: Freight, filter: Filter, now: number) {
  if (filter === "all") return true;
  if (filter === "new")
    return (
      row.published > now - day && !["other", "signal"].includes(row.status)
    );
  if (filter === "international")
    return row.scope === "international" && row.status === "active";
  return row.status === filter;
}

export function Metrics({
  rows,
  now,
  open,
}: {
  rows: Freight[];
  now: number;
  open: (key: Filter) => void;
}) {
  const metrics = [
    ["active", "تقاضاهای فعال", PackageCheck, "teal"],
    ["new", "تقاضای جدید (۲۴ ساعت)", Truck, "blue"],
    ["international", "بارهای بین‌المللی فعال", Globe2, "violet"],
    ["review", "نیازمند بررسی", CircleDashed, "orange"],
  ] as const;
  return (
    <section className="metrics">
      {metrics.map(([key, label, Icon, color]) => {
        const subset = rows.filter((row) => matches(row, key, now));
        const counts = Array.from({ length: 16 }, () => 0);
        for (const row of subset) {
          const index = 15 - Math.floor((now - row.published) / hour);
          if (index >= 0 && index <= 15) counts[index]++;
        }
        const recent = counts[15] + counts[14];
        const prior = counts[13] + counts[12];
        const delta = prior
          ? Math.round((100 * (recent - prior)) / prior)
          : null;
        return (
          <button
            key={key}
            className={`panel metric ${color}`}
            onClick={() => open(key)}
          >
            <span className="metric-label">
              <span className="icon-box">
                <Icon size={21} />
              </span>
              {label}
            </span>
            <span className="metric-main">
              <b>{fa(subset.length)}</b>
              {delta !== null && (
                <span
                  className={`change ${delta < 0 ? "fall" : ""}`}
                  title="تعداد موارد منتشرشده در دو ساعت اخیر نسبت به دو ساعت پیش از آن"
                >
                  {delta < 0 ? <ArrowDownRight /> : <ArrowUpRight />}
                  {fa(Math.abs(delta))}٪
                </span>
              )}
            </span>
            <Spark values={counts} />
          </button>
        );
      })}
    </section>
  );
}

export function Trend({ rows, now }: { rows: Freight[]; now: number }) {
  const [period, setPeriod] = useState(1);
  const [hover, setHover] = useState<number | null>(null);
  const length = period === 1 ? 12 : period === 7 ? 7 : 15;
  const duration = (day * period) / length;
  const buckets = Array.from({ length }, (_, index) => ({
    end: now - (length - 1 - index) * duration,
    domestic: 0,
    international: 0,
  }));
  for (const item of rows) {
    if (item.scope === "unknown" || ["other", "signal"].includes(item.status))
      continue;
    const index = length - 1 - Math.floor((now - item.published) / duration);
    if (buckets[index]) buckets[index][item.scope]++;
  }
  const biggest = Math.max(
    1,
    ...buckets.flatMap((bucket) => [bucket.domestic, bucket.international]),
  );
  const step =
    [1, 2, 5, 10, 15, 20, 25, 40, 50, 75, 100, 150, 200, 500, 1000].find(
      (value) => value * 4 >= biggest,
    ) || Math.ceil(biggest / 4);
  const current = hover === null ? null : buckets[hover];
  const format = (value: number) =>
    period === 1
      ? time(value)
      : new Intl.DateTimeFormat("fa-IR", {
          month: "numeric",
          day: "numeric",
          timeZone: "Asia/Tehran",
        }).format(value);
  return (
    <section className="panel trend">
      <div className="panel-heading">
        <div className="panel-title-group">
          <span className="insights-icon-soft teal">
            <Activity />
          </span>
          <h2>روند کشف تقاضا</h2>
        </div>
        <label className="period">
          <select
            aria-label="بازهٔ زمانی"
            value={period}
            onChange={(event) => {
              setPeriod(+event.target.value);
              setHover(null);
            }}
          >
            <option value="1">۲۴ ساعت اخیر</option>
            <option value="7">۷ روز اخیر</option>
            <option value="30">۳۰ روز اخیر</option>
          </select>
          <ChevronDown />
        </label>
      </div>
      <div className="legend">
        <span>
          <i />
          داخلی
        </span>
        <span>
          <i />
          بین‌المللی
        </span>
      </div>
      <div
        className="plot"
        dir="ltr"
        onPointerLeave={() => setHover(null)}
        onPointerMove={(event) => {
          const box = event.currentTarget.getBoundingClientRect();
          setHover(
            Math.min(
              length - 1,
              Math.max(
                0,
                Math.round(
                  ((event.clientX - box.left) / box.width) * (length - 1),
                ),
              ),
            ),
          );
        }}
      >
        {[0, 1, 2, 3, 4].map((value) => (
          <div
            className="gridline"
            key={value}
            style={{ bottom: `${value * 25}%` }}
          >
            <span>{fa(value * step)}</span>
          </div>
        ))}
        <svg
          className="lines"
          viewBox="0 0 600 190"
          preserveAspectRatio="none"
          role="img"
          aria-label="تعداد تقاضاهای داخلی و بین‌المللی بر پایه زمان انتشار"
        >
          {(["domestic", "international"] as const).map((scope, index) => {
            const line = curve(
              buckets.map((bucket) => bucket[scope]),
              600,
              190,
              step * 4,
            );
            const color = index ? "#5787eb" : "#009780";
            return (
              <g key={scope}>
                <defs>
                  <linearGradient id={scope} x2="0" y2="1">
                    <stop
                      stopColor={color}
                      stopOpacity={index ? ".12" : ".23"}
                    />
                    <stop offset="1" stopColor={color} stopOpacity="0.01" />
                  </linearGradient>
                </defs>
                <path d={`${line}V190H0Z`} fill={`url(#${scope})`} />
                <path
                  d={line}
                  fill="none"
                  stroke={color}
                  strokeWidth="2.7"
                  strokeLinecap="round"
                  vectorEffect="non-scaling-stroke"
                />
              </g>
            );
          })}
        </svg>
        {buckets.map((bucket, index) => (
          <div
            key={index}
            className="tick"
            style={{ left: `${(index * 100) / (length - 1)}%` }}
          >
            {(index % (length > 7 ? 2 : 1) === 0 ||
              (length === 12 && index === 11)) && (
              <span>{format(bucket.end)}</span>
            )}
            {(["domestic", "international"] as const).map((scope) => (
              <i
                key={scope}
                className={scope}
                style={{ bottom: `${(bucket[scope] / (step * 4)) * 100}%` }}
              />
            ))}
          </div>
        ))}
        {current && hover !== null && (
          <div
            className="cursor"
            style={{ left: `${(hover * 100) / (length - 1)}%` }}
          >
            <div dir="rtl" className={hover > length / 2 ? "reverse" : ""}>
              تا {format(current.end)}
              <br />
              داخلی: {fa(current.domestic)}
              <br />
              بین‌المللی: {fa(current.international)}
            </div>
          </div>
        )}
      </div>
      <details className="accessible">
        <summary>داده‌های نمودار</summary>
        {buckets.map((bucket) => (
          <p key={bucket.end}>
            {format(bucket.end)}؛ داخلی {fa(bucket.domestic)}، بین‌المللی{" "}
            {fa(bucket.international)}
          </p>
        ))}
      </details>
    </section>
  );
}
