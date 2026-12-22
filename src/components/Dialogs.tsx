import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  ArrowLeft,
  Bookmark,
  ExternalLink,
  FileUp,
  Sparkles,
  X,
} from "lucide-react";
import {
  day,
  digits,
  fa,
  hour,
  isAmbiguousTelegram,
  stateLabels,
  tgClassLabels,
  time,
  type AiClassification,
  type Freight,
  type Verdict,
} from "../lib/freight";
import { Status } from "./Board";

export function Modal({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = ref.current!;
    element.showModal();
    return () => element.close();
  }, []);
  return (
    <dialog
      className="modal"
      ref={ref}
      onCancel={close}
      onClick={(event) => {
        if (event.target === ref.current) close();
      }}
    >
      <div>
        <div className="panel-heading">
          <h2>{title}</h2>
          <button onClick={close} className="square" aria-label="بستن">
            <X />
          </button>
        </div>
        <div className="modal-content">{children}</div>
      </div>
    </dialog>
  );
}

export async function request<T>(
  body?: object,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(
    "/api/monitor",
    body
      ? {
          method: "POST",
          body: JSON.stringify(body),
          headers: { "Content-Type": "application/json", "X-Kashf": "monitor" },
        }
      : { signal, cache: "no-store" },
  );
  if (!response.headers.get("content-type")?.includes("application/json"))
    throw new Error("پاسخ سرور قابل دریافت نیست. دوباره تلاش کنید.");
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "دریافت اطلاعات ناموفق بود.");
  return data;
}

