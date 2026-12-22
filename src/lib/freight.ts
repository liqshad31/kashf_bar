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
