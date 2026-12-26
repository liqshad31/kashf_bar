import { generateKeyPairSync, verify as verifySignature } from "node:crypto";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  decodeAuth,
  decryptData,
  encryptData,
  fetchRubikaAccountPosts,
  fetchRubikaBotPosts,
  passphrase,
  resetRubikaState,
  rubikaConfig,
} from "./rubika";

const AUTH = "abcdefghijklmnopqrstuvwxyzabcdef";
const KEY = "zabcdefgjklmnopqhijklmnorstuvwxy";
const realFetch = globalThis.fetch;

function clearEnv() {
  delete process.env.RUBIKA_BOT_TOKEN;
  delete process.env.RUBIKA_ACCOUNT_AUTH;
  delete process.env.RUBIKA_ACCOUNT_PRIVATE_KEY;
  delete process.env.RUBIKA_ACCOUNT_SESSION;
  delete process.env.RUBIKA_ACCOUNT_API_URL;
}

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Rubika optional credentials", () => {
  beforeEach(() => {
    clearEnv();
    resetRubikaState();
  });

  afterEach(() => {
    globalThis.fetch = realFetch;
    clearEnv();
    resetRubikaState();
  });

  it("stays unconfigured without a token or account session", () => {
    expect(rubikaConfig()).toEqual({ mode: "none" });
    process.env.RUBIKA_BOT_TOKEN = "test-bot-token";
    expect(rubikaConfig()).toEqual({ mode: "bot", token: "test-bot-token" });
    delete process.env.RUBIKA_BOT_TOKEN;
    process.env.RUBIKA_ACCOUNT_AUTH = AUTH;
    expect(rubikaConfig().mode).toBe("error");
    process.env.RUBIKA_ACCOUNT_PRIVATE_KEY = "key";
    expect(rubikaConfig()).toEqual({
      mode: "account",
      auth: AUTH,
      privateKey: "key",
    });
  });

  it("derives the Rubika passphrase and decoded auth", () => {
    expect(passphrase(AUTH)).toBe(KEY);
    expect(decodeAuth(AUTH)).toBe("gfedcbazyxwvutsrqponmlkjihgfedcb");
  });

  it("reads channel posts with an account session", async () => {
    const { publicKey, privateKey } = generateKeyPairSync("rsa", {
      modulusLength: 2048,
      publicKeyEncoding: { type: "spki", format: "pem" },
      privateKeyEncoding: { type: "pkcs8", format: "pem" },
    });
    process.env.RUBIKA_ACCOUNT_AUTH = AUTH;
    process.env.RUBIKA_ACCOUNT_PRIVATE_KEY = privateKey;
    process.env.RUBIKA_ACCOUNT_API_URL = "https://rubika.test/";
    const methods: string[] = [];
    globalThis.fetch = vi.fn(
      async (_input: RequestInfo | URL, init?: RequestInit) => {
        const body = JSON.parse(String(init?.body)) as Record<string, string>;
        expect(body.api_version).toBe("6");
        expect(body.auth).toBe(decodeAuth(AUTH));
        expect(
          verifySignature(
            "RSA-SHA256",
            Buffer.from(body.data_enc),
            publicKey,
            Buffer.from(body.sign, "base64"),
          ),
        ).toBe(true);
        const payload = decryptData(body.data_enc, KEY) as {
          method: string;
          input: Record<string, unknown>;
        };
        methods.push(payload.method);
        if (payload.method === "getObjectByUsername") {
          expect(payload.input).toEqual({ username: "testnews" });
          return jsonResponse({
            status: "OK",
            data_enc: encryptData(
              JSON.stringify({
                status: "OK",
                status_det: "OK",
                data: { channel: { channel_guid: "c0TESTGUID" } },
              }),
              KEY,
            ),
          });
        }
        if (payload.method === "getMessages") {
          expect(payload.input).toEqual({
            object_guid: "c0TESTGUID",
            sort: "FromMax",
            max_id: "",
            limit: 20,
          });
          return jsonResponse({
            status: "OK",
            data_enc: encryptData(
              JSON.stringify({
                status: "OK",
                status_det: "OK",
                data: {
                  messages: [
                    {
                      message_id: "102",
                      text: "بار ۱۰ تن سیب از مشهد به تهران https://example.com/a",
                      time: "1797757200",
                      is_edited: false,
                      file: { file_name: "photo.jpg" },
                    },
                    {
                      message_id: "101",
                      text: "#بار",
                      time: "1797750000",
                      is_edited: true,
                      file: { file_name: "doc.pdf" },
                    },
                  ],
                },
              }),
              KEY,
            ),
          });
        }
        throw new Error(`Unexpected method: ${payload.method}`);
      },
    ) as unknown as typeof fetch;

    const posts = await fetchRubikaAccountPosts("testnews");

    expect(methods).toEqual(["getObjectByUsername", "getMessages"]);
    expect(posts.map((post) => post.postId)).toEqual(["101", "102"]);
    expect(posts[0].published).toBe(1797750000000);
    expect(posts[0].url).toBe("https://rubika.ir/testnews/101");
    expect(posts[0].edited).toBe(true);
    expect(posts[0].hashtags).toContain("#بار");
    expect(posts[0].mediaType).toBe("file");
    expect(posts[1].mediaType).toBe("photo");
    expect(posts[1].links).toEqual(["https://example.com/a"]);
  });

  it("reads new channel posts through the bot token and keeps the offset", async () => {
    process.env.RUBIKA_BOT_TOKEN = "test-bot-token";
    const updatesBodies: Record<string, unknown>[] = [];
    let chatCalls = 0;
    globalThis.fetch = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const body = JSON.parse(String(init?.body || "{}")) as Record<
          string,
          unknown
        >;
        if (url.endsWith("/getUpdates")) {
          updatesBodies.push(body);
          return jsonResponse({
            status: "OK",
            next_offset_id: "offset-2",
            updates: [
              {
                type: "NewMessage",
                chat_id: "c0chat",
                new_message: {
                  message_id: "55",
                  text: "بار ۱۰ تن سیب از مشهد به تهران #بار",
                  time: "1797757200",
                  is_edited: true,
                  file: { file_name: "photo.jpg" },
                },
              },
            ],
          });
        }
        if (url.endsWith("/getChat")) {
          chatCalls += 1;
          expect(body).toEqual({ chat_id: "c0chat" });
          return jsonResponse({
            status: "OK",
            chat: {
              chat_id: "c0chat",
              chat_type: "Channel",
              title: "کانال تست",
              username: "testnews",
            },
          });
        }
        throw new Error(`Unexpected fetch: ${url}`);
      },
    ) as unknown as typeof fetch;

    const first = await fetchRubikaBotPosts("testnews", { force: true });
    expect(first).toHaveLength(1);
    expect(first[0].postId).toBe("55");
    expect(first[0].published).toBe(1797757200000);
    expect(first[0].url).toBe("https://rubika.ir/testnews/55");
    expect(first[0].author).toBe("کانال تست");
    expect(first[0].edited).toBe(true);
    expect(first[0].mediaType).toBe("photo");
    expect(first[0].hashtags).toContain("#بار");

    await fetchRubikaBotPosts("testnews", { force: true });
    expect(updatesBodies[0]).toEqual({ limit: 100 });
    expect(updatesBodies[1]).toEqual({ limit: 100, offset_id: "offset-2" });
    expect(chatCalls).toBe(1);
  });

  it("reports a rejected bot token without exposing it", async () => {
    process.env.RUBIKA_BOT_TOKEN = "secret-bot-token-value";
    globalThis.fetch = vi.fn(async () =>
      jsonResponse({ status: "INVALID_ACCESS" }),
    ) as unknown as typeof fetch;

    await expect(
      fetchRubikaBotPosts("testnews", { force: true }),
    ).rejects.toThrow("توکن بات روبیکا پذیرفته نشد.");
    try {
      await fetchRubikaBotPosts("testnews", { force: true });
    } catch (error) {
      expect(String(error)).not.toContain("secret-bot-token-value");
    }
  });
});
