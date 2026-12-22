"""فرهنگ‌نامه چندزبانه مکان‌ها و کالاها (بخش ۵-۲ و ۲۰-۹).

قالب هر سطر مکان:  CODE|کشور|نوع|LOCODE_تأییدشده(1/0)|نام۱;نام۲;...
  «*» انتهای نام = ریشه با پسوند دستوری (مثلاً روسی: москв* → Москва/Москву/Москвы)
  «!» انتهای نام = نام مبهم؛ فقط با نشانه مسیر/مرز پذیرفته می‌شود (مثلاً «مهران»، «کابل»، «دوشنبه»)
کدهای با پرچم 0 باید پیش از تولید با فهرست رسمی UN/LOCODE تطبیق شوند.
"""
import re
from .normalize import norm_text, kw

PLACES = r"""
IRBND|IR|port|1|بندرعباس;بندر عباس;bandar abbas;bandarabbas;bandar-abbas;бендер-аббас*;бандар-аббас*;bender abbas;شهید رجایی;shahid rajaee
IRBKM|IR|port|1|بندر امام خمینی;بندر امام;bandar imam khomeini;imam khomeini port
IRBUZ|IR|port|1|بوشهر;bushehr;бушер*
IRZBR|IR|port|1|چابهار;chabahar;чабахар*
IRKHO|IR|port|0|خرمشهر;khorramshahr
IRBAZ|IR|port|0|بندر انزلی;انزلی;anzali;bandar anzali;энзели;анзали
IRAMD|IR|port|0|امیرآباد;بندر امیرآباد;amirabad
IRNSH|IR|port|0|نوشهر;nowshahr;ноушехр*
IRAST|IR|border|0|آستارا;astara;астар*
IRBLH|IR|port|0|بندر لنگه;bandar lengeh
IRQSM|IR|port|0|قشم;qeshm
IRKIH|IR|port|0|جزیره کیش;کیش!;kish island
IRASA|IR|port|0|عسلویه;asaluyeh;assaluyeh
IRBMR|IR|port|0|بندر ماهشهر;ماهشهر;mahshahr
IRTHR|IR|city|1|تهران;tehran;тегеран*;tahran;طهران
IRMHD|IR|city|0|مشهد;mashhad;мешхед*;meşhed
IRIFN|IR|city|0|اصفهان;isfahan;esfahan;исфахан*
IRTBZ|IR|city|0|تبریز;tabriz;тебриз*;tebriz
IRSYZ|IR|city|0|شیراز;shiraz;шираз*
IRAWZ|IR|city|0|اهواز;ahvaz;ahwaz
IRKSH|IR|city|0|کرمانشاه;kermanshah
IRKER|IR|city|0|کرمان;kerman
IRAZD|IR|city|0|یزد;yazd
IRQOM|IR|city|0|قم!;qom
IRARK|IR|city|0|اراک;arak
IRZAH|IR|city|0|زاهدان;zahedan
IRRAS|IR|city|0|رشت;rasht
IRSRY|IR|city|0|ساری!;sari!
IROMH|IR|city|0|ارومیه;urmia;orumiyeh
IRGZW|IR|city|0|قزوین;qazvin
IRSNX|IR|city|0|سمنان;semnan
IRKRJ|IR|city|0|کرج;karaj
IRSRJ|IR|city|0|سیرجان;sirjan
IRGBT|IR|city|0|گرگان;gorgan
IRJWN|IR|city|0|زنجان;zanjan
IRHDM|IR|city|0|همدان;hamadan
IRSAV|IR|city|0|ساوه;saveh
IRKKS|IR|city|0|کاشان;kashan
IRABD|IR|city|0|آبادان;abadan
BR-BAZ|IR|border|0|بازرگان;bazargan;gürbulak;gurbulak;базарган*
BR-SRK|IR|border|0|سرخس;sarakhs;серахс*
BR-INC|IR|border|0|اینچه برون;incheh borun;inche burun;инче-бурун*
BR-JLF|IR|border|0|جلفا;jolfa;julfa;джульф*
BR-NRD|IR|border|0|نوردوز;norduz;nordooz
BR-MRJ|IR|border|0|میرجاوه;mirjaveh;تفتان;taftan
BR-DOG|IR|border|0|دوغارون;dogharoun;dogharun;اسلام قلعه;islam qala
BR-MLK|IR|border|0|میلک;milak
BR-MEH|IR|border|0|مهران!;mehran!
BR-SHL|IR|border|0|شلمچه;shalamcheh
BR-BSH|IR|border|0|باشماق;bashmagh
BR-PRZ|IR|border|0|پرویزخان;parviz khan
BR-TMR|IR|border|0|تمرچین;tamarchin
BR-LTF|IR|border|0|لطف آباد;lotfabad
BR-RAZ|IR|border|0|رازی!;razi!;kapıköy;kapikoy
BR-SRW|IR|border|0|سرو!;serow;esendere
BR-CHZ|IR|border|0|چذابه;chazabeh
BR-BLS|IR|border|0|بیله سوار;bileh savar
TRMER|TR|port|1|مرسین;mersin;мерсин*
TRIST|TR|city|1|استانبول;استامبول;istanbul;i̇stanbul;стамбул*;اسطنبول
TRIZM|TR|port|0|ازمیر;izmir;измир*
TRANK|TR|city|0|آنکارا;ankara;анкар*
TRTZX|TR|port|0|ترابزون;trabzon;трабзон*
TRVAN|TR|city|0|وان!;van!
TRDGB|TR|border|0|دوغوبایزید;doğubayazıt;dogubayazit
TRERZ|TR|city|0|ارزروم;erzurum
AEJEA|AE|port|1|جبل علی;jebel ali;jabal ali;джебель-али*;جبل علي
AEDXB|AE|city|1|دبی;dubai;дуба*;دبي
AESHJ|AE|city|1|شارجه;sharjah;шардж*;الشارقة
AEAUH|AE|city|1|ابوظبی;abu dhabi;абу-даби;أبوظبي
CNSHA|CN|port|1|شانگهای;shanghai;шанха*
CNNGB|CN|port|1|نینگبو;ningbo;нинбо
CNTAO|CN|port|1|چینگدائو;qingdao;циндао
CNSZX|CN|port|1|شنژن;shenzhen;шэньчжэн*
CNTSN|CN|port|1|تیانجین;tianjin;тяньцзин*
CNGZG|CN|port|0|گوانگژو;guangzhou;гуанчжоу
CNURC|CN|city|0|ارومچی;urumqi;урумчи
CNSIA|CN|city|0|شیان!;xian;xi'an;сиань
CNYIW|CN|city|0|ییوو;yiwu
RUMOW|RU|city|1|مسکو;moscow;москв*;moskova
RULED|RU|port|1|سن پترزبورگ;سنت پترزبورگ;saint petersburg;st petersburg;st. petersburg;санкт-петербург*;петербург*
RUASF|RU|port|1|آستاراخان;آستراخان;astrakhan;астрахан*;astrahan
RUMCX|RU|port|1|ماخاچ قلعه;makhachkala;махачкал*;mahaçkale
RUOLY|RU|port|0|بندر اولیا;olya port;порт оля
RUNVS|RU|port|0|نووروسیسک;novorossiysk;новороссийск*
RUKZN|RU|city|0|کازان;kazan;казан*
RUVOG|RU|city|0|ولگوگراد;volgograd;волгоград*
RUKUF|RU|city|0|سامارا;samara;самар*
RUSVX|RU|city|0|یکاترینبورگ;yekaterinburg;екатеринбург*
RUKRR|RU|city|0|کراسنودار;krasnodar;краснодар*
RUROV|RU|city|0|روستوف;rostov;ростов*
KZALA|KZ|city|1|آلماتی;almaty;алмат*
KZSCO|KZ|port|0|آکتائو;aktau;актау
KZNQZ|KZ|city|0|آستانه!;astana;астан*
UZTAS|UZ|city|1|تاشکند;tashkent;ташкент*;taşkent
UZSKD|UZ|city|0|سمرقند;samarkand;самарканд*
TMASB|TM|city|1|عشق آباد;ashgabat;ashkhabad;ашхабад*;aşgabat
TMKRW|TM|port|0|ترکمن باشی;turkmenbashi;туркменбаши
TJDYU|TJ|city|0|دوشنبه!;dushanbe;душанбе
KGFRU|KG|city|0|بیشکک;bishkek;бишкек*
AZBAK|AZ|city|1|باکو;baku;баку;bakü
AMEVN|AM|city|1|ایروان;yerevan;ереван*
GETBS|GE|city|1|تفلیس;tbilisi;тбилиси
GEPTI|GE|port|1|پوتی;poti;поти
AFKBL|AF|city|1|کابل!;kabul;кабул*
AFHEA|AF|city|1|هرات;herat;герат*
AFMZR|AF|city|0|مزار شریف;mazar-i-sharif;mazar sharif
AFKDH|AF|city|0|قندهار;kandahar
IQBSR|IQ|port|1|بصره;basra;basrah;басра;البصرة
IQUQR|IQ|port|0|ام القصر;umm qasr;أم قصر
IQBGW|IQ|city|1|بغداد;baghdad;багдад*
IQEBL|IQ|city|1|اربیل;erbil;arbil;эрбил*;أربيل
IQISU|IQ|city|0|سلیمانیه;sulaymaniyah;السليمانية
IQNJF|IQ|city|0|نجف;najaf;النجف
IQKRB|IQ|city|0|کربلا;karbala;كربلاء
PKKHI|PK|port|1|کراچی;karachi;карачи
PKGWD|PK|port|0|گوادر;gwadar
INNSA|IN|port|1|نهاوا شوا;nhava sheva;jnpt
INMUN|IN|port|1|موندرا;mundra
INBOM|IN|city|0|بمبئی;mumbai;bombay;мумба*
OMSOH|OM|port|1|صحار;sohar
OMMCT|OM|city|1|مسقط;muscat
QADOH|QA|city|1|دوحه;doha;الدوحة
SAJED|SA|port|1|جده;jeddah;جدة
SADMM|SA|port|1|دمام;dammam;الدمام
DEHAM|DE|port|1|هامبورگ;hamburg;гамбург*
NLRTM|NL|port|1|روتردام;rotterdam;роттердам*
BYMSQ|BY|city|1|مینسک;minsk;минск*
UAODS|UA|port|1|اودسا;odessa;odesa;одесс*
SYLTK|SY|port|0|لاذقیه;latakia;اللاذقية
LBBEY|LB|city|0|بیروت;beirut;بيروت
IR|IR|country|1|ایران;iran;иран*;i̇ran;إيران
TR|TR|country|1|ترکیه;turkey;türkiye;turkiye;турци*;تركيا
RU|RU|country|1|روسیه;russia;росси*;rusya;روسيا
CN|CN|country|1|چین;china;китай*;çin;الصين
AE|AE|country|1|امارات;uae;emirates;оаэ;эмират*;الإمارات
IQ|IQ|country|1|عراق;iraq;ирак*;irak;العراق
AF|AF|country|1|افغانستان;afghanistan;афганистан*;afganistan
PK|PK|country|1|پاکستان;pakistan;пакистан*
AZ|AZ|country|1|جمهوری آذربایجان;azerbaijan;азербайджан*;azerbaycan
AM|AM|country|1|ارمنستان;armenia;армени*;ermenistan
GE|GE|country|1|گرجستان;georgia;грузи*;gürcistan
TM|TM|country|1|ترکمنستان;turkmenistan;туркменистан*;türkmenistan
UZ|UZ|country|1|ازبکستان;uzbekistan;узбекистан*;özbekistan
KZ|KZ|country|1|قزاقستان;kazakhstan;казахстан*;kazakistan
TJ|TJ|country|1|تاجیکستان;tajikistan;таджикистан*
KG|KG|country|1|قرقیزستان;kyrgyzstan;киргизи*;кыргызстан*
IN|IN|country|1|هندوستان;هند!;india;инди*;hindistan;الهند
OM|OM|country|1|عمان!;oman;оман*
QA|QA|country|1|قطر;qatar;катар*;katar
SA|SA|country|1|عربستان;saudi arabia;саудовск*;السعودية
SY|SY|country|1|سوریه;syria;сири*;suriye;سوريا
DE|DE|country|1|آلمان;germany;германи*;almanya
BY|BY|country|1|بلاروس;belarus;беларус*
UA|UA|country|1|اوکراین;ukraine;украин*
"""

