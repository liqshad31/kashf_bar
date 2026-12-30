import { describe, expect, it } from "vitest";
import { catalog, sections } from "./channels";
import {
  classifyRules,
  extractFields,
  withoutFleetLines,
  withoutPromoLines,
} from "./classifier";
import { analyze } from "./detection";
import { isCompanyDemand, isHiddenFleet } from "../lib/freight";
import { noPreviewReason, parseCount, parsePreview } from "./telegram";

const html = `<html><body><div class="tgme_channel_info"><div class="tgme_channel_info_header_title"><span>اعلام بار</span></div>
    <div class="tgme_channel_info_counter"><span class="counter_value">12.3K</span><span class="counter_type">subscribers</span></div></div>
    <section class="tgme_channel_history js-message_history">
    <a class="tme_messages_more js-messages_more" data-after="12" href="/s/x?after=12"></a>
    <a class="tme_messages_more js-messages_more" data-before="10" href="/s/x?before=10"></a>
    <div class="tgme_widget_message service_message js-widget_message" data-post="x/10"><div class="tgme_widget_message_text js-message_text">Channel photo updated</div>
      <a class="tgme_widget_message_date"><time datetime="2026-12-01T08:00:00+00:00"></time></a></div>
    <div class="tgme_widget_message js-widget_message" data-post="x/11">
      <div class="tgme_widget_message_forwarded_from accent_color">Forwarded from <a class="tgme_widget_message_forwarded_from_name" href="https://t.me/other/5"><span>Other</span></a></div>
      <a class="tgme_widget_message_reply" href="https://t.me/x/9"><div class="tgme_widget_message_text js-message_reply_text">متن پاسخ قدیمی</div></a>
      <a class="tgme_widget_message_photo_wrap" href="https://t.me/x/11" style="width:800px;background-image:url('https://cdn4.telesco.pe/file/a.jpg')"></a>
      <div class="tgme_widget_message_text js-message_text" dir="auto">بار داریم <b>۲۴ تن</b><br>از تبریز به اربیل <a href="https://bar.example/1">جزئیات</a> #بار <i class="emoji"><b>🚚</b></i></div>
      <div class="tgme_widget_message_document_wrap"><div class="tgme_widget_message_document_title">price.pdf</div><div class="tgme_widget_message_document_extra">1.2 MB</div></div>
      <span class="tgme_widget_message_views">1.2K</span>
      <span class="tgme_widget_message_meta"><span class="tgme_widget_message_from_author">علی</span>edited <a class="tgme_widget_message_date" href="https://t.me/x/11"><time datetime="2026-12-01T09:30:00+00:00"></time></a></span>
    </div>
    <div class="tgme_widget_message js-widget_message" data-post="x/12"><div class="tgme_widget_message_poll"><div class="tgme_widget_message_poll_question">نرخ؟</div>
      <div class="tgme_widget_message_poll_option_text">بالا</div></div><a class="tgme_widget_message_date"><time datetime="2026-12-01T10:00:00Z"></time></a></div>
    </section></body></html>`;

describe("Telegram web preview parser (ported from kashfe_bar)", () => {
  it("reads info, cursor and posts like tg_parse_preview", () => {
    const parsed = parsePreview(html, "x");
    expect(parsed.info.title).toBe("اعلام بار");
    expect(parsed.info.subscribers).toBe(12300);
    expect(parsed.before).toBe(10);
    const posts = new Map(parsed.posts.map((post) => [post.msgId, post]));
    expect([...posts.keys()].sort((a, b) => a - b)).toEqual([10, 11, 12]);
    expect(posts.get(10)!.mediaType).toBe("service");
    const post = posts.get(11)!;
    expect(post.text.startsWith("بار داریم ۲۴ تن\nاز تبریز به اربیل")).toBe(
      true,
    );
    expect(post.text).not.toContain("متن پاسخ");
    expect(post.text).toContain("🚚");
    expect(post.links).toEqual(["https://bar.example/1"]);
    expect(post.hashtags).toEqual(["#بار"]);
    expect(post.replyTo).toBe(9);
    expect(post.views).toBe(1200);
    expect(post.edited).toBe(true);
    expect(post.author).toBe("علی");
    expect(post.date).toBe("2026-12-01 09:30:00");
    expect(post.forwardedFrom).toContain("Other");
    expect(post.mediaType).toContain("document");
    expect(post.mediaType).toContain("photo");
    expect(post.media.some((item) => item.includes("a.jpg"))).toBe(true);
    expect(post.media.some((item) => item.includes("price.pdf"))).toBe(true);
    expect(posts.get(12)!.mediaType).toBe("poll");
    expect(posts.get(12)!.media[0]).toContain("نرخ؟");
  });

  it("counts K/M and group pages without history", () => {
    expect(parseCount("1.2K")).toBe(1200);
    expect(parseCount("12 345 members")).toBe(12345);
    expect(parseCount("3.4M")).toBe(3400000);
    const group = parsePreview(
      '<div class="tgme_page"><div class="tgme_page_title"><span>گروه بار</span></div><div class="tgme_page_extra">1 234 members, 56 online</div></div>',
      "groupbar",
    );
    expect(noPreviewReason(group)).toContain("گروه");
  });
});

