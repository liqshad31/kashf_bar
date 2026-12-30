import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  checkDatabricks,
  classifyTelegram,
  databricksInfo,
  jarvisErrorMessage,
  jarvisInfo,
  parseAiClassification,
  resetAssistantState,
  sanitizeForModel,
} from "./assistant";

const realFetch = globalThis.fetch;

const providerEnvNames = [
  "JARVIS_API_KEY",
  "JARVIS_KEY_1",
  "JARVIS_KEY_2",
  "JARVIS_KEY_3",
  "MIXROUTE_API_KEY",
  "ASARI_API_KEY",
  "NOVITA_API_KEY",
  "NVIDIA_API_KEY",
  "MORPH_API_KEY",
  "INCEPTION_API_KEY",
  "FREEAI_API_KEY",
  "BLUESMINDS_API_KEY",
  "BASETEN_API_KEY",
  "BASETEN_MODEL_ID",
  "BASETEN_API_URL",
  "DATABRICKS_API_KEY",
  "DATABRICKS_HOST",
  "DATABRICKS_WORKSPACE_URL",
  "DATABRICKS_MODELS",
  "DATABRICKS_MODEL",
];

function clearEnv() {
  for (const envName of providerEnvNames) {
    delete process.env[envName];
    delete process.env[`${envName}_1`];
    delete process.env[`${envName}_2`];
    delete process.env[`${envName}_3`];
  }
}

const text = sanitizeForModel(
  "بار آهن از اصفهان به تهران، تریلی کفی 25 تن. تماس ۰۹۱۲۳۴۵۶۷۸۹",
);