COMMODITIES = r"""
polyethylene|3901|پلی اتیلن;گرانول پلی اتیلن;polyethylene;hdpe;ldpe;lldpe;полиэтилен*;polietilen
polypropylene|3902|پلی پروپیلن;polypropylene;полипропилен*;polipropilen
pvc|3904|پی وی سی;pvc;пвх;پلی وینیل کلراید
granules|39|گرانول;granule;granules;гранул*;granül
methanol|290511|متانول;methanol;метанол*;metanol;ميثانول
urea|310210|اوره;urea;карбамид*;мочевин*;üre;يوريا
fertilizer|31|کود شیمیایی;کود!;fertilizer;fertiliser;удобрени*;gübre;سماد
cement|2523|سیمان;cement;цемент*;çimento;اسمنت
clinker|252310|کلینکر;clinker;клинкер*;klinker
bitumen|2713|قیر;bitumen;asphalt;битум*;bitüm;بيتومين
steel_billet|7207|شمش فولاد;بیلت;billet;steel billet;заготовк*;kütük
rebar|7214|میلگرد;rebar;арматур*;inşaat demiri
steel_sheet|7208|ورق فولادی;ورق گرم;ورق سرد;steel sheet;hot rolled coil;hrc;листовая сталь;рулонная сталь
steel|72|فولاد;آهن آلات;steel;сталь;металлопрокат*;çelik;حديد
iron_ore|2601|سنگ آهن;iron ore;железная руда;demir cevheri
pellet|260112|گندله;iron ore pellets;окатыш*;pelet
copper_cathode|7403|کاتد مس;مس کاتد;copper cathode;катодная медь;bakır katot
copper|74|مس!;copper;медь;bakır;نحاس
zinc|7901|شمش روی;zinc ingot;zinc;цинк*;çinko
aluminium|7601|آلومینیوم;شمش آلومینیوم;aluminium;aluminum;алюмини*;alüminyum
sulfur|2503|گوگرد;sulfur;sulphur;сера;kükürt;كبريت
coke|2704|کک!;coke;кокс*
dates|080410|خرما;date fruit;dates fruit;финик*;hurma;تمر
pistachio|080251|پسته;pistachio;pistachios;фисташк*;fıstık;فستق
saffron|091020|زعفران;saffron;шафран*;safran
raisins|080620|کشمش;raisins;изюм*;kuru üzüm;زبيب
fruit|08|میوه;میوه تازه;سیب درختی;پرتقال;کیوی;fruit;fresh fruit;apples;фрукт*;яблок*;meyve;فواكه
vegetables|07|صیفی جات;گوجه فرنگی;سیب زمینی;پیاز;vegetables;tomato;tomatoes;potato;potatoes;onion;овощ*;картофел*;томат*;sebze;خضار
wheat|1001|گندم;wheat;пшениц*;buğday;قمح
corn|1005|ذرت;corn;maize;кукуруз*;mısır;ذرة
barley|1003|جو!;barley;ячмен*;arpa;شعير
soybean|1201|سویا;soybean;soybeans;soya;соя;сои
sugar|1701|شکر;sugar;сахар*;şeker;سكر
vegetable_oil|1512|روغن خوراکی;روغن نباتی;vegetable oil;sunflower oil;подсолнечн*;растительное масло;ayçiçek yağı;زيت
rice|1006|برنج;rice;рис;pirinç;أرز
tiles|6907|کاشی و سرامیک;کاشی;سرامیک;tiles;ceramic tiles;плитк*;керамическ*;seramik;fayans
glass|7005|شیشه;glass;стекло;cam!;زجاج
paper|4802|کاغذ;paper;бумаг*;kağıt
wood|4407|الوار;چوب;timber;lumber;лесоматериал*;пиломатериал*;древесин*;kereste;خشب
machinery|84|ماشین آلات;machinery;оборудовани*;станок*;makine;آلات
auto_parts|8708|قطعات خودرو;لوازم یدکی;auto parts;spare parts;автозапчаст*;запчаст*;yedek parça
vehicles|8703|خودرو سواری;passenger cars;легковые автомобили;otomobil
tires|4011|لاستیک;تایر;tires;tyres;шины;lastik;إطارات
home_appliances|8418|لوازم خانگی;home appliances;бытовая техника;beyaz eşya
electronics|85|لوازم الکترونیکی;electronics;электроник*;elektronik
textiles|5208|پارچه;منسوجات;textile;textiles;fabric;ткан*;текстил*;kumaş;tekstil;قماش
carpets|5701|فرش;carpet;carpets;rugs;ковр*;halı;سجاد
medicine|3004|دارو;medicine;pharmaceuticals;лекарств*;медикамент*;ilaç;أدوية
chemicals|28|مواد شیمیایی;chemicals;химическ*;kimyasal;كيماويات
lpg|271112|ال پی جی;گاز مایع;lpg;сжиженный газ
fuel|2710|گازوئیل;نفت گاز;diesel;gasoil;дизел*;топлив*;mazot
furniture|9403|مبلمان;furniture;мебел*;mobilya;أثاث
pipes|7304|لوله;pipe;pipes;труб*;boru;أنابيب
cotton|5201|پنبه;cotton;хлопок*;pamuk;قطن
"""


