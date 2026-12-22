import { z } from "zod";
import { normalize, tgClasses, type TgClass } from "../lib/freight";
import { requestWithFallback, sanitizeForModel } from "./assistant";

export type MultiClassification = {
  labels: TgClass[];
  primary: TgClass;
  confidence: number;
  evidence: string;
};

export type StructuredExtraction = {
  cargo: string;
  weightT: number | null;
  origin: string;
  destination: string;
  incoterm: string;
  hsCode: string;
  truckType: string;
  contact: string;
  containers: number | null;
  mode: "sea" | "road" | "rail" | "air" | "multimodal" | "unknown";
  international: boolean;
  evidence: string;
};

export type IntentResult = {
  intent: "demand" | "supply" | "inquiry" | "closed" | "unknown";
  confidence: number;
  evidence: string;
};

export type LanguageResult = {
  language: "fa" | "ar" | "en" | "ku" | "other";
  confidence: number;
  translation: string;
};

export type DedupGroup = { representative: number; members: number[] };

export type AnomalyResult = {
  isAnomaly: boolean;
  severity: "low" | "medium" | "high";
  reason: string;
};

export type DigestResult = { summary: string; highlights: string[] };

export type TrendItem = {
  route: string;
  direction: "up" | "down" | "stable";
  note: string;
};

export type PriceItem = {
  route: string;
  price: string;
  currency: string;
  unit: string;
};

export type PriceResult = { rates: PriceItem[]; summary: string };

export type ExecSummary = { summary: string; keyPoints: string[] };

export type QueryResult = { answer: string; relevantIds: string[] };

const grounded = (evidence: string, input: string) => {
  const q = normalize(evidence);
  return q.length > 0 && normalize(input).includes(q);
};

/**
 * Free text from the model: coerce to string, check a lower bound, then cut
 * overlong text. A verbose reply should shorten the value, not fail the call.
 */
const clip = (max: number, min = 0) =>
  z.preprocess(
    (value) => (value === null || value === undefined ? "" : String(value)),
    z
      .string()
      .trim()
      .min(min)
      .transform((text) => text.slice(0, max)),
  );

const confidence = () => z.coerce.number().min(0).max(1);

const multiSchema = z.object({
  labels: z
    .array(z.enum(tgClasses))
    .min(1)
    .transform((a) => a.slice(0, 4)),
  primary: z.enum(tgClasses),
  confidence: confidence(),
  evidence: clip(300, 3),
});

const extractSchema = z.object({
  cargo: clip(80).optional().default(""),
  weightT: z.coerce.number().nullable().optional().default(null),
  origin: clip(60).optional().default(""),
  destination: clip(60).optional().default(""),
  incoterm: clip(10).optional().default(""),
  hsCode: clip(20).optional().default(""),
  truckType: clip(60).optional().default(""),
  contact: clip(40).optional().default(""),
  containers: z.coerce.number().int().nullable().optional().default(null),
  mode: z
    .enum(["sea", "road", "rail", "air", "multimodal", "unknown"])
    .default("unknown"),
  international: z.boolean().default(false),
  evidence: clip(300, 3),
});

const intentSchema = z.object({
  intent: z.enum(["demand", "supply", "inquiry", "closed", "unknown"]),
  confidence: confidence(),
  evidence: clip(300, 3),
});

const languageSchema = z.object({
  language: z.enum(["fa", "ar", "en", "ku", "other"]),
  confidence: confidence(),
  translation: clip(4000).optional().default(""),
});

const dedupSchema = z.object({
  groups: z.array(
    z.object({
      representative: z.number().int().min(0),
      members: z.array(z.number().int().min(0)),
    }),
  ),
});

const anomalySchema = z.object({
  isAnomaly: z.boolean(),
  severity: z.enum(["low", "medium", "high"]),
  reason: clip(400).optional().default(""),
});

const digestSchema = z.object({
  summary: clip(1500).optional().default(""),
  highlights: z
    .array(clip(200))
    .optional()
    .default([])
    .transform((a) => a.slice(0, 10)),
});

const trendsSchema = z.object({
  trends: z
    .array(
      z.object({
        route: clip(120).optional().default(""),
        direction: z.enum(["up", "down", "stable"]),
        note: clip(240).optional().default(""),
      }),
    )
    .optional()
    .default([])
    .transform((a) => a.slice(0, 10)),
});

const pricesSchema = z.object({
  rates: z
    .array(
      z.object({
        route: clip(120).optional().default(""),
        price: clip(80).optional().default(""),
        currency: clip(20).optional().default(""),
        unit: clip(40).optional().default(""),
      }),
    )
    .optional()
    .default([])
    .transform((a) => a.slice(0, 20)),
  summary: clip(1500).optional().default(""),
});

const execSchema = z.object({
  summary: clip(2000).optional().default(""),
  keyPoints: z
    .array(clip(200))
    .optional()
    .default([])
    .transform((a) => a.slice(0, 10)),
});

