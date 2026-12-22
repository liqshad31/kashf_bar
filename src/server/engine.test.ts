import { describe, expect, it } from "vitest";
import { analyze } from "./detection";
import { analyzeBatch, engineInfo } from "./engine";

const now = Date.now();

describe("FreightMVP engine bridge", () => {
  it("classifies and extracts a Persian freight demand", async () => {
    const results = await analyzeBatch([
      {
        id: "demand",
        text: "بار ۲۵ تن میلگرد از اصفهان به بندرعباس نیازمند کامیون امروز",
        publishedAt: now,
      },
    ]);
    const result = results.get("demand");
    expect(result).toBeDefined();
    expect(result!.label).toMatch(/^DEMAND_/);
    expect(result!.kind).toBe("load");
    expect(result!.extracted.commodityText).toBe("میلگرد");
    expect(result!.extracted.originText).toBe("اصفهان");
    expect(result!.extracted.destinationText).toBe("بندرعباس");
    expect(result!.extracted.originCountry).toBe("IR");
    expect(result!.extracted.quantityT).toBe(25);
    expect(result!.extracted.mode).toBe("road");
    expect(result!.engineScore).toBeGreaterThan(0);
    expect(result!.version).toContain("2.6.4");
  });

  it("marks an empty truck announcement as supply", async () => {
    const results = await analyzeBatch([
      {
        id: "supply",
        text: "کامیون خالی از تهران به مشهد آماده بارگیری",
        publishedAt: now,
      },
    ]);
    const result = results.get("supply");
    expect(result).toBeDefined();
    expect(result!.label).toBe("SUPPLY_OR_OTHER");
    expect(result!.kind).toBe("capacity");
  });

  it("detects an international container request", async () => {
    const results = await analyzeBatch([
      {
        id: "intl",
        text: "نیازمند حمل کانتینر یخچالی از بندرعباس به مسکو، ترانزیت از ایران، تماس ۰۹۱۲۱۲۳۴۵۶۷",
        publishedAt: now,
      },
    ]);
    const result = results.get("intl");
    expect(result).toBeDefined();
    expect(result!.international).toBe(true);
    expect(result!.extracted.destinationCountry).not.toBe("IR");
    expect(result!.extracted.phones.length).toBeGreaterThan(0);
  });

  it("feeds engine results into the detection analysis", async () => {
    const text = "بار ۲۵ تن میلگرد از اصفهان به بندرعباس نیازمند کامیون امروز";
    const results = await analyzeBatch([
      { id: "merge", text, publishedAt: now },
    ]);
    const engine = results.get("merge")!;
    const analysis = analyze(text, now, false, engine);
    expect(analysis.klass).toBe(engine.label);
    expect(analysis.engine?.source).toBe("FreightMVP");
    expect(analysis.engine?.engineScore).toBe(engine.engineScore);
    expect(analysis.engine).toEqual(engineInfo(engine));
    expect(analysis.origin).toBe("اصفهان");
    expect(analysis.destination).toBe("بندرعباس");
    expect(analysis.extracted?.quantityT).toBe(25);
    expect(["active", "review", "other"]).toContain(analysis.status);
    expect(analysis.reasons[0]).toContain("موتور کشف بار");
  });

  it("ignores empty texts without failing", async () => {
    const results = await analyzeBatch([
      { id: "empty", text: "   ", publishedAt: now },
    ]);
    expect(results.size).toBe(0);
  });

  it("returns the same analysis for duplicate texts with different ids", async () => {
    const text = "بار ۱۵ تن آهن از کرج به تبریز نیازمند کامیون";
    const results = await analyzeBatch([
      { id: "first", text, publishedAt: now },
      { id: "second", text, publishedAt: now },
    ]);
    expect(results.get("first")).toBeDefined();
    expect(results.get("second")).toEqual(results.get("first"));
  });
});