def _key(s: str) -> str:
    return re.sub(r"[\s\u200c'\-.]", "", s)


# ---------------------------------------------------------------- افزوده v2.6
# از بررسی ۱۱٬۶۹۷ پست واقعی مخزن kashf (کانال‌های asanbar، bijack، bargostar، shahabtir، Transport_iran):
# شهرهای مبدأ/مقصد پرتکرار ایران، گذرگاه‌های مرزی زمینی و شهرهای طرف خارجی مرز (ترکیه، عراق، نخجوان).
# همه با پرچم LOCODE=0؛ پیش از تولید با فهرست رسمی تطبیق شوند.
EXTRA_PLACES = r"""
BR-CHZ|IR|border|0|چزابه;chazzabeh
BR-SKS|IR|border|0|شیخ صالح;sheikh saleh
BR-KHS|IR|border|0|خسروی;khosravi
BR-SMR|IR|border|0|سومار;sumar
BR-KLH|IR|border|0|کیله!;kileh
BR-MHR|IR|border|0|ماهیرود;میل 78;میل78;mahirud;mil 78
BR-BJG|IR|border|0|باجگیران;bajgiran
BR-RMD|IR|border|0|ریمدان;rimdan
BR-PLD|IR|border|0|پلدشت;poldasht
IQ-HJO|IQ|border|0|حاج عمران;حاجی عمران;haji omaran;hajj omran
TR-ESD|TR|border|0|اسن دره;esendere
TR-GRB|TR|border|0|گوربولاغ;gürbulak!
IQ-KLR|IQ|city|0|کلار;kalar
IQ-DHK|IQ|city|0|دهوک;duhok;dohuk
IQ-ZKH|IQ|city|0|زاخو;zakho
IQ-KRK|IQ|city|0|کرکوک;kirkuk
IQ-RNY|IQ|city|0|رانیه;ranya
IQ-PNJ|IQ|city|0|پنجوین;penjwen
IQ-HLB|IQ|city|0|حلبچه;halabja
IQ-AMR|IQ|city|0|العماره;عماره;amarah
IQ-KRB|IQ|city|0|کربلا;karbala
IQ-NJF|IQ|city|0|نجف!;najaf
TR-YKS|TR|city|0|یوکساکوا;یوکسکوا;یوکسک اوا;yüksekova;yuksekova
TR-BTM|TR|city|0|باتمان;batman
TR-SRT|TR|city|0|سیرت!;siirt
TR-DYB|TR|city|0|دیاربکر;دیار بکر;diyarbakir;diyarbakır
TR-GZT|TR|city|0|غازی عنتاب;غازیانتپ;عنتاب;انتب;gaziantep;antep
TR-GBZ|TR|city|0|گبزه;قبضه!;gebze
TR-ANT|TR|city|0|آنتالیا;antalya
TR-ADN|TR|city|0|آدانا;adana
TR-KNY|TR|city|0|قونیه;konya
TR-KYS|TR|city|0|قیصریه;kayseri
TR-BRS|TR|city|0|بورسا;bursa
TR-TRB|TR|city|0|ترابزون;trabzon
TR-ERZ|TR|city|0|ارزروم;erzurum
TR-HKR|TR|city|0|هکاری;hakkari
TR-SMS|TR|city|0|سامسون;samsun
TR-ISK|TR|city|0|اسکندرون;iskenderun
TR-KCL|TR|city|0|کوجالی;ازمیت;kocaeli;izmit
TR-MLT|TR|city|0|ملاطیه;malatya
TR-AGR|TR|city|0|آغری;agri;ağrı
TR-IGD|TR|city|0|ایغدیر;igdir;iğdır
AZ-NAK|AZ|city|0|نخجوان;nakhchivan;naxçıvan
PK-UET|PK|city|0|کویته;quetta
IR-AZS|IR|city|0|آذرشهر;azarshahr
IR-AQQ|IR|city|0|آق قلا;آققلا;aq qala
IR-SHV|IR|city|0|شیروان;shirvan
IR-KHR|IR|city|0|خورموج;khormuj
IR-BRG|IR|city|0|بروجن;borujen
IR-MRD|IR|city|0|مرند;marand
IR-KHY|IR|city|0|خوی;khoy
IR-MAK|IR|city|0|ماکو;maku
IR-MHB|IR|city|0|مهاباد;mahabad
IR-BUK|IR|city|0|بوکان;bukan
IR-SAQ|IR|city|0|سقز;saqqez
IR-SDJ|IR|city|0|سنندج;sanandaj
IR-MRV|IR|city|0|مریوان;marivan
IR-BNE|IR|city|0|بانه;baneh
IR-PIR|IR|city|0|پیرانشهر;piranshahr
IR-SRD|IR|city|0|سردشت;sardasht
IR-OSH|IR|city|0|اشنویه;oshnavieh
IR-NAQ|IR|city|0|نقده;naqadeh
IR-MDB|IR|city|0|میاندوآب;miandoab
IR-BNB|IR|city|0|بناب;bonab
IR-MRG|IR|city|0|مراغه;maragheh
IR-MYN|IR|city|0|میانه!;mianeh
IR-ABH|IR|city|0|ابهر;abhar
IR-TAK|IR|city|0|تاکستان;takestan
IR-HMD|IR|city|0|همدان;hamedan;hamadan
IR-MLY|IR|city|0|ملایر;malayer
IR-NHV|IR|city|0|نهاوند;nahavand
IR-BRJ|IR|city|0|بروجرد;borujerd
IR-KHA|IR|city|0|خرم آباد;خرمآباد;khorramabad
IR-ILM|IR|city|0|ایلام;ilam
IR-DZF|IR|city|0|دزفول;dezful
IR-SHU|IR|city|0|شوشتر;shushtar
IR-BHB|IR|city|0|بهبهان;behbahan
IR-ABD|IR|city|0|آبادان;abadan
IR-GCH|IR|city|0|گچساران;دوگنبدان;gachsaran
IR-YSJ|IR|city|0|یاسوج;yasuj
IR-SHK|IR|city|0|شهرکرد;shahrekord
IR-KSN|IR|city|0|کاشان;kashan
IR-SAV|IR|city|0|ساوه;saveh
IR-ADB|IR|city|0|اردبیل;ardabil
IR-KHL|IR|city|0|خلخال;khalkhal
IR-GRG|IR|city|0|گرگان;gorgan
IR-GNB|IR|city|0|گنبد کاووس;گنبدکاووس;gonbad
IR-BJN|IR|city|0|بجنورد;bojnurd
IR-QCH|IR|city|0|قوچان;quchan
IR-NSH|IR|city|0|نیشابور;neyshabur
IR-SBZ|IR|city|0|سبزوار;sabzevar
IR-TRH|IR|city|0|تربت حیدریه;torbat heydarieh
IR-TRJ|IR|city|0|تربت جام;torbat jam
IR-TYB|IR|city|0|تایباد;taybad
IR-KHF|IR|city|0|خواف;khaf
IR-BJD|IR|city|0|بیرجند;birjand
IR-ZBL|IR|city|0|زابل;zabol
IR-KHH|IR|city|0|خاش;khash
IR-SRV|IR|city|0|سراوان!;saravan
IR-IRS|IR|city|0|ایرانشهر;iranshahr
IR-JRF|IR|city|0|جیرفت;jiroft
IR-RFS|IR|city|0|رفسنجان;rafsanjan
IR-MNB|IR|city|0|میناب;minab
IR-HSG|IR|city|0|هشتگرد;hashtgerd
IR-VRM|IR|city|0|ورامین;varamin
IR-PKD|IR|city|0|پاکدشت;pakdasht
IR-SHR|IR|city|0|شهریار;shahriar
IR-ISL|IR|city|0|اسلامشهر;eslamshahr
IR-QRC|IR|city|0|قرچک;qarchak
IR-PSH|IR|city|0|پیشوا;pishva
IR-RBK|IR|city|0|رباط کریم;robat karim
IR-NZB|IR|city|0|نظرآباد;نظر آباد;nazarabad
IR-BZH|IR|city|0|بوئین زهرا;بویین زهرا;buin zahra
IR-SFD|IR|city|0|صفادشت;safadasht
IR-KHZ|IR|city|0|کهریزک;kahrizak
IR-MLR|IR|city|0|ملارد;malard
IR-ESH|IR|city|0|اشتهارد;eshtehard
IR-ABY|IR|city|0|آبیک;abyek
IR-BBL|IR|city|0|بابل;babol
IR-BBS|IR|city|0|بابلسر;babolsar
IR-AML|IR|city|0|آمل;amol
IR-QSH|IR|city|0|قائمشهر;قائم شهر;qaemshahr
IR-BHS|IR|city|0|بهشهر;behshahr
IR-CHL|IR|city|0|چالوس;chalus
IR-TNK|IR|city|0|تنکابن;tonekabon
IR-RMS|IR|city|0|رامسر;ramsar
IR-LHJ|IR|city|0|لاهیجان;lahijan
IR-LNG|IR|city|0|لنگرود;langarud
IR-RDS|IR|city|0|رودسر;rudsar
IR-TLS|IR|city|0|تالش;talesh
IR-BTK|IR|port|0|بندر ترکمن;bandar torkaman
IR-SHD|IR|city|0|شاهرود;shahrud
IR-DMG|IR|city|0|دامغان;damghan
IR-GMS|IR|city|0|گرمسار;garmsar
IR-FSA|IR|city|0|فسا;fasa
IR-JHR|IR|city|0|جهرم;jahrom
IR-MVD|IR|city|0|مرودشت;marvdasht
IR-DRB|IR|city|0|داراب;darab
IR-KZR|IR|city|0|کازرون;kazerun
IR-GRS|IR|city|0|گراش;gerash
IR-ESB|IR|city|0|استهبان;estahban
IR-BRZ|IR|city|0|برازجان;borazjan
IR-GNV|IR|port|0|بندر گناوه;بندرگناوه;گناوه;genaveh
IR-JSK|IR|port|0|بندر جاسک;بندرجاسک;جاسک;jask
IR-DYL|IR|port|0|بندر دیلم;deylam
IR-KNG|IR|port|0|کنگان;kangan
IR-ARD|IR|city|0|اردکان;ardakan
IR-BFQ|IR|city|0|بافق;bafq
IR-NJB|IR|city|0|نجف آباد;نجفآباد;najafabad
IR-KHS|IR|city|0|خمینی شهر;khomeini shahr
IR-SHS|IR|city|0|شاهین شهر;shahin shahr
IR-FLV|IR|city|0|فلاورجان;falavarjan
IR-GLP|IR|city|0|گلپایگان;golpayegan
IR-MHL|IR|city|0|محلات;mahallat
IR-KHM|IR|city|0|خمین;khomein
IR-QRV|IR|city|0|قروه;qorveh
IR-KNV|IR|city|0|کنگاور;kangavar
IR-SPZ|IR|city|0|سرپل ذهاب;sarpol zahab
IR-QSS|IR|city|0|قصر شیرین;qasr shirin
IR-PAV|IR|city|0|پاوه;paveh
IR-JVN|IR|city|0|جوانرود;javanrud
IR-KDT|IR|city|0|کوهدشت;kuhdasht
IR-ALG|IR|city|0|الیگودرز;aligudarz
IR-AHR|IR|city|0|اهر!;ahar
IR-SBS|IR|city|0|شبستر;shabestar
IR-SLM|IR|city|0|سلماس;salmas
IR-PRS|IR|city|0|پارس آباد;parsabad
IR-ESF|IR|city|0|اسفراین;esfarayen
IR-KSM|IR|city|0|کاشمر;kashmar
IR-GNA|IR|city|0|گناباد;gonabad
IR-MSJ|IR|city|0|مسجد سلیمان;masjed soleyman
IR-AND|IR|city|0|اندیمشک;andimeshk
IR-AZD|IR|city|0|آزادشهر;azadshahr
IR-KLD|IR|city|0|کلاردشت;kelardasht
IR-DRC|IR|city|0|درچه;dorcheh
IR-KMS|IR|city|0|کمال شهر;kamalshahr
IR-AAS|IR|city|0|آستانه اشرفیه;astaneh ashrafiyeh
IR-JYB|IR|city|0|جویبار;juybar
UZ-ADJ|UZ|city|0|اندیجان;andijan
UZ-NMN|UZ|city|0|نمنگان;namangan
TJ|TJ|country|1|تاجیک
UZ|UZ|country|1|ازبک
TR|TR|country|1|ترک!
"""


