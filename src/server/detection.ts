import { createHash } from "node:crypto";
import { isValidJalaaliDate, toGregorian } from "jalaali-js";
import {
  day,
  hour,
  isFreightTender,
  isHiddenFleet,
  normalize,
  tgClassLabels,
  type Analysis,
  type ExtractedSummary,
  type Freight,
  type RecordItem,
  type Source,
} from "../lib/freight";
import { classifyRules } from "./classifier";
import { engineInfo, type EngineResult } from "./engine";
import { cargo, places } from "./lexicon";

export const hash = (text: string) =>
  createHash("sha256").update(text).digest("hex").slice(0, 32);
const cities =
  "رشت ساری بابل آمل گرگان زنجان اردبیل همدان سنندج بیرجند کرمان ایلام خرم‌آباد شهرکرد بجنورد سمنان شاهرود یاسوج کاشان ملایر بروجرد زابل آبادان خرمشهر اندیمشک دزفول شوشتر شوش قشم کیش لار مرودشت ساوجبلاغ شهریار اسلامشهر رباط‌کریم ورامین پاکدشت پرند دماوند ملارد بومهن نیشابور سبزوار تربت‌حیدریه میبد یزد اردکان بندرانزلی مراغه مهاباد خوی مریوان بانه لاهیجان بم رفسنجان جیرفت ایرانشهر همدان گنبدکاووس خمین برازجان کازرون جهرم دامغان ملایر".split(
    " ",
  );
const goods =
  "آهن|مواد غذایی|مواد اولیه|مصالح ساختمانی|میوه|پالت|لبنیات|کارتن|سنگ|بار صنعتی|کود|پلاستیک|لوازم منزل|اثاثیه|مبلمان|لوازم خانگی|کلاف|آرد|خوراک دام|بار خشک|سرامیک|فولاد|ماسه|مرغ|نوشابه|کنسانتره|کالا|نفت|ماشین آلات|سبزیجات|چوب".split(
    "|",
  );
const trucks = [
  "تریلی کفی",
  "تریلی چادری",
  "تریلی یخچالی",
  "کامیون جفت",
  "کامیون تک",
  "تک باری",
  "جفت باری",
  "کفی",
  "چادری",
  "چادر",
  "ترانزیت",
  "یخچالی",
  "یخچالدار",
  "یخچال",
  "کمپرسی",
  "تانکر",
  "تریلی",
  "تریلر",
  "کمرشکن",
  "کشنده",
  "مسقف",
  "خاور",
  "نیسان",
  "وانت",
  "ایسوزو",
  "کامیونت",
  "کامیون",
  "ده چرخ",
  "تک",
  "جفت",
  "کانتینر",
  "واگن",
  "truck",
  "reefer",
  "flatbed",
  "trailer",
  "container",
];

