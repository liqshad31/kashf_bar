import { useRef, useState } from "react";
import { Expand, MapPinned, Minus, Plus, X } from "lucide-react";
import { fa, type Freight } from "../lib/freight";

const coordinates: Record<string, [number, number]> = {
  تهران: [51.39, 35.69],
  اصفهان: [51.67, 32.65],
  شیراز: [52.58, 29.59],
  تبریز: [46.29, 38.08],
  مشهد: [59.61, 36.3],
  اهواز: [48.67, 31.32],
  بندرعباس: [56.27, 27.18],
  رشت: [49.6, 37.28],
  کرمان: [57.08, 30.28],
  یزد: [54.37, 31.9],
  باکو: [49.88, 40.4],
  بغداد: [44.37, 33.31],
  اربیل: [44.01, 36.19],
  هرات: [62.2, 34.35],
  بصره: [47.8, 30.5],
  سلیمانیه: [45.43, 35.56],
  قم: [50.88, 34.64],
  اراک: [49.69, 34.1],
  کاشان: [51.44, 33.98],
  کرج: [50.99, 35.84],
  یاسوج: [51.59, 30.67],
  همدان: [48.52, 34.8],
  ارومیه: [45.07, 37.55],
  کرمانشاه: [47.06, 34.32],
  چابهار: [60.64, 25.29],
  زاهدان: [60.86, 29.5],
  بوشهر: [50.84, 28.92],
  "بندر امام خمینی": [49.07, 30.44],
  ماهشهر: [49.2, 30.56],
  آبادان: [48.3, 30.34],
  ایلام: [46.42, 33.64],
  قزوین: [50, 36.27],
  ساری: [53.06, 36.56],
  آمل: [52.35, 36.47],
  گرگان: [54.44, 36.84],
  گرمسار: [52.34, 35.22],
  سبزوار: [57.68, 36.21],
  اردبیل: [48.29, 38.25],
  زنجان: [48.48, 36.68],
  انزلی: [49.46, 37.47],
  قشم: [56.27, 26.96],
  کیش: [53.98, 26.54],
  خرم‌آباد: [48.35, 33.49],
  سمنان: [53.39, 35.57],
  سنندج: [46.99, 35.31],
  بیرجند: [59.22, 32.87],
  بجنورد: [57.32, 37.48],
  بابل: [52.68, 36.55],
  سیرجان: [55.68, 29.45],
  ساوه: [50.35, 35.02],
  دبی: [55.3, 25.27],
  "جبل علی": [55.05, 25],
  دوحه: [51.53, 25.29],
  کابل: [69.2, 34.53],
  ایروان: [44.5, 40.18],
  "عشق آباد": [58.38, 37.96],
  قندهار: [65.7, 31.63],
  بازرگان: [44.38, 39.39],
  پرویزخان: [45.59, 34.56],
  "مرز مهران": [46.16, 33.12],
};
const background = [
  ["ترکیه", 110, 43],
  ["عراق", 145, 170],
  ["افغانستان", 529, 164],
  ["ترکمنستان", 444, 43],
  ["پاکستان", 550, 248],
  ["عربستان", 172, 271],
  ["دریای خزر", 310, 42],
  ["خلیج فارس", 304, 290],
] as const;
function point(name: string) {
  const [longitude, latitude] = coordinates[name];
  return [(longitude - 53) * 16 + 320, (32.5 - latitude) * 19 + 160];
}