def _extra_file() -> str:
    """data/gazetteer_extra.txt (یا مسیر FREIGHTMVP_GAZ_EXTRA) با همان قالب؛ برای افزودن بدون تغییر کد."""
    import os
    p = os.environ.get("FREIGHTMVP_GAZ_EXTRA") or os.path.join("data", "gazetteer_extra.txt")
    try:
        with open(p, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


class Gazetteer:
    def __init__(self, places_txt=PLACES, commodities_txt=COMMODITIES, extra_txt=None):
        self.places, self.commodities = {}, {}
        self._pname, self._cname = {}, {}
        ppat, cpat = [], []
        for line in places_txt.strip().splitlines():
            code, cc, kind, ver, names = line.split("|")
            self.places[code] = {"code": code, "country": cc, "kind": kind,
                                 "locode_verified": ver == "1", "name": names.split(";")[0].rstrip("!*")}
            self._add(names, code, self._pname, ppat)
        # مکان‌های افزوده از داده واقعی کانال‌ها (v2.6) + فایل اختیاری data/gazetteer_extra.txt
        # کد موجود = فقط افزودن نام مترادف؛ نامی که قبلاً به کد دیگری نگاشت شده نادیده گرفته می‌شود.
        for line in (EXTRA_PLACES + "\n" + (extra_txt if extra_txt is not None else _extra_file())).strip().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line.count("|") != 4:
                continue
            code, cc, kind, ver, names = line.split("|")
            if code not in self.places:
                self.places[code] = {"code": code, "country": cc, "kind": kind,
                                     "locode_verified": ver == "1", "name": names.split(";")[0].rstrip("!*")}
            keep = [nm for nm in names.split(";") if nm.strip() and
                    _key(norm_text(nm.strip().rstrip("!").rstrip("*"))) not in self._pname]
            if keep:
                self._add(";".join(keep), code, self._pname, ppat)
        for line in commodities_txt.strip().splitlines():
            key, hs, names = line.split("|")
            self.commodities[key] = {"key": key, "hs_prefix": hs, "name": names.split(";")[0]}
            self._add(names, key, self._cname, cpat)
        self._pre = self._compile(ppat)
        self._cre = self._compile(cpat)

    @staticmethod
    def _add(names, code, table, pats):
        for nm in names.split(";"):
            nm = nm.strip()
            if not nm:
                continue
            amb = nm.endswith("!")
            nm = nm.rstrip("!")
            stem = nm.endswith("*")
            base = norm_text(nm.rstrip("*"))
            table[_key(base)] = (code, amb, stem)
            pats.append(kw(base) + (r"\w{0,4}" if stem else ""))

    @staticmethod
    def _compile(pats):
        pats = sorted(set(pats), key=len, reverse=True)
        return re.compile(r"(?<!\w)(?:" + "|".join(pats) + r")(?!\w)")

    def _resolve(self, text, table):
        k = _key(text)
        if k in table:
            return table[k]
        for cut in range(1, 5):  # ریشه + پسوند دستوری
            if len(k) - cut < 2:
                break
            hit = table.get(k[:-cut])
            if hit and hit[2]:
                return hit
        return None

    def find_places(self, t: str):
        out = []
        for m in self._pre.finditer(t):
            hit = self._resolve(m.group(0), self._pname)
            if hit:
                out.append({**self.places[hit[0]], "ambiguous": hit[1], "s": m.start(), "e": m.end()})
        return out

    def find_commodities(self, t: str):
        out = []
        for m in self._cre.finditer(t):
            hit = self._resolve(m.group(0), self._cname)
            if hit:
                out.append({**self.commodities[hit[0]], "ambiguous": hit[1], "s": m.start(), "e": m.end()})
        return out

    def lookup_place(self, text: str):
        found = self.find_places(norm_text(text))
        return found[0] if found else None

    def lookup_commodity(self, text: str):
        found = self.find_commodities(norm_text(text))
        return found[0] if found else None


GAZ = Gazetteer()
