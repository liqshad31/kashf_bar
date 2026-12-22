import { afterEach, describe, expect, it, vi } from "vitest";
import {
  buildEntries,
  firecrawlCrawlStatus,
  firecrawlScrape,
  firecrawlSearch,
  platformQueries,
  tavilyExtract,
  tavilySearch,
  webIntelCheck,
  webIntelInfo,
  WebIntelError,
} from "./webintel";

const realFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = realFetch;
  delete process.env.TAVILY_API_KEY;
  delete process.env.FIRECRAWL_API_KEY;
});

function mockFetch(
  handler: (url: string, init?: RequestInit) => Response | Promise<Response>,
) {
  globalThis.fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    return Promise.resolve(handler(url, init));
  }) as unknown as typeof fetch;
}

const jsonResponse = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

describe("webintel", () => {
  it("reports key configuration without exposing keys", () => {
    delete process.env.TAVILY_API_KEY;
    delete process.env.FIRECRAWL_API_KEY;
    const before = webIntelInfo();
    expect(before.tavily.configured).toBe(false);
    expect(before.firecrawl.configured).toBe(false);
    expect(before.queries).toEqual(platformQueries);
    expect(JSON.stringify(before)).not.toMatch(/tvly-|fc-/);

    process.env.TAVILY_API_KEY = "test-tavily-key";
    process.env.FIRECRAWL_API_KEY = "test-firecrawl-key";
    const after = webIntelInfo();
    expect(after.tavily.configured).toBe(true);
    expect(after.firecrawl.configured).toBe(true);
    expect(JSON.stringify(after)).not.toMatch(
      /test-tavily-key|test-firecrawl-key/,
    );
  });

  it("sends a Tavily search request and maps results", async () => {
    process.env.TAVILY_API_KEY = "test-tavily-key";
    let seenUrl = "";
    let seenInit: RequestInit | undefined;
    mockFetch((url, init) => {
      seenUrl = url;
      seenInit = init;
      return jsonResponse({
        results: [
          {
            title: "بارگیری تهران به اصفهان",
            url: "https://example.com/load?utm_source=x#top",
            content: "باربری تهران اصفهان کامیون",
            published_date: "2026-12-18T10:00:00Z",
            score: 0.9,
          },
        ],
      });
    });

    const results = await tavilySearch("بار تهران اصفهان", 5);
    expect(seenUrl).toBe("https://api.tavily.com/search");
    const headers = seenInit?.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer test-tavily-key");
    const body = JSON.parse(String(seenInit?.body));
    expect(body).toMatchObject({
      query: "بار تهران اصفهان",
      max_results: 5,
      search_depth: "basic",
    });
    expect(results).toHaveLength(1);
    expect(results[0].url).toBe("https://example.com/load");
    expect(results[0].provider).toBe("tavily");
    expect(results[0].published).toBe(Date.parse("2026-12-18T10:00:00Z"));
  });

  it("explains a missing key in Persian", async () => {
    await expect(tavilySearch("بار")).rejects.toMatchObject({
      code: "missing_key",
      message: expect.stringContaining("جستجوی وب ۱"),
    });
    await expect(firecrawlSearch("cargo")).rejects.toMatchObject({
      code: "missing_key",
      message: expect.stringContaining("جستجوی وب ۲"),
    });
  });

  it("maps rejected keys to a clear error", async () => {
    process.env.TAVILY_API_KEY = "test-tavily-key";
    mockFetch(() => jsonResponse({ detail: "Unauthorized" }, 401));
    await expect(tavilySearch("بار")).rejects.toMatchObject({
      code: "auth",
      message: expect.stringContaining("رد شد"),
    });
  });

  it("merges Firecrawl web and news search results", async () => {
    process.env.FIRECRAWL_API_KEY = "test-firecrawl-key";
    let seenUrl = "";
    let seenInit: RequestInit | undefined;
    mockFetch((url, init) => {
      seenUrl = url;
      seenInit = init;
      return jsonResponse({
        success: true,
        data: {
          web: [
            {
              title: "Freight load board",
              url: "https://example.com/a",
              description: "cargo listing",
              markdown: "# Freight load board\n\nTruck needed for cargo.",
              metadata: { publishedTime: "2026-12-19T08:00:00Z" },
            },
          ],
          news: [
            {
              title: "Freight load board",
              url: "https://example.com/a",
              snippet: "duplicate",
            },
            {
              title: "Transit news",
              url: "https://example.com/b",
              description: "Road transit",
              markdown: "Transit cargo report",
            },
          ],
        },
      });
    });

    const results = await firecrawlSearch("freight cargo", 4);
    expect(seenUrl).toBe("https://api.firecrawl.dev/v2/search");
    const headers = seenInit?.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer test-firecrawl-key");
    const body = JSON.parse(String(seenInit?.body));
    expect(body.scrapeOptions).toEqual({
      formats: ["markdown"],
      onlyMainContent: true,
    });
    expect(results).toHaveLength(2);
    expect(results[0].content).toContain("Truck needed");
    expect(results[0].published).toBe(Date.parse("2026-12-19T08:00:00Z"));
    expect(results[1].provider).toBe("firecrawl");
  });

  it("scrapes a page and reads crawl status", async () => {
    process.env.FIRECRAWL_API_KEY = "test-firecrawl-key";
    mockFetch((url) => {
      if (url.endsWith("/scrape"))
        return jsonResponse({
          success: true,
          data: {
            markdown: "# بار تهران به شیراز\nباربری و کامیون",
            metadata: {
              title: "بار تهران به شیراز",
              sourceURL: "https://example.com/post",
              publishedTime: "2026-12-18T00:00:00Z",
            },
          },
        });
      if (url.endsWith("/crawl/job-1"))
        return jsonResponse({
          success: true,
          status: "completed",
          total: 2,
          completed: 2,
          data: [
            {
              markdown: "حمل بار با کامیون",
              metadata: { sourceURL: "https://example.com/1", title: "یک" },
            },
          ],
        });
      return jsonResponse({ error: "not found" }, 404);
    });

    const page = await firecrawlScrape("https://example.com/post");
    expect(page.text).toContain("باربری");
    expect(page.provider).toBe("firecrawl");

    const crawl = await firecrawlCrawlStatus("job-1");
    expect(crawl.status).toBe("completed");
    expect(crawl.pages).toHaveLength(1);
    expect(crawl.pages[0].url).toBe("https://example.com/1");
  });

  it("extracts content with Tavily", async () => {
    process.env.TAVILY_API_KEY = "test-tavily-key";
    mockFetch(() =>
      jsonResponse({
        results: [
          {
            url: "https://example.com/page",
            raw_content: "# عنوان\nمتن حمل بار و ترانزیت",
          },
        ],
      }),
    );
    const pages = await tavilyExtract(["https://example.com/page"]);
    expect(pages).toHaveLength(1);
    expect(pages[0].title).toBe("عنوان");
    expect(pages[0].provider).toBe("tavily");
  });

  it("checks both providers and keeps going when one fails", async () => {
    process.env.TAVILY_API_KEY = "test-tavily-key";
    delete process.env.FIRECRAWL_API_KEY;
    mockFetch(() =>
      jsonResponse({
        results: [
          {
            title: "Freight",
            url: "https://example.com/freight",
            content: "freight cargo",
          },
        ],
      }),
    );
    const check = await webIntelCheck();
    expect(check.ok).toBe(false);
    expect(check.results).toHaveLength(2);
    expect(check.results[0].ok).toBe(true);
    expect(check.results[1].ok).toBe(false);
    expect(check.results[1].message).toContain("جستجوی وب ۲");
  });

  it("builds deduplicated, relevant, recent entries for the pipeline", () => {
    const now = Date.parse("2026-12-20T12:00:00Z");
    const built = buildEntries(
      "web:tavily",
      [
        {
          title: "بارگیری تهران به اصفهان",
          url: "https://example.com/a?utm_source=x",
          snippet: "باربری و کامیون",
          published: now - 2 * 86400000,
        },
        {
          title: "بارگیری تهران به اصفهان",
          url: "https://example.com/a",
          snippet: "تکراری",
        },
        {
          title: "کتاب داستان",
          url: "https://example.com/book",
          snippet: "رمان تازه",
        },
        {
          title: "بار قدیمی",
          url: "https://example.com/old",
          snippet: "باربری قدیمی",
          published: now - 40 * 86400000,
        },
        {
          title: "ترانزیت کالا",
          url: "https://example.com/new",
          content: "حمل بار با کامیون از تهران",
          published: null,
        },
      ],
      { now },
    );
    expect(built.entries).toHaveLength(2);
    expect(built.skipped).toBe(3);
    expect(built.entries[0].source).toBe("web:tavily");
    expect(built.entries[0].id.startsWith("web:tavily:")).toBe(true);
    expect(built.entries[0].published).toBe(now - 2 * 86400000);
    expect(built.entries[1].published).toBe(now);
    expect(built.entries[0].text).not.toHaveLength(0);
    expect(built.entries[0].text.length).toBeLessThanOrEqual(6000);
  });

  it("exposes curated platform queries", () => {
    expect(platformQueries.length).toBeGreaterThanOrEqual(8);
    expect(platformQueries.some((query) => query.includes("site:t.me"))).toBe(
      true,
    );
    expect(platformQueries.some((query) => query.includes("ترانزیت"))).toBe(
      true,
    );
  });

  it("marks WebIntelError instances with a code", () => {
    const error = new WebIntelError("bad_request", "پیام");
    expect(error).toBeInstanceOf(Error);
    expect(error.code).toBe("bad_request");
  });
});
