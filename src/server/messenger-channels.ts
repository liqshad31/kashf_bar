// Public Bale and Eitaa channels verified to publish Iranian freight ads
// (load announcements, cargo listings and freight services). Every channel
// below has a public web preview and is readable without login or API key.
export type MessengerChannel = {
  id: string;
  name: string;
  section: "بله" | "ایتا";
  category: string;
  language: string;
  declaredType: string;
  note: string;
  groupName: string;
};

function channel(
  platform: "bale" | "eitaa",
  username: string,
  name: string,
  category: string,
  note: string,
): MessengerChannel {
  return {
    id: `${platform}:${username.toLowerCase()}`,
    name,
    section: platform === "bale" ? "بله" : "ایتا",
    category,
    language: "فارسی",
    declaredType: "کانال",
    note,
    groupName: "پیام‌رسان‌ها",
  };
}

const bale = (
  username: string,
  name: string,
  category: string,
  note = "کانال عمومی اعلام بار در بله",
) => channel("bale", username, name, category, note);

const eitaa = (
  username: string,
  name: string,
  category: string,
  note = "کانال عمومی اعلام بار در ایتا",
) => channel("eitaa", username, name, category, note);

export const messengerCatalog: MessengerChannel[] = [
  // ------------------------------------------------------------------ بله
  bale("elambarbitabar", "سامانه اعلام بار بی‌تا بار", "اعلام بار / سامانه"),
  bale("bijack_lb", "اعلام بار سراسری بیجک", "اعلام بار / سامانه"),
  bale("bijack_lb_pickup", "اعلام بار نیسان و وانت بیجک", "اعلام بار (نیسان)"),
  bale("barsun4818", "بارسان ۴۸۱۸ | مرکز تخصصی حمل بار", "اعلام بار جاده‌ای"),
  bale("ebrahimioilshop", "بارگیری‌های مشهد", "بارگیری / مشهد"),
  bale(
    "elambarneysan",
    "اعلام بار نیسان، مزدا، وانت، خاور، تریلی حقیقی",
    "اعلام بار جاده‌ای",
  ),
  bale("payaneiran", "اعلام بار سراسری باربری‌ها", "اعلام بار جاده‌ای"),
  bale("elam3", "اعلام بار سراسری تریلی، جفت، تک، خاور", "اعلام بار جاده‌ای"),
  bale("vanetbar_saveh_city", "وانت بار تلفنی شهر ساوه", "وانت بار"),
  bale("tabaroktransport", "اعلام بار باربری تبرک", "اعلام بار جاده‌ای"),
  bale("neginexir_channel", "مجموعه باربری نگین ترابر", "باربری / حمل بار"),
  bale("elambariran2", "اعلام بار سراسری ایران", "اعلام بار جاده‌ای"),
  bale("gondoleh", "اعلام بار کمپرسی گندله‌سازی اردکان", "اعلام بار (کمپرسی)"),
  bale("nisanbar", "نیسان بار", "اعلام بار (نیسان)"),
  bale("baarium", "اعلام بار تریلی کفی ایران‌خودرو", "اعلام بار (تریلی)"),
  bale("baariumm", "اعلام بار تریلی چادری ایران‌خودرو", "اعلام بار (تریلی)"),
  bale("baranbaar_trailer", "اعلام بار تریلی باران بار", "اعلام بار (تریلی)"),
  bale(
    "baranbaar_neissaan",
    "اعلام بار نیسان و وانت باران بار",
    "اعلام بار (نیسان)",
  ),
  bale(
    "baranbaar_khavar_benz",
    "اعلام بار خاور، تک، جفت باران بار",
    "اعلام بار (خاور)",
  ),
  bale("barbari_tizro", "باربری سبک و سنگین تیزرو", "باربری / حمل بار"),
  bale("barbari_shiraz", "اعلام بار شیراز (اطلس بار)", "اعلام بار / شیراز"),
  bale("hortash1bar", "بارگیری‌های هورتاش", "بارگیری / حمل بار"),
  bale("prtobar", "باربری آنلاین", "باربری / حمل بار"),
  bale("bozorgmeqhyass", "باربری بزرگ مقیاس", "باربری / حمل بار"),
  bale("farabaar_nissan", "اعلام بار نیسان فرابار", "اعلام بار (نیسان)"),
  bale(
    "farabaar_911",
    "اعلام بار خاور، کامیونت، ۹۱۱ فرابار",
    "اعلام بار (خاور)",
  ),
  bale(
    "farabaar_trailer",
    "اعلام بار تریلی کفی و لبه‌دار فرابار",
    "اعلام بار (تریلی)",
  ),
  bale("shahanbar", "باربری و اسباب‌کشی شاهان بار", "باربری / حمل بار"),
  bale("elaame_baar", "اعلام بار سراسری ایران", "اعلام بار جاده‌ای"),
  bale(
    "ghjbjghfhh",
    "باربری یاری (سراسر ایران به تهران و مرزها)",
    "باربری / حمل بار",
  ),
  bale("aminbarnissain", "امین بار (نیسان باربری)", "اعلام بار (نیسان)"),
  bale("rajabar", "باربری رجا بار (نیسان وانت)", "اعلام بار (نیسان)"),
  bale(
    "atieh_gostar",
    "اعلام بار ثمره آتیه اردکان/ساغند",
    "اعلام بار (کمپرسی)",
  ),
  bale("jadehapp", "سامانه اعلام بار جاده", "اعلام بار / سامانه"),
  bale("barpin", "سامانه اعلام بار و نوبت‌دهی بارپین", "اعلام بار / سامانه"),
  bale("maragheh110", "اعلام بار مراغه", "اعلام بار / مراغه"),
  bale("tehranotobar", "باربری و اتوبار تهران", "باربری / حمل بار"),
  bale("comperesi", "اعلام بار کمپرسی", "اعلام بار (کمپرسی)"),
  bale("vanetesf", "وانت بار اصفهان", "وانت بار"),
  bale(
    "miltiranardabil",
    "اعلام بار بین‌المللی تبریز و اردبیل",
    "اعلام بار / ترانزیت",
  ),
  bale("baryar", "باریار", "اعلام بار جاده‌ای"),
  bale("shams0000", "اعلام بار سراسری شمس", "اعلام بار جاده‌ای"),
  bale("kelen", "اعلام بار کلینکر همدانیان", "اعلام بار (کمپرسی)"),
  bale("fffghbchb2255366khhjfcxh", "باربری یخچالی", "باربری / یخچالی"),
  bale("18755m", "اعلام بار سیمان پاکت", "اعلام بار جاده‌ای"),
  bale(
    "logestic_bapgroup",
    "اعلام بار و لجستیک بنا آفرین پارس",
    "باربری / لجستیک",
  ),

  // ------------------------------------------------------------------ ایتا
  eitaa(
    "ranandegan_iran",
    "بزرگ‌ترین کانال کامیون‌داران",
    "کامیون‌داران / حمل بار",
  ),
  eitaa("garibar", "گاری بار", "اعلام بار جاده‌ای"),
  eitaa(
    "elambarbanader95",
    "اعلام بار بندر امام، بندرعباس، سراسری",
    "اعلام بار / بندری",
  ),
  eitaa("isbar_ir", "اعلام بار سراسری ایزبار", "اعلام بار / سامانه"),
  eitaa("elambarkolkeshvar", "اعلام بار کل کشور", "اعلام بار جاده‌ای"),
  eitaa("anjmadi", "اعلام بار کرج اصفهان", "اعلام بار جاده‌ای"),
  eitaa("van_bar", "وانت بار VanBar", "وانت بار"),
  eitaa(
    "elambarkashan",
    "گروه اعلام بار و حمل‌ونقل سراسری ایران تراکر",
    "اعلام بار جاده‌ای",
  ),
  eitaa("sarhadbarchabahar", "سرحد بار چابهار", "اعلام بار جاده‌ای"),
  eitaa("fattahitarabar24", "اعلام بار سراسری شیپور", "اعلام بار جاده‌ای"),
  eitaa("barikoo", "وانت بار آنلاین باریکو", "وانت بار"),
  eitaa("jadehiran", "لینک اعلام بارهای ایران", "اعلام بار جاده‌ای"),
  eitaa("sababar_co", "اعلام بار صبا بار", "اعلام بار / سامانه"),
  eitaa("persian_bar1", "گروه اعلام بار پرشین بار شکوهیه", "اعلام بار جاده‌ای"),
  eitaa("steelkafe", "کانال اعلام بار تخصصی میلگرد ثامن", "اعلام بار / فولاد"),
  eitaa(
    "baradaranrezaie",
    "اعلام بار کارخانه امیراردلان رضایی",
    "اعلام بار جاده‌ای",
  ),
  eitaa("elambar_shahi_yazd", "اعلام بار استان یزد", "اعلام بار / یزد"),
  eitaa("kmd8187", "اعلام بار استان یزد، میبد", "اعلام بار / یزد"),
  eitaa(
    "elambar_momtazbar",
    "اعلام بار نیسان ممتاز بار درچه",
    "اعلام بار (نیسان)",
  ),
  eitaa("etbelambar", "اعلام بار شرکت اطمینان ترابر بناب", "اعلام بار جاده‌ای"),
  eitaa(
    "farabaar_tak",
    "اعلام بار تک و جفت (ده چرخ) فرابار",
    "اعلام بار (ده چرخ)",
  ),
  eitaa("farabaar_vanet", "اعلام بار وانت فرابار", "وانت بار"),
  eitaa("farabaar_nissan", "اعلام بار نیسان فرابار", "اعلام بار (نیسان)"),
  eitaa(
    "farabaar_kompres",
    "اعلام بار تریلی کمپرسی فرابار",
    "اعلام بار (کمپرسی)",
  ),
  eitaa("farabaar_km", "اعلام بار خاور مسقف فرابار", "اعلام بار (خاور)"),
  eitaa(
    "farabaar_tanker",
    "اعلام بار تریلی مخزن‌دار فرابار",
    "اعلام بار (تانکر)",
  ),
  eitaa("farabaar_ice", "اعلام بار تریلی یخچالی فرابار", "اعلام بار (یخچالی)"),
  eitaa(
    "farabaar_911",
    "اعلام بار خاور کامیونت ۹۱۱ فرابار",
    "اعلام بار (خاور)",
  ),
  eitaa(
    "farabaar_nisaan_ice",
    "اعلام بار نیسان یخچالی فرابار",
    "اعلام بار (نیسان)",
  ),
  eitaa("farabaar_kice", "اعلام بار خاور یخچالی فرابار", "اعلام بار (خاور)"),
  eitaa(
    "farabaar_trailer",
    "اعلام بار تریلی کفی و بغل‌دار فرابار",
    "اعلام بار (تریلی)",
  ),
  eitaa(
    "farabaar_transit",
    "اعلام بار تریلی چادری ترانزیت فرابار",
    "اعلام بار / ترانزیت",
  ),
  eitaa("farabaar_robari", "اعلام بار روباری فرابار", "اعلام بار (روباری)"),
];
