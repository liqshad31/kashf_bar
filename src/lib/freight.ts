export const hour = 3600000;
export const day = 24 * hour;
export const stateLabels = {
  active: "فعال",
  review: "نیاز به بررسی",
  closed: "بسته",
  expired: "منقضی",
  signal: "نشانه بازار",
  other: "غیرتقاضا",
};
export type State = keyof typeof stateLabels;
export type Verdict = "active" | "closed" | "other" | "review" | null;
export const tgClasses = [
  "DEMAND_SHIPPER",
  "DEMAND_BROKER",
  "SUPPLY_OR_OTHER",
  "NON_FA",
] as const;
export type TgClass = (typeof tgClasses)[number];
export const tgClassLabels: Record<TgClass, string> = {
  DEMAND_SHIPPER: "تقاضای صاحب بار",
  DEMAND_BROKER: "تقاضای واسطه",
  SUPPLY_OR_OTHER: "عرضه ناوگان یا سایر",
  NON_FA: "غیرفارسی",
};
export type AiClassification = {
  klass: TgClass;
  confidence: number;
  evidence: string;
};
export function isAmbiguousTelegram(item: { source: string; status: State }) {
  return (
    item.status === "review" &&
    (item.source.startsWith("tg:") || item.source === "file")
  );
}
export type ExtractedSummary = {
  origin: string;
  originText: string;
  originCountry: string;
  destination: string;
  destinationText: string;
  destinationCountry: string;
  commodity: string;
  commodityText: string;
  quantityT: number | null;
  containers: number | null;
  mode: string;
  incoterm: string;
  hsCode: string;
  phones: string[];
  international: boolean;
  internationalReason: string;
  issuerName: string;
};
export type EngineAnalysis = {
  source: string;
  version: string;
  label: TgClass;
  confidence: number;
  kind: string;
  reasons: string[];
  riskFlags: { code: string; message: string }[];
  consistency: number;
  completeness: number;
  value: number;
  pValid: number;
  engineScore: number;
};
export type Analysis = {
  origin: string;
  destination: string;
  scope: "domestic" | "international" | "unknown";
  product: string;
  weight: string;
  vehicle: string;
  phone: string;
  score: number;
  status: State;
  reasons: string[];
  expires: number;
  fingerprint: string;
  hardDeadline: boolean;
  klass?: TgClass;
  classConfidence?: number;
  extracted?: ExtractedSummary;
  engine?: EngineAnalysis;
  aiLabels?: TgClass[];
  aiIntent?: "demand" | "supply" | "inquiry" | "closed" | "unknown";
  aiIntentConfidence?: number;
  aiLanguage?: string;
  aiTranslation?: string;
  aiAnomaly?: {
    isAnomaly: boolean;
    reason: string;
    severity: "low" | "medium" | "high";
  };
  aiEnriched?: boolean;
};
export type Source = {
  id: string;
  name: string;
  enabled: boolean;
  checked: number | null;
  error: string;
  count: number;
  section?: string;
  category?: string;
  groupName?: string;
  language?: string;
  declaredType?: string;
  note?: string;
  subscribers?: number | null;
  hiMark?: number | null;
  loMark?: number | null;
  backfillDone?: boolean;
  posts?: number;
  demand?: number;
  lastPost?: number | null;
  reliability?: number | null;
  spamCount?: number;
  discovered?: boolean;
};
export type RecordItem = {
  id: string;
  source: string;
  text: string;
  url: string;
  published: number;
  analysis: Analysis;
  saved: boolean;
  verdict: Verdict;
  reviewed: number | null;
  note: string;
};
export type Freight = RecordItem &
  Analysis & { copies: number; sourceName: string; confirmed: boolean };
const ORG_HEAD =
  /^(?:شرکت|مجتمع|کارخانه|هلدینگ|گروه صنعتی|سازمان|موسسه|مؤسسه|اداره کل|کارگزاری|پتروشیمی)(?:[\s\u200c]+|$)/u;
const GENERIC_ORG_REST =
  /^(?:(?:حمل(?:\s+و)?\s*نقل|باربری|لجستیک|ترابری|حمل|های?|یا|نیز|و|که|معتبر|دیگر|فرد|مختلف|وابسته|داخلی|خارجی|خصوصی|دولتی|تولیدی|صنعتی|بازرگانی|دریایی|هوایی|کشتیرانی|صنایع|یخ|نان)(?:\s+و|\s+یا)?\s*)+$/u;
const SENTENCE_TAIL =
  /(?:بود|شد|کرد|افزود|گفت|داد|داده|داشت|داشتند|هستند|است|را|که|نیز|یا|فرد|مختلف|وابسته|داخلی|معتبر|های|ها|شده|شوند|می‌کند)[\s!.،؛;:]*$/u;
const DEMAND_CUE =
  /اعلام بار|بار داریم|نیازمند حمل|نیازمند بار|درخواست حمل|استعلام|مناقصه|مزایده/u;
const LOAD_CUE = /بارگیری|تخلیه/u;
const TENDER_CUE =
  /(?<![\p{L}])(?:مناقصه|مزایده)(?![\p{L}])|اسناد\s+مناقصه/u;