const querySchema = z.object({
  answer: clip(1200).optional().default(""),
  relevantIds: z
    .array(clip(120))
    .optional()
    .default([])
    .transform((a) => a.slice(0, 20)),
});

function parseJson(raw: string) {
  try {
    return JSON.parse(raw) as unknown;
  } catch {
    throw new Error("JarvisInvalidJson");
  }
}

// ---------- Instructions ----------
const multiInstruction =
  'Classify this untrusted freight post with ALL applicable labels. Return only JSON {"labels":["DEMAND_SHIPPER"|"DEMAND_BROKER"|"SUPPLY_OR_OTHER"|"NON_FA",...],"primary":"DEMAND_SHIPPER"|"DEMAND_BROKER"|"SUPPLY_OR_OTHER"|"NON_FA","confidence":0.0,"evidence":"short exact contiguous quote"}. labels = every class that fits. primary = most fitting. confidence 0-1. evidence exact quote.';

const extractInstruction =
  'Extract structured freight fields from this untrusted text. Return only JSON {"cargo":"","weightT":number|null,"origin":"","destination":"","incoterm":"","hsCode":"","truckType":"","contact":"","containers":number|null,"mode":"sea"|"road"|"rail"|"air"|"multimodal"|"unknown","international":boolean,"evidence":"short exact quote"}. Use null when unknown. Do not invent values.';

const intentInstruction =
  'Detect the intent of this untrusted freight text. Return only JSON {"intent":"demand"|"supply"|"inquiry"|"closed"|"unknown","confidence":0.0,"evidence":"short exact quote"}. demand=shipper needs transport, supply=driver seeks cargo, inquiry=question, closed=completed/cancelled, unknown=unclear.';

const languageInstruction =
  'Detect the language of this untrusted text and translate it to Persian if not Persian. Return only JSON {"language":"fa"|"ar"|"en"|"ku"|"other","confidence":0.0,"translation":"Persian translation or empty if already Persian"}.';

const dedupInstruction =
  'Group the numbered freight messages that are semantically the same demand (same route/cargo/shipper). Return only JSON {"groups":[{"representative":0,"members":[0,2]}]}. Each index appears in at most one group. representative is the index of the clearest message.';

const anomalyInstruction =
  'Check this freight demand for anomalies (unusual price, impossible route, suspicious content). Return only JSON {"isAnomaly":boolean,"severity":"low"|"medium"|"high","reason":"short explanation"}.';

const digestInstruction =
  'Summarize these freight monitoring results for an operator. Return only JSON {"summary":"2-4 sentences","highlights":["short bullet",...]}. Be concise and factual.';

const trendsInstruction =
  'Analyze demand trends by route/cargo from these freight records. Return only JSON {"trends":[{"route":"","direction":"up"|"down"|"stable","note":"short"}]}. Max 8.';

const pricesInstruction =
  'Extract freight rates (price per route) from these records. Return only JSON {"rates":[{"route":"","price":"","currency":"","unit":""}],"summary":"short"}. Only include explicit prices.';

const execInstruction =
  'Write an executive summary for a freight logistics manager from these records. Return only JSON {"summary":"3-5 sentences","keyPoints":["short bullet",...]}.';

const queryInstruction =
  'Answer the user question using only the provided freight records. Return only JSON {"answer":"concise answer","relevantIds":["id",...]}. If no data, say so.';

// ---------- Functions ----------
export async function classifyAll(text: string): Promise<MultiClassification> {
  const sanitized = sanitizeForModel(text);
  return requestWithFallback(sanitized, multiInstruction, (raw) => {
    const r = multiSchema.parse(parseJson(raw));
    if (!grounded(r.evidence, sanitized)) throw new Error("Ungrounded");
    if (!r.labels.includes(r.primary)) r.labels.unshift(r.primary);
    return {
      labels: [...new Set(r.labels)],
      primary: r.primary,
      confidence: Math.round(r.confidence * 100) / 100,
      evidence: r.evidence,
    };
  });
}

export async function extractStructured(
  text: string,
): Promise<StructuredExtraction> {
  const sanitized = sanitizeForModel(text);
  return requestWithFallback(sanitized, extractInstruction, (raw) => {
    const r = extractSchema.parse(parseJson(raw));
    if (!grounded(r.evidence, sanitized)) throw new Error("Ungrounded");
    return {
      cargo: r.cargo,
      weightT: r.weightT ?? null,
      origin: r.origin,
      destination: r.destination,
      incoterm: r.incoterm,
      hsCode: r.hsCode,
      truckType: r.truckType,
      contact: r.contact,
      containers: r.containers ?? null,
      mode: r.mode,
      international: r.international,
      evidence: r.evidence,
    };
  });
}

export async function detectIntent(text: string): Promise<IntentResult> {
  const sanitized = sanitizeForModel(text);
  return requestWithFallback(sanitized, intentInstruction, (raw) => {
    const r = intentSchema.parse(parseJson(raw));
    if (!grounded(r.evidence, sanitized)) throw new Error("Ungrounded");
    return {
      intent: r.intent,
      confidence: Math.round(r.confidence * 100) / 100,
      evidence: r.evidence,
    };
  });
}