describe("Rule classifier and extractor (kashfe_bar classify/extract/normalize)", () => {
  it("classifies the repository fixture posts", () => {
    const demand = classifyRules(
      "نیازمند حمل ۵۰۰ تن گرانول پلی اتیلن از بندرعباس به مرسین، حمل دریایی FOB. تماس ۰۹۱۲۳۴۵۶۷۸۹",
    );
    expect(demand.klass).toBe("DEMAND_SHIPPER");
    expect(demand.fields?.origin).toBe("bandar_abbas");
    expect(demand.fields?.destination).toBe("mersin");
    expect(demand.fields?.quantityT).toBe(500);
    expect(demand.fields?.mode).toBe("sea");
    expect(demand.fields?.incoterm).toBe("FOB");
    expect(demand.fields?.international).toBe(true);
    expect(demand.fields?.phones).toContain("09123456789");
    const supply = classifyRules(
      "کامیون یخچالی آماده بارگیری از تهران به اربیل، پذیرش بار با بهترین نرخ. ۰۹۳۵۱۱۱۲۲۳۳",
    );
    expect(supply.klass).toBe("SUPPLY_OR_OTHER");
    const area = classifyRules(
      "بار داریم ۲۴ تن کاشی از تبریز به اربیل، تریلی کفی. فوری فوری. ۰۹۰۱۲۲۲۳۳۴۴",
    );
    expect(area.klass).toBe("DEMAND_SHIPPER");
    expect(area.fields?.origin).toBe("tabriz");
    expect(area.fields?.destination).toBe("erbil");
    expect(
      classifyRules(
        "Truck needed from Chicago to Dallas, reefer, call 555-0100",
      ).klass,
    ).toBe("NON_FA");
  });

  it("applies the repository international rules and fleet catalogue rule", () => {
    expect(
      extractFields(
        "از: مشهد(خراسان رضوی)\nبه: بندرعباس(هرمزگان)\nناوگان: تریلی (کفی 12.20 , ترانزیت چادری 12.20 , تیغه کانتینر بر , خودرو بر)\n , تک (مسقف , کفی)\nبار: ندارد | تناژ: 25",
      ).international,
    ).toBe(false);
    expect(
      extractFields("ترانزیت محموله از بندرعباس به مقصد گمرک بازرگان")
        .international,
    ).toBe(true);
    expect(
      extractFields("از دلیجان به سلفچگان بار کانتینر سایز 40 فوت خالی")
        .international,
    ).toBe(false);
    expect(
      extractFields("از تهران به بندرعباس | بار: کانتینر 40 فوت").international,
    ).toBe(true);
    expect(extractFields("تهران ← بازرگان بارگیر: وانت").international).toBe(
      true,
    );
    expect(
      extractFields(
        "از مبدا: استان آذربایجان شرقی - بستان آباد به مقصد: استان آذربایجان شرقی - تبریز",
      ).international,
    ).toBe(false);
    expect(withoutFleetLines("ناوگان: تریلی (ترانزیت چادری)")).not.toContain(
      "ترانزیت",
    );
  });

  it("keeps recruitment and service ads out of shipper demand", () => {
    const job = classifyRules('" به یک منشی توانمند نیازمندیم "');
    expect(job.klass).toBe("SUPPLY_OR_OTHER");
    const drivers = classifyRules(
      "به تعدادی وانت و نیسان ثابت جهت دفتر با تضمین درآمد بالا نیازمندیم",
    );
    expect(drivers.klass).toBe("SUPPLY_OR_OTHER");
    const service = classifyRules(
      "انجام کلیه خدمات ترخیص کالا از گمرک، حمل و نقل بین المللی و فورواردری با بهترین نرخ. تماس ۰۹۱۲۳۴۵۶۷۸۹",
    );
    expect(service.klass).toBe("SUPPLY_OR_OTHER");
    const cooperate = classifyRules(
      "دعوت به همکاری با مجموعه ما، تماس ۰۹۱۲۳۴۵۶۷۸۹",
    );
    expect(cooperate.klass).toBe("SUPPLY_OR_OTHER");
    expect(
      withoutPromoLines("مبداء : کاشان\nبه یک منشی توانمند نیازمندیم"),
    ).not.toContain("منشی");
  });

  it("keeps single-route loads with a recruitment footer as shipper demand", () => {
    const post = classifyRules(
      "اعلام بار مجتمع بزرگ صادق بار مشهد\n🚛 نوع ماشین : نیسان\n🔲 مبداء : کاشان\n✅ مقصد : بیرجند\n📦 نوع بار : قالیچه\n🗂 وزن بار : ۲ تن\nبه تعدادی وانت و نیسان ثابت جهت دفتر با تضمین درآمد بالا نیازمندیم\n☎️ تماس با دفتر : ۰۵۱۳۳۶۸۲۰۲۰",
    );
    expect(post.klass).toBe("DEMAND_SHIPPER");
    expect(post.fields?.originText).toContain("کاشان");
    expect(post.fields?.destinationText).toContain("بیرجند");
  });

  it("demotes posts with several routes and removes them from the demand list", () => {
    const multiDestination = classifyRules(
      "اعلام بار مجتمع بزرگ صادق بار مشهد\n🚛 نوع ماشین : ۳ دستگاه خاور\n🔲 مبداء : مشهد\n✅ مقصدها :\n۱- کرمانشاه تابلو آسانسور ۱تن\n۲- بیرجند روغن ۲ تن\n۳- گناباد روغن ۲ تن\nبه تعدادی وانت و نیسان ثابت جهت دفتر با تضمین درآمد بالا نیازمندیم",
    );
    expect(multiDestination.klass).toBe("SUPPLY_OR_OTHER");
    expect(multiDestination.reasons.supply.join(" ")).toContain("چند مسیر");
    const multiOrigin = classifyRules(
      "اعلام بار\nمبداء ها :\n۱ - یاسوج بلوط ۵ تن\n۲- یزد اتاق لودر ۳/۲ تن\n✅ مقصد : به مشهد\nنیز وزن بار ۵ تن",
    );
    expect(multiOrigin.klass).toBe("SUPPLY_OR_OTHER");
    const sameDestination = classifyRules(
      "اعلام بار\nمبداء : مشهد\n✅ مقصدها :\n۱- بیرجند روغن ۲ تن\n۲- بیرجند عطاری ۲ تن\n📦 وزن بار : ۴ تن",
    );
    expect(sameDestination.klass).toBe("DEMAND_SHIPPER");
    const now = Date.parse("2026-12-16T10:00:00Z");
    const analysis = analyze(
      "اعلام بار\nمبداء : مشهد\n✅ مقصدها :\n۱- کرمانشاه تابلو آسانسور ۱تن\n۲- بیرجند روغن ۲ تن\n۳- گناباد روغن ۲ تن",
      now,
    );
    expect(analysis.klass).toBe("SUPPLY_OR_OTHER");
    expect(analysis.status).toBe("other");
    expect(analysis.score).toBe(0);
    const job = analyze("به یک منشی توانمند نیازمندیم", now);
    expect(job.status).toBe("other");
    expect(job.score).toBe(0);
  });

  it("feeds the analyser so supply ads stay out of the demand list", () => {
    const now = Date.parse("2026-12-16T10:00:00Z");
    const supply = analyze(
      "پذیرش بار از تهران به مشهد، تریلی کفی آماده بارگیری، تماس ۰۹۱۲۳۴۵۶۷۸۹",
      now,
    );
    expect(supply.klass).toBe("SUPPLY_OR_OTHER");
    expect(supply.status).toBe("other");
    expect(supply.score).toBe(0);
    const demand = analyze(
      "نیازمند حمل ۵۰۰ تن گرانول پلی اتیلن از بندرعباس به مرسین، حمل دریایی FOB. تماس ۰۹۱۲۳۴۵۶۷۸۹",
      now,
    );
    expect(demand.klass).toBe("DEMAND_SHIPPER");
    expect(demand.scope).toBe("international");
    expect(demand.origin).toBe("بندرعباس");
    expect(demand.destination).toBe("مرسین");
    expect(["active", "review"]).toContain(demand.status);
    expect(demand.extracted?.quantityT).toBe(500);
    expect(demand.classConfidence).toBeGreaterThan(0.5);
  });
});