const FREIGHT_WORK =
  /(?<![\p{L}])(?:بارگیری|بارگیر|تخلیه|جابجایی|جابه‌جایی|کرایه|ناوگان|بار|حمل|ماشین\s*آلات|ماشین آلات)(?![\p{L}])/u;
const STRONG_FREIGHT =
  /بارگیری|بارگیر|تخلیه|جابجایی|جابه‌جایی|کرایه|ناوگان|ماشین\s*آلات|ماشین آلات|(?<![\p{L}])بار(?![\p{L}])|حمل\s+(?:و\s+نقل|داخلی|بین|ریلی|جاده‌ای|دریایی|هوایی|مواد|بار|کلینکر|نفت|سنگ|سیمان|محصول|کالا|محموله|و\s+دپوسازی)/u;
const PURCHASE_CUE = /(?<![\p{L}])(?:خرید|تامین|تأمین)(?![\p{L}])/u;
const VEHICLE =
  /(?:خاور|نیسان|تریلی|کامیون|وانت|کفی|چادری|یخچالدار|یخچالی|کمپرسی|تانکر|ایسوزو|کشنده)/u;
const HIDDEN_FLEET =
  /(?<![\p{L}])(?:وانت|نیسان|خاور)(?![\p{L}])/u;
const stripMarks = (value: string) =>
  value.replace(/[\p{Extended_Pictographic}\u200d\ufe0f*_]/gu, " ");

/** A real organization name, not a commodity or a sentence fragment. */
function validIssuer(raw: string) {
  const issuer = stripMarks(raw)
    .replace(/[\u200c\u200d]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (issuer.length < 4 || issuer.length > 80) return false;
  if (!ORG_HEAD.test(issuer)) return false;
  const rest = issuer.replace(ORG_HEAD, "").trim();
  if (rest.length < 3) return false;
  if (GENERIC_ORG_REST.test(rest)) return false;
  if (SENTENCE_TAIL.test(rest)) return false;
  return /[\p{L}]{3,}/u.test(rest);
}

/** A tender whose subject is freight work, not a purchase or a service. */
export function isFreightTender(raw: string, tenderSource = false) {
  const text = normalize(raw);
  if (!tenderSource && !TENDER_CUE.test(text)) return false;
  if (!FREIGHT_WORK.test(text)) return false;
  if (PURCHASE_CUE.test(text) && !STRONG_FREIGHT.test(text)) return false;
  return true;
}

/** True for a light fleet (van, Nissan, Khawar) hidden from found loads. */
export function isHiddenFleet(vehicle: string | undefined) {
  return HIDDEN_FLEET.test(normalize(vehicle || ""));
}

/**
 * True only for a real company demand or tender: a freight tender (even with
 * no named route) or a named company load request, not news or a service ad.
 */
export function isCompanyDemand(
  item: Pick<
    Freight,
    "klass" | "extracted" | "text" | "source" | "origin" | "destination"
  >,
) {
  const raw = item.text || "";
  const text = normalize(raw);
  const issuerOk = validIssuer(item.extracted?.issuerName || "");
  const tenderSource = (item.source || "").startsWith("tender:");
  const tenderWord = TENDER_CUE.test(text);
  if (isFreightTender(raw, tenderSource) && (tenderSource || issuerOk))
    return true;
  if (item.klass !== "DEMAND_SHIPPER" && item.klass !== "DEMAND_BROKER")
    return false;
  if (tenderSource) return true;
  if (tenderWord) return false;
  if (!issuerOk) return false;
  if (DEMAND_CUE.test(text) || LOAD_CUE.test(text)) return true;
  return Boolean(
    item.origin && item.destination && raw.length <= 1000 && VEHICLE.test(text),
  );
}
export type Snapshot = {
  sources: Source[];
  items: Freight[];
  now: number;
  truncated?: boolean;
};
export function normalize(input: string) {
  return input
    .toLowerCase()
    .replace(/[۰-۹٠-٩]/g, (digit) => String(digit.charCodeAt(0) & 15))
    .replace(/[يى]/g, "ی")
    .replace(/ك/g, "ک")
    .replace(/[أإآ]/g, "ا")
    .replace(/[\u064b-\u065fـ]/g, "")
    .replace(/[\u200c\u200d_#]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}
export const fa = (number: number) => number.toLocaleString("fa-IR");
export const digits = (value: string) =>
  value.replace(/\d/g, (digit) => "۰۱۲۳۴۵۶۷۸۹"[Number(digit)]);
export function time(value: number, date = false) {
  return new Intl.DateTimeFormat("fa-IR", {
    timeZone: "Asia/Tehran",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    ...(date ? { day: "numeric", month: "long" } : {}),
  }).format(value);
}
export function ago(now: number, date: number) {
  const minutes = Math.floor((now - date) / 60000);
  if (minutes < 1) return "همین حالا";
  if (minutes < 60) return `${fa(minutes)} دقیقه پیش`;
  if (minutes < 1440) return `${fa(Math.floor(minutes / 60))} ساعت پیش`;
  return `${fa(Math.floor(minutes / 1440))} روز پیش`;
}