type Entry = { text: string; published: number };
export function InputForm({
  submit,
  busy,
}: {
  submit: (entries: Entry[], file: boolean) => void;
  busy: boolean;
}) {
  const [fileMode, setFileMode] = useState(false);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [error, setError] = useState("");
  const [text, setText] = useState("");
  const [date, setDate] = useState(() =>
    new Date(Date.now() + 3.5 * hour).toISOString().slice(0, 16),
  );
  async function read(file: File | undefined) {
    setEntries([]);
    setError("");
    if (!file) return;
    if (file.size > 5_000_000 || !file.name.toLowerCase().endsWith(".json")) {
      setError("فایل JSON حداکثر ۵ مگابایت مجاز است.");
      return;
    }
    try {
      const data = JSON.parse(await file.text());
      if (!Array.isArray(data.messages)) throw new Error();
      const list: Entry[] = [];
      for (const item of data.messages) {
        const text = Array.isArray(item.text)
          ? item.text
              .map((part: string | { text: string }) =>
                typeof part === "string" ? part : part.text,
              )
              .join("")
          : item.text;
        const published = item.date_unixtime
          ? Number(item.date_unixtime) * 1000
          : Date.parse(
              /(?:Z|[+-]\d\d:\d\d)$/.test(item.date)
                ? item.date
                : item.date + "+03:30",
            );
        if (
          typeof text === "string" &&
          text.trim() &&
          text.length <= 5000 &&
          published <= Date.now() &&
          published > Date.now() - 31 * day
        )
          list.push({ text, published });
      }
      if (!list.length) throw new Error();
      setEntries(
        list
          .sort((first, second) => second.published - first.published)
          .slice(0, 300),
      );
    } catch {
      setError(
        "پیام متنی معتبر در ۳۱ روز اخیر پیدا نشد. خروجی JSON یک گفتگو را انتخاب کنید.",
      );
    }
  }
  return (
    <form
      className="stack"
      onSubmit={(event) => {
        event.preventDefault();
        const published = Date.parse(date + "+03:30");
        if (
          !fileMode &&
          (!text.trim() ||
            !Number.isFinite(published) ||
            published > Date.now() + 60000 ||
            published < Date.now() - 31 * day)
        ) {
          setError("متن و زمان انتشار معتبر در ۳۱ روز گذشته لازم است.");
          return;
        }
        submit(fileMode ? entries : [{ text, published }], fileMode);
      }}
    >
      <div className="tabs">
        {["متن پیام", "فایل تلگرام"].map((label, index) => (
          <button
            key={label}
            type="button"
            className={fileMode === !!index ? "chosen" : ""}
            onClick={() => {
              setFileMode(!!index);
              setError("");
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {fileMode ? (
        <>
          <label className="upload">
            <FileUp />
            خروجی یک گفتگو در Telegram Desktop
            <input
              required
              type="file"
              accept=".json"
              onChange={(event) => read(event.target.files?.[0])}
            />
          </label>
          <p>
            حداکثر ۳۰۰ پیام متنی آخر در ۳۱ روز گذشته؛ زمان‌های بدون منطقه بر
            اساس تهران هستند.
          </p>
          {!!entries.length && (
            <strong>{fa(entries.length)} پیام آمادهٔ بررسی است.</strong>
          )}
          <label className="check">
            <input type="checkbox" required />
            مجوز پردازش و ذخیرهٔ این پیام‌ها را دارم.
          </label>
        </>
      ) : (
        <>
          <label>
            متن درخواست یا آگهی
            <textarea
              maxLength={5000}
              required
              rows={6}
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder="مثال: فردا از تهران به اصفهان، ۲۴ تن میلگرد، تریلی کفی نیاز داریم."
            />
          </label>
          <label>
            زمان انتشار به وقت تهران (میلادی)
            <input
              dir="ltr"
              type="datetime-local"
              value={date}
              required
              onChange={(event) => setDate(event.target.value)}
            />
          </label>
        </>
      )}
      {error && <p role="alert">{error}</p>}
      <button
        className="primary"
        disabled={busy || (fileMode && !entries.length)}
      >
        {busy ? "در حال پردازش…" : "تحلیل و ثبت"}
      </button>
    </form>
  );
}

type DetailsProps = {
  item: Freight;
  sample: boolean;
  save: () => void;
  review: (verdict: Verdict, note: string) => void;
  busy: boolean;
};
type History = { at: number; action: string; detail: string };
export function Details({ item, sample, save, review, busy }: DetailsProps) {
  const [note, setNote] = useState(item.note);
  const [verdict, setVerdict] = useState<Verdict>(item.verdict);
  const [history, setHistory] = useState<History[]>([]);
  const [opinion, setOpinion] = useState("");
  const [consent, setConsent] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [classification, setClassification] = useState<AiClassification | null>(
    () => {
      if (typeof window === "undefined") return null;
      try {
        const raw = window.localStorage.getItem("kashf.classifications.v1");
        if (raw) {
          const map = JSON.parse(raw) as Record<string, AiClassification>;
          if (map && map[item.id]) return map[item.id];
        }
      } catch {}
      return null;
    },
  );
  const [classifyError, setClassifyError] = useState("");
  const [classifyConsent, setClassifyConsent] = useState(false);
  const [classifying, setClassifying] = useState(false);
  const [enrichConsent, setEnrichConsent] = useState(false);
  const [enriching, setEnriching] = useState(false);
  const [enrichError, setEnrichError] = useState("");
  const [aiData, setAiData] = useState<{
    labels?: string[];
    intent?: string;
    intentConfidence?: number;
    language?: string;
    translation?: string;
    anomaly?: { isAnomaly: boolean; reason: string; severity: string };
  } | null>(
    item.aiEnriched
      ? {
          labels: item.aiLabels,
          intent: item.aiIntent,
          intentConfidence: item.aiIntentConfidence,
          language: item.aiLanguage,
          translation: item.aiTranslation,
          anomaly: item.aiAnomaly,
        }
      : null,
  );
  useEffect(() => {
    if (!sample)
      request<History[]>({ action: "history", id: item.id })
        .then(setHistory)
        .catch(() =>
          setHistory([
            { at: Date.now(), action: "خطا در دریافت تاریخچه", detail: "" },
          ]),
        );
  }, [item.id, sample]);
  async function consult() {
    setWaiting(true);
    try {
      const result = await request<{
        kind: "demand" | "supply" | "unknown" | "closed";
        evidence: string;
      }>({ action: "opinion", id: item.id, permission: consent });
      setOpinion(
        `${{ demand: "درخواست حمل", supply: "عرضه ناوگان", unknown: "نامشخص", closed: "بسته" }[result.kind]}؛ شاهد: «${result.evidence}»`,
      );
    } catch (error) {
      setOpinion((error as Error).message);
    } finally {
      setWaiting(false);
    }
  }
  async function classify() {
    setClassifying(true);
    setClassifyError("");
    try {
      const result = await request<AiClassification>({
        action: "classify",
        id: item.id,
        permission: classifyConsent,
      });
      setClassification(result);
      try {
        const raw = window.localStorage.getItem("kashf.classifications.v1");
        const map = raw
          ? (JSON.parse(raw) as Record<string, AiClassification>)
          : {};
        map[item.id] = result;
        window.localStorage.setItem(
          "kashf.classifications.v1",
          JSON.stringify(map),
        );
      } catch {}
    } catch (error) {
      setClassifyError((error as Error).message);
    } finally {
      setClassifying(false);
    }
  }
  async function enrich() {
    setEnriching(true);
    setEnrichError("");
    try {
      const result = await request<{
        labels: string[];
        intent: string;
        intentConfidence: number;
        language: string;
        translation: string;
        anomaly: { isAnomaly: boolean; reason: string; severity: string };
      }>({ action: "ai-enrich", id: item.id, permission: enrichConsent });
      setAiData(result);
    } catch (error) {
      setEnrichError((error as Error).message);
    } finally {
      setEnriching(false);
    }
  }
  const ambiguousTelegram = !sample && isAmbiguousTelegram(item);
  return (
    <div className="stack detail">
      <div className="detail-top">
        <h2>
          {item.origin || "نامشخص"}
          <ArrowLeft />
          {item.destination || "نامشخص"}
        </h2>
        <Status item={item} />
        <button className="bare" onClick={save} aria-label="نشان کردن">
          <Bookmark fill={item.saved ? "currentColor" : "none"} />
        </button>
      </div>
      {sample && (
        <p className="notice">
          این بار نمونه است. تغییرات آن فقط در این نمایش اعمال می‌شود.
        </p>
      )}
      <dl>
        {[
          ["نوع بار", item.product],
          ["وزن", digits(item.weight)],
          ["ناوگان", item.vehicle],
          ["انتشار", time(item.published, true)],
          ["پایان اعتبار", time(item.expires, true)],
          ["امتیاز قواعد", `${fa(item.score)} از ۱۰۰`],
        ].map(([term, value]) => (
          <div key={term}>
            <dt>{term}</dt>
            <dd>{value || "نامشخص"}</dd>
          </div>
        ))}
      </dl>
      {(item.klass || item.extracted) && (
        <div>
          <h3>دسته‌بندی و استخراج قواعد کشف‌بار</h3>
          <div className={ambiguousTelegram ? "classify-compare" : ""}>
            <dl className="rule-class">
              <div>
                <dt>دستهٔ قواعد فعلی</dt>
                <dd>{item.klass ? tgClassLabels[item.klass] : "نامشخص"}</dd>
              </div>
              <div>
                <dt>اطمینان قواعد</dt>
                <dd>
                  {item.classConfidence != null
                    ? `${fa(Math.round(item.classConfidence * 100))}٪`
                    : "—"}
                </dd>
              </div>
            </dl>
            {ambiguousTelegram && (
              <div className="ai-card">
                <h4>دسته‌بندی موتور هوش مصنوعی</h4>
                {classification ? (
                  <>
                    <dl>
                      <div>
                        <dt>دستهٔ پیشنهادی</dt>
                        <dd>{tgClassLabels[classification.klass]}</dd>
                      </div>
                      <div>
                        <dt>اطمینان هوش مصنوعی</dt>
                        <dd>
                          {fa(Math.round(classification.confidence * 100))}٪
                        </dd>
                      </div>
                    </dl>
                    <p
                      className={
                        classification.klass === item.klass ? "agree" : "differ"
                      }
                    >
                      {classification.klass === item.klass
                        ? "هم‌راستا با قواعد فعلی"
                        : "متفاوت با قواعد فعلی"}
                    </p>
                    <p className="ai-evidence" dir="auto">
                      شاهد از متن: «{classification.evidence}»
                    </p>
                  </>
                ) : (
                  <p>
                    هنوز اجرا نشده است. نسخهٔ پالایش‌شده فقط با درخواست شما
                    فرستاده می‌شود.
                  </p>
                )}
                <label className="check">
                  <input
                    type="checkbox"
                    checked={classifyConsent}
                    onChange={(event) =>
                      setClassifyConsent(event.target.checked)
                    }
                  />
                  اجازهٔ ارسال نسخهٔ پالایش‌شدهٔ این پیام تلگرام به موتور هوش
                  مصنوعی را دارم.
                </label>
                <button
                  className="outline"
                  disabled={!classifyConsent || classifying}
                  onClick={classify}
                >
                  <Sparkles />
                  {classifying
                    ? "در حال دسته‌بندی…"
                    : "دسته‌بندی با موتور هوش مصنوعی"}
                </button>
                {classifyError && <p role="alert">{classifyError}</p>}
              </div>
            )}
          </div>
          <dl className="extracted-fields">
            {[
              ["کالای استخراج‌شده", item.extracted?.commodityText || "—"],
              [
                "وزن استخراج‌شده",
                item.extracted?.quantityT != null
                  ? `${digits(String(item.extracted.quantityT))} تن`
                  : "—",
              ],
              [
                "روش حمل",
                (
                  {
                    sea: "دریایی",
                    road: "جاده‌ای",
                    rail: "ریلی",
                    air: "هوایی",
                    multimodal: "چندوجهی",
                  } as Record<string, string>
                )[item.extracted?.mode || ""] || "—",
              ],
              [
                "اینکوترمز / کد تعرفه",
                [item.extracted?.incoterm, item.extracted?.hsCode]
                  .filter(Boolean)
                  .join(" / ") || "—",
              ],
              [
                "بین‌المللی",
                item.extracted?.international
                  ? `بله${item.extracted.internationalReason ? ` (${item.extracted.internationalReason})` : ""}`
                  : "خیر یا نامشخص",
              ],
            ].map(([term, value]) => (
              <div key={term}>
                <dt>{term}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
      {item.engine && (
        <div>
          <h3>موتور محرک کشف بار</h3>
          <div className="ai-card engine-card">
            <dl>
              <div>
                <dt>دستهٔ موتور</dt>
                <dd>{tgClassLabels[item.engine.label]}</dd>
              </div>
              <div>
                <dt>اطمینان موتور</dt>
                <dd>{fa(Math.round(item.engine.confidence * 100))}٪</dd>
              </div>
              <div>
                <dt>نوع پیام</dt>
                <dd>
                  {{
                    load: "اعلام بار",
                    capacity: "ظرفیت خالی",
                    status: "وضعیت یا اتمام بار",
                    service: "خدمات حمل",
                    noise: "نویز",
                    needs_ocr: "نیاز به OCR",
                    generic: "عمومی",
                  }[item.engine.kind] ||
                    item.engine.kind ||
                    "—"}
                </dd>
              </div>
              <div>
                <dt>امتیاز موتور</dt>
                <dd>{fa(Math.round(item.engine.engineScore * 100))} از ۱۰۰</dd>
              </div>
              <div>
                <dt>یکپارچگی فیلدها</dt>
                <dd>{fa(Math.round(item.engine.consistency * 100))}٪</dd>
              </div>
              <div>
                <dt>کامل بودن</dt>
                <dd>{fa(Math.round(item.engine.completeness * 100))}٪</dd>
              </div>
              <div>
                <dt>پرچم خطر</dt>
                <dd>
                  {item.engine.riskFlags.length
                    ? item.engine.riskFlags
                        .map((flag) => flag.message)
                        .join("، ")
                    : "ندارد"}
                </dd>
              </div>
              <div>
                <dt>نسخهٔ موتور</dt>
                <dd dir="ltr">{item.engine.version}</dd>
              </div>
            </dl>
            {item.engine.reasons.length > 0 && (
              <p className="ai-evidence">
                دلیل موتور: {item.engine.reasons.slice(0, 4).join("؛ ")}
              </p>
            )}
          </div>
        </div>
      )}
      <div>
        <h3>غنی‌سازی هوش مصنوعی</h3>
        {aiData ? (
          <dl className="extracted-fields">
            <div>
              <dt>برچسب‌ها</dt>
              <dd>{aiData.labels?.join("، ") || "—"}</dd>
            </div>
            <div>
              <dt>نیت</dt>
              <dd>
                {aiData.intent || "—"}
                {aiData.intentConfidence != null
                  ? ` (${fa(Math.round(aiData.intentConfidence * 100))}٪)`
                  : ""}
              </dd>
            </div>
            <div>
              <dt>زبان</dt>
              <dd>{aiData.language || "—"}</dd>
            </div>
            {aiData.translation && (
              <div>
                <dt>ترجمه</dt>
                <dd dir="auto">{aiData.translation}</dd>
              </div>
            )}
            <div>
              <dt>ناهنجاری</dt>
              <dd>
                {aiData.anomaly
                  ? aiData.anomaly.isAnomaly
                    ? `${aiData.anomaly.severity}: ${aiData.anomaly.reason}`
                    : "ندارد"
                  : "—"}
              </dd>
            </div>
          </dl>
        ) : (
          <p>هنوز غنی‌سازی نشده است.</p>
        )}
        <label className="check">
          <input
            type="checkbox"
            checked={enrichConsent}
            onChange={(e) => setEnrichConsent(e.target.checked)}
          />
          اجازهٔ ارسال نسخهٔ پالایش‌شدهٔ این پیام به موتور هوش مصنوعی را دارم.
        </label>
        <button
          className="outline"
          disabled={!enrichConsent || enriching || sample}
          onClick={enrich}
        >
          <Sparkles />
          {enriching ? "در حال غنی‌سازی…" : "غنی‌سازی با موتور هوش مصنوعی"}
        </button>
        {enrichError && <p role="alert">{enrichError}</p>}
      </div>
      <div>
        <h3>متن منبع · {item.sourceName}</h3>
        <blockquote dir="auto">{item.text}</blockquote>
        <div className="actions">
          {item.url && (
            <a
              className="text-button"
              href={item.url}
              target="_blank"
              rel="noreferrer"
            >
              مشاهده اصل پیام <ExternalLink />
            </a>
          )}
          {item.phone && (
            <a dir="ltr" className="text-button" href={`tel:${item.phone}`}>
              {item.phone}
            </a>
          )}
        </div>
      </div>
      <div>
        <h3>دلایل تشخیص</h3>
        <ul>
          {item.reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
          {item.copies > 1 && (
            <li>{fa(item.copies)} پیام مرتبط تجمیع شده است.</li>
          )}
        </ul>
        <p>امتیاز قواعد، احتمال قطعی در دسترس بودن بار نیست.</p>
      </div>
      {item.source === "manual" && (
        <details>
          <summary>نظر دوم هوش مصنوعی</summary>
          <label className="check">
            <input
              type="checkbox"
              checked={consent}
              onChange={(event) => setConsent(event.target.checked)}
            />
            این متن از تلگرام نیست و اجازهٔ ارسال نسخهٔ پالایش‌شده به هوش مصنوعی
            را دارم.
          </label>
          <button
            className="outline"
            disabled={!consent || waiting}
            onClick={consult}
          >
            <Sparkles />
            {waiting ? "در حال بررسی…" : "دریافت نظر هوش مصنوعی"}
          </button>
          {opinion && <p>{opinion}</p>}
        </details>
      )}
      <div className="stack review">
        <h3>نتیجهٔ بررسی انسانی</h3>
        <select
          aria-label="تصمیم بررسی‌کننده"
          value={verdict || ""}
          onChange={(event) =>
            setVerdict((event.target.value as Verdict) || null)
          }
        >
          <option value="">تشخیص خودکار</option>
          <option value="active">تماس گرفتم؛ بار فعال است</option>
          <option value="review">نیازمند بررسی</option>
          <option value="closed">بسته یا لغوشده</option>
          <option value="other">تقاضای حمل نیست</option>
        </select>
        <textarea
          rows={2}
          maxLength={500}
          value={note}
          onChange={(event) => setNote(event.target.value)}
          placeholder="یادداشت بررسی…"
        />
        <button
          className="primary"
          onClick={() => review(verdict, note)}
          disabled={busy}
        >
          ثبت نتیجه
        </button>
      </div>
      {!!history.length && (
        <details>
          <summary>سوابق بررسی و ویرایش</summary>
          {history.map((entry, index) => (
            <p key={index}>
              {time(entry.at, true)} ·{" "}
              {stateLabels[entry.action as keyof typeof stateLabels] ||
                (entry.action === "edit"
                  ? "متن قبلی"
                  : entry.action === "reset"
                    ? "بازگشت به قواعد"
                    : entry.action)}{" "}
              — {entry.detail}
            </p>
          ))}
        </details>
      )}
    </div>
  );
}