describe("Fingerprint stability", () => {
  it("treats spacing, digits and emoji changes as the same load", () => {
    const now = Date.parse("2026-12-16T10:00:00Z");
    const first = analyze(
      "بار داریم ۵۰۰ تن گندم از بندرعباس به مرسین، تریلی کفی، تماس ۰۹۱۲۳۴۵۶۷۸۹",
      now,
    );
    const second = analyze(
      "بار داریم 500 تن گندم از بندرعباس به مرسین، تریلی کفی، تماس 09123456789",
      now,
    );
    expect(first.fingerprint).toBe(second.fingerprint);
    const plain = analyze("بار داریم گندم از بندرعباس به مرسین", now);
    const styled = analyze("🚛 بار داریم گندم از بندرعباس به مرسین ✅", now);
    expect(plain.fingerprint).toBe(styled.fingerprint);
  });
});

describe("Route refinement for towns outside the gazetteer", () => {
  const now = Date.parse("2026-12-16T10:00:00Z");
  it("reads explicit origin and destination labels", () => {
    const item = analyze(
      "اعلام بار مجتمع بزرگ صادق بار مشهد\n🚛 نوع ماشین : نیسان\n🔲 مبداء : مشهد\n✅ مقصد : نهبندان\n📦 نوع بار : کیک\n🗂 وزن بار : ۱ تن",
      now,
    );
    expect(item.origin).toBe("مشهد");
    expect(item.destination).toBe("نهبندان");
  });

  it("reads a town pair from an از X به Y phrase", () => {
    const item = analyze(
      "تک یخچالدار\nالان بارگیری\nمیانداب به پیرانشهر ۴۰م\nتماس ۰۹۱۴۹۱۹۲۸۴۶",
      now,
    );
    expect(item.origin).toBe("میانداب");
    expect(item.destination).toBe("پیرانشهر");
  });

  it("drops the vehicle word and cargo around the destination", () => {
    const item = analyze(
      "خاور مسقف مشهد به سعادت شهر فارس خشکبار\n۰۹۱۵۴۰۱۸۶۴۶ کاشانی پژن بار",
      now,
    );
    expect(item.origin).toBe("مشهد");
    expect(item.destination).toContain("سعادت شهر");
  });

  it("prefers the labeled origin over the city in the post title", () => {
    const item = analyze(
      "اعلام بار کیهان بار مشهد\n🚛 نوع ماشین : نیسان\n🔲 مبدا : چناران\n✅ مقصد : بندر خمیر\n🗂 نوع بار : ژنراتور",
      now,
    );
    expect(item.origin).toBe("چناران");
    expect(item.destination).toBe("بندر خمیر");
  });
});