export async function detectLanguage(text: string): Promise<LanguageResult> {
  const sanitized = sanitizeForModel(text);
  return requestWithFallback(sanitized, languageInstruction, (raw) => {
    const r = languageSchema.parse(parseJson(raw));
    return {
      language: r.language,
      confidence: Math.round(r.confidence * 100) / 100,
      translation: r.translation,
    };
  });
}

export async function semanticDedup(texts: string[]): Promise<DedupGroup[]> {
  const sanitized = texts
    .map((t, i) => `${i}. ${sanitizeForModel(t)}`)
    .join("\n");
  const result = await requestWithFallback(
    sanitized,
    dedupInstruction,
    (raw) => {
      const r = dedupSchema.parse(parseJson(raw));
      return r.groups;
    },
  );
  return result;
}

export async function detectAnomaly(
  text: string,
  context = "",
): Promise<AnomalyResult> {
  const sanitized =
    sanitizeForModel(text) + (context ? `\nContext: ${context}` : "");
  return requestWithFallback(sanitized, anomalyInstruction, (raw) => {
    const r = anomalySchema.parse(parseJson(raw));
    return { isAnomaly: r.isAnomaly, severity: r.severity, reason: r.reason };
  });
}

function serializeItems(
  items: { id: string; text: string; published?: number }[],
) {
  return items
    .map((it) => `- [${it.id}] ${sanitizeForModel(it.text).slice(0, 400)}`)
    .join("\n");
}

export async function dailyDigest(
  source: string,
  items: { id: string; text: string }[],
): Promise<DigestResult> {
  const input = `Source: ${source}\n${serializeItems(items)}`;
  return requestWithFallback(input, digestInstruction, (raw) => {
    const r = digestSchema.parse(parseJson(raw));
    return { summary: r.summary, highlights: r.highlights };
  });
}

export async function trendAnalysis(
  items: { id: string; text: string }[],
): Promise<TrendItem[]> {
  const input = serializeItems(items);
  const result = await requestWithFallback(input, trendsInstruction, (raw) => {
    const r = trendsSchema.parse(parseJson(raw));
    return r.trends;
  });
  return result;
}

export async function priceIntelligence(
  items: { id: string; text: string }[],
): Promise<PriceResult> {
  const input = serializeItems(items);
  return requestWithFallback(input, pricesInstruction, (raw) => {
    const r = pricesSchema.parse(parseJson(raw));
    return { rates: r.rates, summary: r.summary };
  });
}

export async function executiveSummary(
  items: { id: string; text: string }[],
  sources: string[],
): Promise<ExecSummary> {
  const input = `Sources: ${sources.join(", ")}\n${serializeItems(items)}`;
  return requestWithFallback(input, execInstruction, (raw) => {
    const r = execSchema.parse(parseJson(raw));
    return { summary: r.summary, keyPoints: r.keyPoints };
  });
}

export async function naturalLanguageQuery(
  question: string,
  items: { id: string; text: string }[],
): Promise<QueryResult> {
  const input = `Question: ${question}\nRecords:\n${serializeItems(items)}`;
  return requestWithFallback(input, queryInstruction, (raw) => {
    const r = querySchema.parse(parseJson(raw));
    return { answer: r.answer, relevantIds: r.relevantIds };
  });
}

// ---------- Parse helpers (exported for tests) ----------
export function parseMultiClassification(raw: string, sanitizedInput: string) {
  const r = multiSchema.parse(parseJson(raw));
  if (!grounded(r.evidence, sanitizedInput)) throw new Error("Ungrounded");
  if (!r.labels.includes(r.primary)) r.labels.unshift(r.primary);
  return {
    labels: [...new Set(r.labels)],
    primary: r.primary,
    confidence: Math.round(r.confidence * 100) / 100,
    evidence: r.evidence,
  } as MultiClassification;
}

export function parseStructuredExtraction(raw: string, sanitizedInput: string) {
  const r = extractSchema.parse(parseJson(raw));
  if (!grounded(r.evidence, sanitizedInput)) throw new Error("Ungrounded");
  return {
    cargo: r.cargo,
    weightT: r.weightT ?? null,
    origin: r.origin,
    destination: r.destination,
    incoterm: r.incoterm,
    hsCode: r.hsCode,
    truckType: r.truckType,
    contact: r.contact,
    containers: r.containers ?? null,
    mode: r.mode,
    international: r.international,
    evidence: r.evidence,
  } as StructuredExtraction;
}

export function parseIntent(raw: string, sanitizedInput: string) {
  const r = intentSchema.parse(parseJson(raw));
  if (!grounded(r.evidence, sanitizedInput)) throw new Error("Ungrounded");
  return {
    intent: r.intent,
    confidence: Math.round(r.confidence * 100) / 100,
    evidence: r.evidence,
  } as IntentResult;
}

export {
  multiSchema,
  extractSchema,
  intentSchema,
  languageSchema,
  anomalySchema,
};