function lexicon(rows: string[][]) {
  const entries = new Map<string, string[]>();
  for (const [country, ...names] of rows)
    for (const name of names) {
      const key = normalize(String(name));
      if (key && !entries.has(key)) entries.set(key, [country, names[0]]);
    }
  const alternatives = [...entries.keys()]
    .sort((first, second) => second.length - first.length)
    .map((key) => key.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const pattern = new RegExp(
    `(?<![\\p{L}])(?:${alternatives.join("|")})(?![\\p{L}])`,
    "gu",
  );
  return (text: string) =>
    Array.from(text.matchAll(pattern), (match) => {
      const [country, name] = entries.get(match[0])!;
      return { name, country, index: match.index!, raw: match[0] };
    });
}

const findPlaces = lexicon([
  ...places,
  ...cities.map((city) => ["IR", city]),
  ["IR", "خرم‌آباد", "خرماباد"],
  ["IR", "بندرعباس", "بندرعباس"],
  ["IQ", "سلیمانیه"],
  ["TR", "وان"],
]);
const findGoods = lexicon([
  ...goods.map((name) => ["", name]),
  ...cargo.map((row) => ["", ...row]),
]);
const findTrucks = lexicon(trucks.map((name) => ["", name]));
const offset = 3.5 * hour;

const ROUTE_STOP =
  /(?:نوع\s*(?:بار|ماشین|خودرو)|بار\s*گیری|بارگیری|تخلیه|وزن|تناژ|زمان|کرایه|آدرس|تماس|تلفن|موبایل|شماره|الان|فوری|امروز|فردا|ارسال\s+شد|نیازمند|تعداد|دستگاه|ظرفیت|به\s+مقصد|به\s+سمت|از\s+مبدا|مبدا|مقصد)/u;
const BAD_PLACE =
  /^(?:دعوت|همکاری|مناقصه|مزایده|استخدام|تعدادی|نیازمند|نیازمندیم|فروش|خرید|ارسال|تحویل|حمل|بار|بارگیری|تخلیه|کرایه|نرخ|قیمت|تماس|پیام|کانال|گروه|کشور|استان)$/u;
const VEHICLE_PREFIX =
  /^\s*(?:تک|جفت|تریلی|کامیون|خاور|نیسان|وانت|مسقف|روباز|یخچالدار|یخچالی|کفی|چادری|بارگیری|بارگیر|الان|فوری|از|مبدا|مبداء)\s+/u;

/** Normalize text for route extraction while keeping line breaks. */
export function cleanRouteText(raw: string) {
  return (raw || "")
    .replace(/[۰-۹٠-٩]/g, (digit) => String(digit.charCodeAt(0) & 15))
    .replace(/[يى]/g, "ی")
    .replace(/ك/g, "ک")
    .replace(/[أإآ]/g, "ا")
    .replace(/[\u064b-\u065fـ]/g, "")
    .replace(/[\u200c\u200d_#]/g, " ")
    .replace(/\r/g, "");
}

/** Clean a free-text place value: stop words, emoji, lists, digits and length. */
function placeValue(raw: string) {
  if (/^\s*\d{1,2}\s*[-–—.):]/u.test(raw)) return "";
  let text = (raw.split(/\n|\||\/|،|؛|,|;|\(|\)|\[|\]|←|→/)[0] || "")
    .replace(/[\p{Extended_Pictographic}\u200d\ufe0f]/gu, " ")
    .replace(/#.*$/u, "");
  for (let step = 0; step < 4; step++) {
    const next = text.replace(
      /^\s*(?:از|به|تا|در|سمت|مقصد|مبدا|مبداء|بارگیری|بارگیر|تخلیه|بار)\s+/u,
      "",
    );
    if (next === text) break;
    text = next;
  }
  const stop = ROUTE_STOP.exec(text);
  if (stop && stop.index > 0) text = text.slice(0, stop.index);
  text = text
    .replace(/\s+\d.*$/u, "")
    .replace(/\s+/g, " ")
    .replace(/^[\s\-–—:.,]+|[\s\-–—:.,]+$/g, "")
    .trim();
  if (BAD_PLACE.test(text)) return "";
  if (!/[\p{L}]{2,}/u.test(text)) return "";
  const words = text.split(" ");
  if (words.length > 5) text = words.slice(0, 5).join(" ");
  if (text.length > 40) text = text.slice(0, 40).trim();
  return text;
}

/**
 * Fill a missing or weak route from the post itself. Explicit «مبدا:»/«مقصد:»
 * labels win, then «از X به Y» / «X به Y» phrases, so towns missing from the
 * gazetteer (for example نهبندان or درمیان) still get an origin and destination.
 */
export function refineRoute(
  raw: string,
  origin: string,
  destination: string,
): { origin: string; destination: string } {
  const text = cleanRouteText(raw);
  let nextOrigin = (origin || "").trim();
  let nextDestination = (destination || "").trim();
  const originLabel =
    /(?:^|[\n\r|/•·\-–—]|\s)(?:بارگیری\s+از|بارگیر\s+از|تحویل\s+از|مبدا(?:ء|ها)?)\s*[:：][ \t]*(?:\n[ \t]*)?([^\n]+)/u.exec(
      text,
    );
  const destinationLabel =
    /(?:^|[\n\r|/•·\-–—]|\s)(?:به\s+مقصد|مقصد(?:ها)?|مقاصد|تخلیه\s+در|تخلیه\s+به|تخلیه|تحویل\s+در)\s*[:：][ \t]*(?:\n[ \t]*)?([^\n]+)/u.exec(
      text,
    );
  const labelledOrigin = originLabel ? placeValue(originLabel[1]) : "";
  const labelledDestination = destinationLabel
    ? placeValue(destinationLabel[1])
    : "";
  if (labelledOrigin) nextOrigin = labelledOrigin;
  if (labelledDestination) nextDestination = labelledDestination;
  if (!nextOrigin || !nextDestination) {
    for (const rawLine of text.split(/[\n/|]+/)) {
      const line = rawLine.trim();
      if (line.length < 6 || line.length > 160) continue;
      const match = /^(.{2,60}?)\s+(?:به|تا)\s+(.{2,60})$/u.exec(line);
      if (!match) continue;
      let left = match[1];
      for (let step = 0; step < 8; step++) {
        const next = left.replace(VEHICLE_PREFIX, "");
        if (next === left) break;
        left = next;
      }
      const leftPlace = placeValue(left);
      let rightPlace = placeValue(match[2]);
      if (rightPlace) {
        const goodsHit = findGoods(rightPlace)[0];
        if (goodsHit && goodsHit.index >= 2)
          rightPlace = placeValue(rightPlace.slice(0, goodsHit.index));
      }
      if (!leftPlace || !rightPlace || leftPlace === rightPlace) continue;
      if (!nextOrigin) nextOrigin = leftPlace;
      if (!nextDestination) nextDestination = rightPlace;
      if (nextOrigin && nextDestination) break;
    }
  }
  if (nextOrigin && nextDestination && nextOrigin === nextDestination)
    nextDestination = "";
  return { origin: nextOrigin, destination: nextDestination };
}
const midnight = (date: number) =>
  Math.floor((date + offset) / day) * day - offset;

function deadline(text: string, published: number, international: boolean) {
  let start = midnight(published);
  const explicit = text.match(
    /(?:^|\D)((?:14|20)\d\d)[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)/,
  );
  const clock = text.match(/(?:تا ساعت|ساعت|until)\s*(\d{1,2})(?::(\d{2}))?/);
  const relative = /امروز|فردا|دیروز|today|tomorrow/.test(text);
  let ambiguous = false;
  if (explicit) {
    let [year, month, date] = explicit.slice(1).map(Number);
    if (year < 1500 && isValidJalaaliDate(year, month, date)) {
      const result = toGregorian(year, month, date);
      year = result.gy;
      month = result.gm;
      date = result.gd;
    }
    const utc = Date.UTC(year, month - 1, date);
    if (
      year < 1900 ||
      new Date(utc).getUTCDate() !== date ||
      month < 1 ||
      month > 12
    )
      ambiguous = true;
    else start = utc - offset;
  } else if (/پس ?فردا/.test(text)) start += 2 * day;
  else if (/فردا|tomorrow/.test(text)) start += day;
  else if (/دیروز/.test(text)) start -= day;
  else if (/شنبه|جمعه|\d{1,2}\/\d{1,2}/.test(text)) ambiguous = true;
  let end = start + day;
  if (clock) {
    let hours = Number(clock[1]);
    const minutes = Number(clock[2] || 0);
    if (hours < 12 && /عصر|شب|بعد از ظهر/.test(text)) hours += 12;
    if (hours > 23 || minutes > 59) ambiguous = true;
    else end = start + hours * hour + minutes * 60000;
  }
  const hardDeadline = Boolean(explicit || relative || clock);
  const expires = hardDeadline
    ? end
    : published + (international ? 48 : /فوری|الان/.test(text) ? 6 : 18) * hour;
  return {
    expires,
    hardDeadline,
    ambiguous: ambiguous || expires > published + 14 * day,
  };
}

export function analyze(
  raw: string,
  published: number,
  news = false,
  engine: EngineResult | null = null,
): Analysis {
  const rules = news ? null : classifyRules(raw);
  const powered = engine;
  const engineDriven = news ? null : powered;
  const tenderFreight = !news && isFreightTender(raw);
  const engineFields = powered?.extracted ?? null;
  const text = normalize(raw);
  const matches = findPlaces(text);
  const stops = matches.filter(
    (place, index) =>
      matches.findIndex((other) => other.name === place.name) === index,
  );
  const detailed = stops.filter(
    (place) =>
      !places
        .slice(105)
        .some(
          (country) =>
            country[1] === place.name &&
            stops.some(
              (other) => other !== place && other.country === place.country,
            ),
        ),
  );
  const from =
    detailed.find((place) =>
      /(?:مبدا|بارگیری از|از|from)\s*[:：-]?\s*$/.test(
        text.slice(0, place.index),
      ),
    ) || detailed[0];
  const to =
    detailed.find(
      (place) =>
        place !== from &&
        /(?:مقصد|به|تخلیه|to)\s*[:：-]?\s*$/.test(text.slice(0, place.index)),
    ) || detailed.find((place) => place !== from);
  const fields = rules?.fields || null;
  const refined = refineRoute(
    raw,
    engineFields?.originText ||
      engineFields?.origin ||
      from?.name ||
      fields?.originText ||
      "",
    engineFields?.destinationText ||
      engineFields?.destination ||
      to?.name ||
      fields?.destinationText ||
      "",
  );
  const origin = refined.origin;
  const destination = refined.destination;
  const iran =
    stops.some((place) => place.country === "IR") ||
    fields?.originCountry === "IR" ||
    fields?.destinationCountry === "IR" ||
    Boolean(
      engineFields &&
      (engineFields.originCountry === "IR" ||
        engineFields.destinationCountry === "IR"),
    );
  const transit = /ترانزیت از ایران|از طریق ایران|via iran/.test(text);
  const relevant =
    (iran && (from?.country === "IR" || to?.country === "IR" || transit)) ||
    Boolean(
      fields &&
      (fields.originCountry === "IR" || fields.destinationCountry === "IR"),
    ) ||
    Boolean(
      engineFields &&
      (engineFields.originCountry === "IR" ||
        engineFields.destinationCountry === "IR" ||
        transit),
    );
  const international =
    stops.some((place) => place.country !== "IR") ||
    Boolean(fields?.international) ||
    (engineDriven?.international === true && destination.length > 0) ||
    Boolean(
      engineFields &&
      engineFields.originCountry &&
      engineFields.destinationCountry &&
      engineFields.originCountry !== engineFields.destinationCountry,
    );
  const scope =
    !relevant || !destination
      ? "unknown"
      : international
        ? "international"
        : "domestic";
  const vehicle =
    findTrucks(text)[0]?.name ||
    engineFields?.vehicleLabel ||
    fields?.vehicleType ||
    "";
  const product =
    findGoods(text)[0]?.name ||
    engineFields?.commodityText ||
    fields?.commodityText ||
    "";
  const quantity = text.match(
    /(?<![\d.])(\d{1,5}(?:[٫.]\d+)?)\s*(تن(?:ی)?(?![\p{L}])|کیلو(?:گرم)?|tons?\b|kg\b|tonnes?\b)/u,
  );
  const weight =
    engineFields?.quantityT != null
      ? `${engineFields.quantityT} تن`
      : quantity
        ? `${quantity[1]} ${/کیلو|kg/.test(quantity[2]) ? "کیلوگرم" : "تن"}`
        : fields?.quantityT != null
          ? `${fields.quantityT} تن`
          : "";
  const phone =
    text
      .match(/(?:\+?98|0)[ -]?9(?:[ -]?\d){9}(?!\d)/)?.[0]
      .replace(/[ -]/g, "")
      .replace(/^\+?98/, "0") ||
    engineFields?.phones[0] ||
    fields?.phones[0] ||
    "";
  const closed =
    /لغو شد|منتفی|بار ?گیری شد|بار رفت|اعلام وصول|بار بسته|تکمیل شد|ماشین گرفت|پیدا شد|رزرو شد|بار نداریم|حمل شد|کنسل|تامین شد|نیاز ندار|نیازی نیست|بار برداشته شد|انجام شد|cancelled|load taken|booked/.test(
      text,
    );
  const supplySignal =
    /دنبال بار|بار می ?خوا|بار لازم|بار خواهان|جویای بار|بار نیاز دار|(?:تریلی|کامیون|خاور|نیسان|ماشین|وانت|راننده|کفی|چادری).{0,12}(?:خالی|اماده بارگیری|اماده حمل)|خالی هست|اعلام امادگی|خدمات حمل|حمل بار شما|looking for (?:a )?load|empty truck/.test(
      text,
    );
  const direct =
    /اعلام بار|بار (?:دار|موجود|اماده|فوری)|نیازمند|نیاز به|نیاز داریم|می ?خواهیم|می ?خوام|لازم داریم|درخواست (?:حمل|ماشین)|حمل فوری|بارگیری|کرایه|truck needed|need (?:a )?truck|load available|freight request|مطلوب شاحنة/.test(
      text,
    );
  const rulesDemand =
    rules?.klass === "DEMAND_SHIPPER" || rules?.klass === "DEMAND_BROKER";
  const rulesSupply = rules?.klass === "SUPPLY_OR_OTHER";
  const engineDemand =
    engineDriven?.label === "DEMAND_SHIPPER" ||
    engineDriven?.label === "DEMAND_BROKER";
  const engineSupply = engineDriven?.label === "SUPPLY_OR_OTHER";
  const demand = direct || rulesDemand || engineDemand || tenderFreight;
  const supply = supplySignal && !engineDemand;
  const unclear = detailed.length > 2 && !transit;
  const { expires, hardDeadline, ambiguous } = deadline(
    text,
    published,
    international,
  );
  const evidence = Boolean(
    demand || (vehicle && (weight || product) && destination),
  );
  const commercial =
    /استخدام|فروش (?:تریلی|کامیون|خاور)|بیمه باربری|تبلیغات|دانلود اپلیکیشن|مناقصه|مزایده/.test(
      text,
    );
  const score = Math.min(
    100,
    (demand ? 30 : 0) +
      (scope !== "unknown" ? 25 : 0) +
      (vehicle ? 12 : 0) +
      (weight ? 10 : 0) +
      (product ? 10 : 0) +
      (phone ? 8 : 0) +
      (hardDeadline ? 5 : 0),
  );
  const reasons: string[] = [];
  let status: Analysis["status"] = "review";
  if (news) {
    status = "signal";
    reasons.push("خبر اقتصادی نشانهٔ بازار است، نه سفارش حمل.");
  } else if (closed || powered?.closed) {
    status = "closed";
    reasons.push("عبارت لغو یا اتمام بار یافت شد.");
  } else if (
    !tenderFreight &&
    (engineDemand
      ? false
      : supply ||
        rulesSupply ||
        engineSupply ||
        commercial ||
        (!iran && stops.length >= 2 && !transit) ||
        (!evidence && !vehicle && !weight))
  ) {
    status = "other";
    reasons.push(
      supply || rulesSupply || engineSupply
        ? "نشانهٔ ناوگان خالی یا بارخواهی راننده"
        : commercial
          ? "آگهی تجاری یا مناقصه"
          : "درخواست حمل مرتبط با ایران احراز نشد.",
    );
    if ((rulesSupply || engineSupply) && !supply)
      reasons.push(
        powered
          ? "موتور کشف بار: پیام درخواست حمل نیست (عرضه یا محتوای دیگر)."
          : "قواعد کشف بار: پیام درخواست حمل نیست (عرضه یا محتوای دیگر).",
      );
  } else {
    if (scope === "unknown") reasons.push("مسیر مرتبط با ایران کامل نیست.");
    if (unclear) reasons.push("چند مسیر احتمالی در یک پیام وجود دارد.");
    if (ambiguous) reasons.push("تاریخ یا ساعت بارگیری نیاز به بررسی دارد.");
    if (direct)
      reasons.push("عبارت درخواست حمل یا اعلام بار در متن وجود دارد.");
    if (rulesDemand && !direct)
      reasons.push("قواعد کشف بار: تقاضای صاحب بار یا واسطه تشخیص داده شد.");
    if (tenderFreight)
      reasons.push("مناقصه یا مزایدهٔ حمل بار تشخیص داده شد.");
    if (vehicle) reasons.push(`ناوگان درخواستی: ${vehicle}`);
    if (weight) reasons.push(`وزن اعلامی: ${weight}`);
    if (
      evidence &&
      scope !== "unknown" &&
      !unclear &&
      !ambiguous &&
      score >= 65 &&
      (vehicle || product || weight)
    )
      status = "active";
    else reasons.push("پیش از اقدام، جزئیات را با منبع بررسی کنید.");
    reasons.push(
      hardDeadline
        ? "مهلت از تاریخ یا ساعت متن استخراج شد."
        : "مهلت برآوردی است؛ زمان قطعی در متن نیست.",
    );
  }
  const fingerprint = hash(
    phone && destination && (vehicle || product)
      ? [origin, destination, product, weight, vehicle, phone]
          .map((value) => normalize(value).replace(/[^\p{L}\p{N}]+/gu, ""))
          .join("|")
      : normalize(text.replace(/https?:\/\/\S+|@\w+/g, ""))
          .replace(/[\p{Extended_Pictographic}\u200d\ufe0f]/gu, " ")
          .replace(/[^\p{L}\p{N}]+/gu, " ")
          .trim(),
  );
  if (powered) {
    const summary = `موتور کشف بار: ${tgClassLabels[powered.label]} (اطمینان ${Math.round(
      powered.confidence * 100,
    )}٪، نوع ${powered.kind || "نامشخص"}).`;
    if (news) reasons.push(summary);
    else reasons.unshift(summary);
    for (const flag of powered.riskFlags.slice(0, 3))
      reasons.push(`پرچم خطر موتور: ${flag.message}`);
    if (powered.cargo?.questions.length)
      reasons.push(
        `پرسش‌های دانشنامه کالا: ${powered.cargo.questions.slice(0, 2).join("؛ ")}`,
      );
  }
  const extracted: ExtractedSummary | undefined = engineFields
    ? {
        ...engineFields,
        originText: origin || engineFields.originText,
        destinationText: destination || engineFields.destinationText,
      }
    : fields
      ? {
          origin: fields.origin,
          originText: fields.originText,
          originCountry: fields.originCountry,
          destination: fields.destination,
          destinationText: fields.destinationText,
          destinationCountry: fields.destinationCountry,
          commodity: fields.commodity,
          commodityText: fields.commodityText,
          quantityT: fields.quantityT,
          containers: fields.containers,
          mode: fields.mode,
          incoterm: fields.incoterm,
          hsCode: fields.hsCode,
          phones: fields.phones,
          international: fields.international,
          internationalReason: fields.internationalReason,
          issuerName: fields.issuerName,
        }
      : undefined;
  return {
    origin,
    destination,
    product,
    weight,
    vehicle,
    phone,
    status,
    reasons,
    scope,
    expires,
    hardDeadline,
    fingerprint,
    score: ["other", "signal", "closed"].includes(status) ? 0 : score,
    klass: tenderFreight
      ? "DEMAND_SHIPPER"
      : (engineDriven?.label ?? rules?.klass ?? undefined),
    classConfidence: tenderFreight
      ? 1
      : (engineDriven?.confidence ?? rules?.confidence ?? undefined),
    extracted,
    engine: powered ? engineInfo(powered) : undefined,
  };
}

export function consolidate(
  rows: RecordItem[],
  sources: Source[],
  now: number,
): Freight[] {
  const names = new Map(sources.map((source) => [source.id, source.name]));
  const groups = new Map<string, Freight>();
  const result: Freight[] = [];
  for (const row of [...rows].sort(
    (first, second) => first.published - second.published,
  )) {
    const base = row.analysis;
    const refined = base
      ? refineRoute(row.text || "", base.origin || "", base.destination || "")
      : null;
    let info: Analysis | null = base;
    if (
      base &&
      refined &&
      (refined.origin !== (base.origin || "") ||
        refined.destination !== (base.destination || ""))
    )
      info = {
        ...base,
        origin: refined.origin,
        destination: refined.destination,
      };
    if (!info) continue;
    if (info.status === "other" && isFreightTender(row.text || "")) {
      info = {
        ...info,
        status: "review",
        klass: "DEMAND_SHIPPER",
        classConfidence: info.classConfidence ?? 1,
        score: Math.max(info.score, 30),
        reasons: [
          "مناقصه یا مزایدهٔ حمل بار تشخیص داده شد.",
          ...info.reasons.filter((reason) => reason !== "آگهی تجاری یا مناقصه"),
        ],
      };
    }
    const key = `${info.status === "signal"}:${info.fingerprint}`;
    const previous = groups.get(key);
    const duplicate =
      previous &&
      row.published - previous.published <
        (info.scope === "international" ? 48 : 24) * hour;
    if (duplicate && !row.saved && !row.verdict) {
      previous.copies++;
      if (
        info.status === "closed" &&
        row.published >= (previous.reviewed || 0)
      ) {
        previous.status = "closed";
        previous.confirmed = false;
        previous.reasons = [
          "در پیام مرتبط، لغو یا تکمیل بار گزارش شده است.",
          ...info.reasons,
        ];
      }
      continue;
    }
    const item: Freight = {
      ...row,
      ...info,
      status: row.verdict || info.status,
      confirmed: row.verdict === "active",
      copies: 1,
      sourceName:
        names.get(row.source) ||
        (row.source === "manual" ? "ثبت دستی" : "فایل تلگرام"),
    };
    if (item.confirmed && row.reviewed && !info.hardDeadline)
      item.expires = row.reviewed + 12 * hour;
    if (
      (item.status === "review" || item.status === "active") &&
      item.expires <= now
    ) {
      item.status = "expired";
      item.confirmed = false;
      item.reasons = ["مهلت پیگیری گذشته است.", ...item.reasons];
    }
    groups.set(key, item);
    result.push(item);
  }
  return result.reverse().filter((item) => !isHiddenFleet(item.vehicle));
}