describe("Freight tender detection", () => {
  const now = Date.parse("2026-12-16T10:00:00Z");
  it("classifies a freight tender with an unknown route as demand for review", () => {
    const tender = analyze(
      "سیمان دورود — آگهی مناقصه عملیات بارگیری، حمل و جابجایی مواد اوليه",
      now,
    );
    expect(tender.klass).toBe("DEMAND_SHIPPER");
    expect(tender.status).toBe("review");
    expect(tender.score).toBeGreaterThan(0);
  });

  it("keeps non-freight tenders and purchase tenders out of demand", () => {
    const food = analyze(
      "سیمان نهاوند — مناقصه(نوبت اول) تأمین مواد اولیه و توزیع غذای کارکنان",
      now,
    );
    expect(food.status).toBe("other");
    expect(food.score).toBe(0);
    const purchase = analyze(
      "پتروشیمی نوری — خرید، حمل و تحویل سیلندرهای گاز هیدروژن و نیتروژن",
      now,
    );
    expect(purchase.status).toBe("other");
    expect(purchase.score).toBe(0);
  });
});

describe("Hidden light fleet filter", () => {
  it("hides van, Nissan and Khawar fleets", () => {
    expect(isHiddenFleet("وانت")).toBe(true);
    expect(isHiddenFleet("نیسان")).toBe(true);
    expect(isHiddenFleet("خاور مسقف")).toBe(true);
    expect(isHiddenFleet("نیسان و خاور")).toBe(true);
    expect(isHiddenFleet("تریلی کفی")).toBe(false);
    expect(isHiddenFleet("کامیون")).toBe(false);
    expect(isHiddenFleet("کامیونت")).toBe(false);
    expect(isHiddenFleet("—")).toBe(false);
    expect(isHiddenFleet(undefined)).toBe(false);
  });
});

