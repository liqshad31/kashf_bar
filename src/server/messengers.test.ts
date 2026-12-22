import { describe, expect, it } from "vitest";
import {
  parseBalePreview,
  parseBaleProfile,
  parseCount,
  parseEitaaPage,
  parseRubikaProfile,
} from "./messengers";

describe("messenger public web parsers", () => {
  it("parses Persian and Latin counts with units", () => {
    expect(parseCount("۹.۶ هزار")).toBe(9600);
    expect(parseCount("37.4هزار دنبال‌کننده")).toBe(37400);
    expect(parseCount("64,667 مشترک")).toBe(64667);
    expect(parseCount("2.3M")).toBe(2300000);
    expect(parseCount("")).toBeNull();
  });

  it("parses a Bale public channel profile", () => {
    const html = `<!DOCTYPE html><html><head>
      <title>بله | کانال سامانه اعلام بار بی تا بار</title>
      <meta name="description" content="کانال رسمی بی‌تا بار برای رانندگان">
      </head><body><div>دانلود «بله»س۹.۶ هزار عضو</div>
      <script>self.__next_f.push([1,"ignored"])</script></body></html>`;
    const profile = parseBaleProfile(html);
    expect(profile).not.toBeNull();
    expect(profile!.title).toBe("سامانه اعلام بار بی تا بار");
    expect(profile!.subscribers).toBe(9600);
    expect(profile!.description).toContain("کانال رسمی");
    expect(parseBaleProfile("<html><title>بله</title><body></body></html>")).toBeNull();
  });

  it("parses Bale public preview posts with timestamps and links", () => {
    const published = 1790689200572;
    const html = `<html><head><title>بله | کانال سامانه اعلام بار بی تا بار</title></head><body>
      <div data-sid="6621102609253801573-${published}" class="MessageItem_messageWrapper__E9ZFU ChatWrapper_messageBlock__Wrs5L">
        <div class="Text_text__Um9IF">بار ۲۵ تن میلگرد از اصفهان به بندرعباس</div>
        <div class="Text_text__Um9IF">تماس https://ble.ir/example</div>
        <a href="https://ble.ir/elambarbitabar">کانال</a>
        <img src="https://cdn.example/pic.jpg" />
      </div>
      <div data-sid="-354071509712354294-1792229400902" class="MessageItem_messageWrapper__E9ZFU">
        <div class="Text_text__Um9IF">پیام دوم</div>
      </div>
    </body></html>`;
    const page = parseBalePreview(html, "elambarbitabar");
    expect(page.title).toBe("سامانه اعلام بار بی تا بار");
    expect(page.posts).toHaveLength(2);
    const first = page.posts[0];
    expect(first.postId).toBe("6621102609253801573");
    expect(first.published).toBe(published);
    expect(first.text).toContain("میلگرد");
    expect(first.url).toBe(
      `https://ble.ir/elambarbitabar/6621102609253801573/${published}`,
    );
    expect(first.links).toContain("https://ble.ir/elambarbitabar");
    expect(first.media).toContain("https://cdn.example/pic.jpg");
    expect(first.mediaType).toBe("photo");
    expect(page.posts[1].postId).toBe("-354071509712354294");
  });

  it("parses an Eitaa channel page with pagination fields", () => {
    const html = `<html><head><title>ایتا - بزرگ‌ترین کانال کامیون داران</title></head><body>
      <div class="etme_channel_info_header_title">بزرگ‌ترین کانال کامیون داران</div>
      <div class="etme_channel_info_counter"><span>37.4هزار دنبال‌کننده</span></div>
      <div class="etme_page_description">کانال رانندگان ایران</div>
      <div class="js-widget_message_wrap">
        <div class="js-widget_message" data-post="ranandegan_iran/47879">
          <a class="etme_widget_message_photo_wrap" style="background-image:url('https://cdn.example/e1.jpg')"></a>
          <div class="js-message_text">سلام<br>۹۰۰ کیلو ورق آهن از اصفهان به یزد<br>تماس ۰۹۹۳۷۲۳۷۰۲۵</div>
          <div class="etme_widget_message_footer">
            <span class="etme_widget_message_views">1.2هزار</span>
            <a class="etme_widget_message_date"><time class="time" datetime="2026-12-19T08:36:32+00:00">08:36</time></a>
          </div>
          <div class="etme_widget_message_author">بزرگ‌ترین کانال کامیون داران</div>
        </div>
      </div>
      <div class="js-widget_message_wrap">
        <div class="js-widget_message" data-post="ranandegan_iran/47880">
          <div class="js-message_text">پیام دوم #بار</div>
          <time datetime="2026-12-19T09:22:53+00:00">09:22</time>
        </div>
      </div>
    </body></html>`;
    const page = parseEitaaPage(html, "ranandegan_iran");
    expect(page.title).toBe("بزرگ‌ترین کانال کامیون داران");
    expect(page.subscribers).toBe(37400);
    expect(page.description).toBe("کانال رانندگان ایران");
    expect(page.posts).toHaveLength(2);
    const first = page.posts[0];
    expect(first.postId).toBe("47879");
    expect(first.published).toBe(Date.parse("2026-12-19T08:36:32+00:00"));
    expect(first.text).toContain("اصفهان");
    expect(first.text).toContain("\n");
    expect(first.url).toBe("https://eitaa.com/s/ranandegan_iran/47879");
    expect(first.views).toBe(1200);
    expect(first.media).toContain("https://cdn.example/e1.jpg");
    expect(page.posts[1].hashtags).toContain("#بار");
  });

  it("parses a Rubika public profile and rejects missing pages", () => {
    const html = `<html><body><div class="wrapper"><section class="main">
      <div class="banner"><img src="https://scs.example/avatar.jpg" class="dialog-avatar">
        <div class="user-caption"><span class="user-title">خبرهای فوری مهم</span>
        <span class="user-last-message">64,667 مشترک </span></div>
      </div>
      <div class="container"><div class="l-title">خبرهای فوری مهم</div>
      <div class="l-desc">فوری‌ترین خبرهای ایران و جهان</div></div>
    </section></div></body></html>`;
    const profile = parseRubikaProfile(html);
    expect(profile).not.toBeNull();
    expect(profile!.title).toBe("خبرهای فوری مهم");
    expect(profile!.subscribers).toBe(64667);
    expect(profile!.description).toBe("فوری‌ترین خبرهای ایران و جهان");
    expect(profile!.avatar).toBe("https://scs.example/avatar.jpg");
    expect(
      parseRubikaProfile(
        `<html><body><div class="page-error">صفحه مورد نظر یافت نشد</div></body></html>`,
      ),
    ).toBeNull();
  });
});