export function RouteMap({
  rows,
  open,
}: {
  rows: Freight[];
  open: (item: Freight) => void;
}) {
  const [zoom, setZoom] = useState(1);
  const [shift, setShift] = useState([0, 0]);
  const dialog = useRef<HTMLDialogElement>(null);
  const drag = useRef<number[] | null>(null);
  const active = rows.filter(
    (item) =>
      item.status === "active" &&
      coordinates[item.origin] &&
      coordinates[item.destination],
  );
  const paths = [
    ...new Map(
      active.map((item) => [
        [item.origin, item.destination].sort().join(":"),
        item,
      ]),
    ).values(),
  ].slice(0, 24);
  const cities = [
    ...new Set(paths.flatMap((row) => [row.origin, row.destination])),
  ];
  const map = (
    <div className="map-area" dir="ltr">
      <svg
        viewBox="14 -3 612 326"
        preserveAspectRatio="xMidYMid slice"
        aria-label="مسیرهای فعال دارای مختصات"
        role="img"
        style={{
          cursor: zoom > 1 ? "grab" : "default",
          touchAction: zoom > 1 ? "none" : "pan-y",
        }}
        onPointerDown={(event) => {
          if (zoom > 1) {
            drag.current = [event.clientX - shift[0], event.clientY - shift[1]];
            event.currentTarget.setPointerCapture(event.pointerId);
          }
        }}
        onPointerUp={() => {
          drag.current = null;
        }}
        onPointerCancel={() => {
          drag.current = null;
        }}
        onPointerMove={(event) => {
          if (drag.current)
            setShift([
              Math.max(
                -280 * (zoom - 1),
                Math.min(280 * (zoom - 1), event.clientX - drag.current[0]),
              ),
              Math.max(
                -155 * (zoom - 1),
                Math.min(155 * (zoom - 1), event.clientY - drag.current[1]),
              ),
            ]);
        }}
      >
        <g
          transform={`translate(${320 + shift[0]} ${160 + shift[1]}) scale(${zoom}) translate(-320 -160)`}
        >
          <image href="/iran.svg" x="-80" y="-80" width="800" height="480" />
          {background.map(([label, left, top], index) => (
            <text
              key={label}
              x={left}
              y={top}
              fontSize={index > 5 ? 11 : 13}
              fill={index > 5 ? "#669aae" : "#98a1a3"}
              textAnchor="middle"
            >
              {label}
            </text>
          ))}
          {paths.map((item) => {
            const [startX, startY] = point(item.origin);
            const [endX, endY] = point(item.destination);
            const controlX = (startX + endX) / 2 + (endY - startY) * 0.24;
            const controlY =
              (startY + endY) / 2 - Math.abs(startX - endX) * 0.25;
            return (
              <path
                key={item.id}
                d={`M${startX} ${startY} Q${controlX} ${controlY} ${endX} ${endY}`}
                stroke={item.scope === "international" ? "#5485e5" : "#009882"}
                strokeWidth="2"
                fill="none"
                strokeDasharray="5 4"
                strokeLinecap="round"
                opacity=".87"
              >
                <title>
                  {item.origin} به {item.destination}
                </title>
              </path>
            );
          })}
          {cities.map((city) => {
            const [left, top] = point(city);
            const matching = active.filter(
              (row) => row.origin === city || row.destination === city,
            );
            const color = matching.every((row) => row.scope === "international")
              ? "#487fe6"
              : "#01977f";
            const large = city === "تهران";
            const below =
              top < 38 ||
              [
                "شیراز",
                "بندرعباس",
                "اهواز",
                "اصفهان",
                "بغداد",
                "هرات",
              ].includes(city);
            return (
              <g
                key={city}
                className="pin"
                transform={`translate(${left} ${top}) scale(${1 / Math.sqrt(zoom)})`}
                onClick={() => {
                  dialog.current?.close();
                  open(matching[0]);
                }}
              >
                <title>
                  {city} · {fa(matching.length)} تقاضای فعال
                </title>
                <circle r={large ? 17 : 11} fill={color} opacity=".19" />
                <circle
                  r={large ? 8 : 5.5}
                  fill={color}
                  stroke="white"
                  strokeWidth="2.3"
                />
                <text
                  y={below ? 22 : -13}
                  fontSize={large ? 15 : 13}
                  stroke="white"
                  strokeWidth="3.5"
                  paintOrder="stroke"
                  fontWeight="650"
                  fill="#35465a"
                  textAnchor="middle"
                >
                  {city}
                </text>
              </g>
            );
          })}
        </g>
      </svg>
      <div className="zoom">
        <button
          aria-label="بزرگ‌نمایی"
          disabled={zoom >= 3}
          onClick={() => setZoom(zoom + 0.5)}
        >
          <Plus />
        </button>
        <button
          aria-label="کوچک‌نمایی"
          disabled={zoom === 1}
          onClick={() => {
            setShift([0, 0]);
            setZoom(zoom - 0.5);
          }}
        >
          <Minus />
        </button>
      </div>
      {!paths.length && (
        <span className="map-empty">
          مسیر فعال با مختصات شناخته‌شده وجود ندارد
        </span>
      )}
    </div>
  );
  return (
    <section className="panel map">
      <div className="panel-heading">
        <div className="panel-title-group">
          <span className="insights-icon-soft blue">
            <MapPinned />
          </span>
          <h2>نقشه مسیرهای فعال</h2>
        </div>
        <button
          className="square"
          aria-label="نمای بزرگ نقشه"
          onClick={() => dialog.current?.showModal()}
        >
          <Expand />
        </button>
      </div>
      {map}
      <dialog ref={dialog} className="map-dialog">
        <div className="panel-heading">
          <h2>نقشه مسیرهای فعال</h2>
          <button
            className="square"
            onClick={() => dialog.current?.close()}
            aria-label="بستن"
          >
            <X />
          </button>
        </div>
        {map}
      </dialog>
    </section>
  );
}