describe("Company demand marker", () => {
  const issuer = (issuerName: string) =>
    ({ issuerName }) as unknown as NonNullable<
      Parameters<typeof isCompanyDemand>[0]["extracted"]
    >;
  it("marks a tender or a named company load request", () => {
    expect(
      isCompanyDemand({
        klass: "DEMAND_SHIPPER",
        extracted: undefined,
        text: "سیمان نهاوند — اسناد مناقصه حمل داخلی",
        source: "tender:cement-nahavand",
        origin: "",
        destination: "",
      }),
    ).toBe(true);
    expect(
      isCompanyDemand({
        klass: "DEMAND_BROKER",
        extracted: issuer("شرکت حمل‌ونقل زمان"),
        text: "🚛 تک یخچالدار / کرج به تبریز / امروزبارگیری / شرکت حمل‌ونقل زمان بار",
        source: "tg:yakhchaldarantehran",
        origin: "کرج",
        destination: "تبریز",
      }),
    ).toBe(true);
    expect(
      isCompanyDemand({
        klass: "DEMAND_SHIPPER",
        extracted: issuer("مجتمع بزرگ صادق"),
        text: "اعلام بار مجتمع بزرگ صادق بار مشهد / مبداء : مشهد / مقصد : گناباد",
        source: "tg:hojjatbar",
        origin: "مشهد",
        destination: "گناباد",
      }),
    ).toBe(true);
  });

  it("rejects commodity names, generic words and news", () => {
    expect(
      isCompanyDemand({
        klass: "DEMAND_SHIPPER",
        extracted: issuer("صنایع چوب"),
        text: "نوع بار فقط صنایع چوب / مبداء : قم / مقصد : زنجان",
        source: "eitaa:elambarkolkeshvar",
        origin: "قم",
        destination: "زنجان",
      }),
    ).toBe(false);
    expect(
      isCompanyDemand({
        klass: "DEMAND_BROKER",
        extracted: issuer("سیمان کیسه‌ای"),
        text: "اعلام بار سیمان کیسه‌ای",
        source: "tg:hojjatbar",
        origin: "",
        destination: "",
      }),
    ).toBe(false);
    expect(
      isCompanyDemand({
        klass: "DEMAND_BROKER",
        extracted: undefined,
        text: "نیسان از اصفهان به همدان / باربری ایرانمهر درچه / سعیدی",
        source: "eitaa:anjmadi",
        origin: "اصفهان",
        destination: "همدان",
      }),
    ).toBe(false);
    expect(
      isCompanyDemand({
        klass: "DEMAND_BROKER",
        extracted: issuer("شرکت فرودگاه‌ها و ناوبری هوایی ایران"),
        text: "واگذاری بهره‌برداری فرودگاه‌های رامسر و نوشهر به بخش خصوصی آغاز می‌شود",
        source: "tg:airportnews",
        origin: "نوشهر",
        destination: "",
      }),
    ).toBe(false);
    expect(
      isCompanyDemand({
        klass: "DEMAND_BROKER",
        extracted: issuer("شرکت حمل‌ونقل"),
        text: "فریت فورواردینگ چیست و چه تفاوتی با شرکت حمل‌ونقل دارد؟",
        source: "tg:iranazareco",
        origin: "چین",
        destination: "ایران",
      }),
    ).toBe(false);
  });

  it("marks freight tenders with an unknown route even when the class is other", () => {
    expect(
      isCompanyDemand({
        klass: "SUPPLY_OR_OTHER",
        extracted: issuer("سیمان دورود — آگهی مناقصه عملیات بارگیری"),
        text: "سیمان دورود — آگهی مناقصه عملیات بارگیری، حمل وجابجایی مواد اوليه (داخل شرکت) شرکت سیمان دورود",
        source: "tender:cement-dorood",
        origin: "",
        destination: "",
      }),
    ).toBe(true);
    expect(
      isCompanyDemand({
        klass: "SUPPLY_OR_OTHER",
        extracted: issuer("سیمان تجارت مهریز — آگهی مناقصه-انجام عملیات ح"),
        text: "سیمان تجارت مهریز — آگهی مناقصه-انجام عملیات حمل نفت کوره",
        source: "tender:cement-mehriz",
        origin: "",
        destination: "",
      }),
    ).toBe(true);
    expect(
      isCompanyDemand({
        klass: "SUPPLY_OR_OTHER",
        extracted: issuer("سیمان نهاوند — آگهی مناقصه دو مرحله‌ای عملیات"),
        text: "سیمان نهاوند — آگهی مناقصه دو مرحله‌ای عملیات بارگیری، حمل و دپوسازی کلینکر و شارژ سایر مواد افزودنی در محل کارخانه سیمان نهاوند",
        source: "tender:cement-nahavand",
        origin: "نهاوند",
        destination: "",
      }),
    ).toBe(true);
  });

  it("marks a company freight tender from a non-tender source", () => {
    expect(
      isCompanyDemand({
        klass: "SUPPLY_OR_OTHER",
        extracted: issuer("شرکت سیمان تهران"),
        text: "آگهی مناقصه حمل ۵۰۰۰ تن کلینکر از تهران به قم",
        source: "tg:cement_news",
        origin: "",
        destination: "",
      }),
    ).toBe(true);
  });

  it("rejects non-freight and purchase-only tenders", () => {
    expect(
      isCompanyDemand({
        klass: "SUPPLY_OR_OTHER",
        extracted: issuer("سیمان نهاوند — مناقصه"),
        text: "سیمان نهاوند — مناقصه(نوبت اول) تأمین مواد اولیه و پخت و توزیع غذای کارکنان جهت رستوران کارخانه",
        source: "tender:cement-nahavand",
        origin: "",
        destination: "",
      }),
    ).toBe(false);
    expect(
      isCompanyDemand({
        klass: "SUPPLY_OR_OTHER",
        extracted: issuer("توزیع داروپخش"),
        text: "توزیع داروپخش — استعلام قیمت پنل",
        source: "tender:pharma-dppharma",
        origin: "",
        destination: "",
      }),
    ).toBe(false);
    expect(
      isCompanyDemand({
        klass: "SUPPLY_OR_OTHER",
        extracted: issuer("پتروشیمی نوری — خرید"),
        text: "پتروشیمی نوری — خرید، حمل و تحویل سیلندرهای گاز هیدروژن، نیتروژن، آرگون و اکسیژن",
        source: "tender:petro-nopc",
        origin: "عسلویه",
        destination: "",
      }),
    ).toBe(false);
    expect(
      isCompanyDemand({
        klass: "DEMAND_BROKER",
        extracted: issuer("کارخانه فرآوری طبس افزود"),
        text: "افزایش ظرفیت حمل بار معادن سنگان؛ این پروژه به مناقصه رفته است",
        source: "web:firecrawl",
        origin: "بافق",
        destination: "مشهد",
      }),
    ).toBe(false);
  });

  it("does not mark fleet supply ads", () => {
    expect(
      isCompanyDemand({
        klass: "SUPPLY_OR_OTHER",
        extracted: issuer("شرکت حمل‌ونقل زمان"),
        text: "شرکت حمل‌ونقل زمان آماده بارگیری است",
        source: "tg:yakhchaldarantehran",
        origin: "کرج",
        destination: "تبریز",
      }),
    ).toBe(false);
  });
});

describe("Channel catalogue from the repository", () => {
  it("has the full list with categories and sections", () => {
    expect(catalog.length).toBe(187);
    expect(sections.length).toBe(3);
    expect(
      catalog.find((channel) => channel.username === "asanbar")?.category,
    ).toBe("اعلام بار / سامانه");
    expect(
      catalog.every(
        (channel) => channel.category && channel.section && channel.name,
      ),
    ).toBe(true);
    expect(new Set(catalog.map((channel) => channel.username)).size).toBe(
      catalog.length,
    );
  });
});