describe("موتور هوش مصنوعی classification output validation", () => {
  beforeEach(() => {
    clearEnv();
    resetAssistantState();
  });

  afterEach(() => {
    globalThis.fetch = realFetch;
    clearEnv();
    resetAssistantState();
  });

  it("accepts a valid class with a grounded quote", () => {
    const result = parseAiClassification(
      JSON.stringify({
        klass: "DEMAND_SHIPPER",
        confidence: 0.86,
        evidence: "بار آهن از اصفهان به تهران",
      }),
      text,
    );
    expect(result).toEqual({
      klass: "DEMAND_SHIPPER",
      confidence: 0.86,
      evidence: "بار آهن از اصفهان به تهران",
    });
  });

  it("redacts contact details before sending text to the model", () => {
    expect(text).toContain("[شماره]");
    expect(text).not.toContain("۰۹۱۲۳۴۵۶۷۸۹");
  });

  it("rejects unknown classes and out-of-range confidence", () => {
    expect(() =>
      parseAiClassification(
        JSON.stringify({
          klass: "DEMAND",
          confidence: 0.9,
          evidence: "بار آهن",
        }),
        text,
      ),
    ).toThrow();
    expect(() =>
      parseAiClassification(
        JSON.stringify({
          klass: "SUPPLY_OR_OTHER",
          confidence: 86,
          evidence: "بار آهن",
        }),
        text,
      ),
    ).toThrow();
  });

  it("uses gpt-6-astra as the default model", () => {
    expect(jarvisInfo().models).toEqual(["gpt-6-astra"]);
  });

  it("explains common موتور هوش مصنوعی failures in Persian", () => {
    expect(jarvisErrorMessage(new Error("MissingJarvisKey"))).toContain(
      "ثبت نشده",
    );
    expect(jarvisErrorMessage(new Error("JarvisHttp:401"))).toContain("401");
    expect(jarvisErrorMessage(new Error("JarvisHttp:429"))).toContain("429");
    const timeout = new Error("aborted");
    timeout.name = "TimeoutError";
    expect(jarvisErrorMessage(timeout)).toContain("زمان");
  });

  it("rejects ungrounded evidence and invalid JSON", () => {
    expect(() =>
      parseAiClassification(
        JSON.stringify({
          klass: "DEMAND_SHIPPER",
          confidence: 0.8,
          evidence: "بار مس از شیراز",
        }),
        text,
      ),
    ).toThrow();
    expect(() => parseAiClassification("not json", text)).toThrow();
  });

  it("explains a paused AI service as maintenance", async () => {
    process.env.JARVIS_API_KEY = "test-key";
    globalThis.fetch = vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            error: { type: "service_paused", code: "service_paused" },
          }),
          { status: 503, headers: { "Content-Type": "application/json" } },
        ),
    ) as unknown as typeof fetch;

    await expect(classifyTelegram(text)).rejects.toThrow("JarvisPaused");
    expect(jarvisErrorMessage(new Error("JarvisPaused"))).toContain("تعمیر");
  });

  it("uses the fallback service when the main service is paused", async () => {
    process.env.JARVIS_API_KEY = "test-key";
    process.env.BASETEN_API_KEY = "test-fallback-key";
    process.env.BASETEN_MODEL_ID = "test/model";
    process.env.BASETEN_API_URL = "https://fallback.test/v1";
    const urls: string[] = [];
    globalThis.fetch = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        urls.push(url);
        if (url.includes("jarvisai.to"))
          return new Response(
            JSON.stringify({ error: { type: "service_paused" } }),
            { status: 503 },
          );
        if (url === "https://fallback.test/v1/chat/completions") {
          const body = JSON.parse(String(init?.body)) as {
            model: string;
            messages: { role: string; content: string }[];
          };
          expect(body.model).toBe("test/model");
          expect(body.messages[0].role).toBe("system");
          return new Response(
            JSON.stringify({
              choices: [
                {
                  message: {
                    content: JSON.stringify({
                      klass: "DEMAND_SHIPPER",
                      confidence: 0.9,
                      evidence: "بار آهن از اصفهان به تهران",
                    }),
                  },
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        throw new Error(`Unexpected fetch: ${url}`);
      },
    ) as unknown as typeof fetch;

    const first = await classifyTelegram(
      "بار آهن از اصفهان به تهران، تریلی کفی ۲۵ تن",
    );
    expect(first.klass).toBe("DEMAND_SHIPPER");
    expect(urls[0]).toContain("jarvisai.to/v1/responses");
    expect(urls[1]).toBe("https://fallback.test/v1/chat/completions");

    const second = await classifyTelegram(
      "بار آهن از اصفهان به تهران، تریلی کفی ۲۵ تن",
    );
    expect(second.klass).toBe("DEMAND_SHIPPER");
    expect(urls.slice(2)).toEqual([
      "https://fallback.test/v1/chat/completions",
    ]);
  });

  it("uses an OpenAI-compatible provider when it is configured", async () => {
    process.env.MIXROUTE_API_KEY = "test-mixroute-key";
    expect(jarvisInfo().configured).toBe(true);
    const calls: { url: string; model: string; auth: string }[] = [];
    globalThis.fetch = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const body = JSON.parse(String(init?.body)) as { model: string };
        const headers = new Headers(init?.headers);
        calls.push({
          url,
          model: body.model,
          auth: headers.get("Authorization") || "",
        });
        return new Response(
          JSON.stringify({
            choices: [
              {
                message: {
                  content: JSON.stringify({
                    klass: "DEMAND_SHIPPER",
                    confidence: 0.88,
                    evidence: "بار آهن از اصفهان به تهران",
                  }),
                },
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      },
    ) as unknown as typeof fetch;

    const result = await classifyTelegram(
      "بار آهن از اصفهان به تهران، تریلی کفی ۲۵ تن",
    );
    expect(result.klass).toBe("DEMAND_SHIPPER");
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe(
      "https://api.mixroute.ai/v1/chat/completions",
    );
    expect(calls[0].model).toBe("gpt-4.1-mini");
    expect(calls[0].auth).toBe("Bearer test-mixroute-key");
  });

  it("checks the Databricks key and lists the ready serving endpoints", async () => {
    process.env.DATABRICKS_API_KEY = "test-databricks-key";
    process.env.DATABRICKS_HOST = "https://dbc-test.cloud.databricks.com";
    process.env.DATABRICKS_MODELS = "databricks-gpt-test";
    expect(databricksInfo().configured).toBe(true);
    let seenUrl = "";
    let seenAuth = "";
    globalThis.fetch = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        seenUrl = String(input);
        seenAuth = new Headers(init?.headers).get("Authorization") || "";
        return new Response(
          JSON.stringify({
            endpoints: [
              { name: "databricks-gpt-test", state: { ready: "READY" } },
              { name: "databricks-other", state: { ready: "NOT_READY" } },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      },
    ) as unknown as typeof fetch;

    const result = await checkDatabricks();
    expect(result.ok).toBe(true);
    expect(result.readyModels).toEqual(["databricks-gpt-test"]);
    expect(result.models).toEqual(["databricks-gpt-test", "databricks-other"]);
    expect(seenUrl).toBe(
      "https://dbc-test.cloud.databricks.com/api/2.0/serving-endpoints",
    );
    expect(seenAuth).toBe("Bearer test-databricks-key");
    expect(JSON.stringify(result)).not.toContain("test-databricks-key");
  });

  it("requires both the Databricks key and workspace host", () => {
    process.env.DATABRICKS_API_KEY = "test-databricks-key";
    expect(jarvisInfo().configured).toBe(false);
    expect(databricksInfo().hostConfigured).toBe(false);
    expect(databricksInfo().models).toEqual([
      "databricks-claude-sonnet-4-5",
      "databricks-gpt-oss-120b",
      "databricks-meta-llama-3-3-70b-instruct",
    ]);
  });

  it("sends AI requests to the Databricks chat endpoint when configured", async () => {
    process.env.DATABRICKS_API_KEY = "test-databricks-key";
    process.env.DATABRICKS_HOST = "dbc-test.cloud.databricks.com";
    process.env.DATABRICKS_MODELS = "databricks-gpt-test";
    const calls: { url: string; model: string }[] = [];
    globalThis.fetch = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const body = JSON.parse(String(init?.body)) as { model: string };
        calls.push({ url, model: body.model });
        return new Response(
          JSON.stringify({
            choices: [
              {
                message: {
                  content: JSON.stringify({
                    klass: "DEMAND_SHIPPER",
                    confidence: 0.9,
                    evidence: "بار آهن از اصفهان به تهران",
                  }),
                },
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      },
    ) as unknown as typeof fetch;

    const result = await classifyTelegram(
      "بار آهن از اصفهان به تهران، تریلی کفی ۲۵ تن",
    );
    expect(result.klass).toBe("DEMAND_SHIPPER");
    expect(calls[0].url).toBe(
      "https://dbc-test.cloud.databricks.com/serving-endpoints/chat/completions",
    );
    expect(calls[0].model).toBe("databricks-gpt-test");
  });

  it("tries the next key when the first key is rejected", async () => {
    process.env.NOVITA_API_KEY = "first-key, second-key";
    const auths: string[] = [];
    globalThis.fetch = vi.fn(
      async (_input: RequestInfo | URL, init?: RequestInit) => {
        const headers = new Headers(init?.headers);
        auths.push(headers.get("Authorization") || "");
        if (auths.length === 1)
          return new Response("unauthorized", { status: 401 });
        return new Response(
          JSON.stringify({
            choices: [
              {
                message: {
                  content: JSON.stringify({
                    klass: "DEMAND_BROKER",
                    confidence: 0.7,
                    evidence: "بار آهن از اصفهان به تهران",
                  }),
                },
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      },
    ) as unknown as typeof fetch;

    const result = await classifyTelegram(
      "بار آهن از اصفهان به تهران، تریلی کفی ۲۵ تن",
    );
    expect(result.klass).toBe("DEMAND_BROKER");
    expect(auths).toEqual(["Bearer first-key", "Bearer second-key"]);
  });
});
