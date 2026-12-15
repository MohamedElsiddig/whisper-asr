import { render } from "@testing-library/react";
import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";
import { LiveList } from "../components/Live";
import { LiveSession, subKey } from "../lib/liveSession";
import type { LiveSeg } from "../lib/liveWindow";

// #96: English subtitles under finished Live lines (POST /api/live/sessions/{sid}/translate is mocked).
const AR = ["حسنا لنبدأ", "البند الأول", "نحتاج قائمة", "لنحدد مراجعة", "سطر خامس", "سطر سادس", "سطر سابع", "سطر ثامن", "سطر تاسع"];
const seg = (i: number, final = true, text = AR[i]): LiveSeg => ({ start: i * 3, end: i * 3 + 2.5, text, speaker: null, final });

function setup(language = "ar") {
  let segs: LiveSeg[] = [];
  const translate: { body: { text: string; source: string | null }; resolve: (r: Response) => void }[] = [];
  let reply: ((body: { text: string }) => Response | Promise<Response>) | null = null; // null = hold the request
  const f = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const u = String(url);
    const json = (status: number, b: unknown) => new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
    if (u === "/api/live/sessions") return json(201, { session_id: "S1" });
    if (u.includes("/audio")) return json(200, { segments: segs, language: language === "auto" ? "ar" : language });
    if (u === "/api/live/sessions/S1/translate") {
      const body = JSON.parse(String(init!.body));
      if (reply) return reply(body);
      return new Promise<Response>((resolve) => translate.push({ body, resolve }));
    }
    return json(204, null);
  });
  const s = new LiveSession({ channels: 1, language, prompt: "", workerId: null }, () => 0, f as unknown as typeof fetch);
  const feed = async (next: LiveSeg[]) => {
    segs = next;
    s.send({ t0: 0, channels: [new Float32Array(160)] });
    await new Promise((r) => setTimeout(r, 10));
  };
  const calls = () => f.mock.calls.filter((c) => String(c[0]).endsWith("/translate"));
  const ok = (text: string) => new Response(JSON.stringify({ text, target: "en", source: "ar", model: "m" }), { status: 200 });
  const answer = async (i: number, text: string) => {
    translate[i].resolve(ok(text));
    await new Promise((r) => setTimeout(r, 10));
  };
  return { s, feed, calls, translate, answer, ok, setReply: (fn: typeof reply) => (reply = fn) };
}

describe("#96 live subtitles", () => {
  it("queues only newly final lines; shows Loading translator… first, then the English", async () => {
    const t = setup();
    t.s.setSubs(true);
    await t.s.start();
    await t.feed([seg(0, false)]); // a partial line is never sent
    expect(t.calls()).toHaveLength(0);
    await t.feed([seg(0)]);
    expect(t.translate.map((x) => x.body)).toEqual([{ text: AR[0], source: "ar" }]);
    expect(t.s.state.subs[subKey(seg(0))]).toBe("wait");
    await t.answer(0, "Okay, let's start.");
    expect(t.s.state.subs[subKey(seg(0))]).toBe("Okay, let's start.");
    await t.feed([seg(0), seg(1, false)]); // the same final line is not sent again
    expect(t.calls()).toHaveLength(1);
  });

  it("keeps one request in flight and merges the waiting lines; English under the last one", async () => {
    const t = setup();
    t.s.setSubs(true);
    await t.s.start();
    await t.feed([seg(0)]);
    await t.feed([seg(0), seg(1), seg(2), seg(3)]);
    expect(t.calls()).toHaveLength(1); // still waiting for the first answer
    await t.answer(0, "one");
    expect(t.translate[1].body.text).toBe(`${AR[1]} ${AR[2]} ${AR[3]}`);
    await t.answer(1, "merged");
    expect(t.s.state.subs).toEqual({ [subKey(seg(0))]: "one", [subKey(seg(3))]: "merged" });
  });

  it("with more than 6 waiting, the oldest are marked behind", async () => {
    const t = setup();
    t.s.setSubs(true);
    await t.s.start();
    await t.feed([seg(0)]);
    await t.feed(AR.map((_, i) => seg(i))); // 8 more finish while the first is in flight
    await t.answer(0, "one");
    expect(t.s.state.subs[subKey(seg(1))]).toBe("behind");
    expect(t.s.state.subs[subKey(seg(2))]).toBe("behind");
    expect(t.translate[1].body.text).toBe(AR.slice(3).join(" "));
  });

  it("409 pauses with the backend's message and stops sending; Retry resends the group", async () => {
    const t = setup();
    t.s.setSubs(true);
    await t.s.start();
    t.setReply(() => new Response(JSON.stringify({ error: "no text model chosen (System → Text & documents).", code: "no_text_model" }), { status: 409 }));
    await t.feed([seg(0)]);
    expect(t.s.state.subsPaused).toBe("no text model chosen (System → Text & documents).");
    expect(t.s.state.subs[subKey(seg(0))]).toBeUndefined(); // no "Loading translator…" under a paused line
    expect(t.s.state.status).toBe("live"); // Live carries on
    await t.feed([seg(0), seg(1)]);
    expect(t.calls()).toHaveLength(1);
    t.setReply((b) => t.ok(`EN:${b.text}`));
    t.s.retrySubs();
    await new Promise((r) => setTimeout(r, 10));
    expect(t.s.state.subsPaused).toBeNull();
    expect(t.calls().map((c) => JSON.parse(String(c[1]!.body)).text)).toEqual([AR[0], `${AR[0]} ${AR[1]}`]);
  });

  it("502 pauses too", async () => {
    const t = setup();
    t.s.setSubs(true);
    await t.s.start();
    t.setReply(() => new Response(JSON.stringify({ error: "LM Studio isn't running." }), { status: 502 }));
    await t.feed([seg(0)]);
    expect(t.s.state.subsPaused).toBe("LM Studio isn't running.");
  });

  it("a 200 with a bad body pauses with a message, and no Loading translator… is left behind", async () => {
    const t = setup();
    t.s.setSubs(true);
    await t.s.start();
    t.setReply(() => new Response("not json", { status: 200 }));
    await t.feed([seg(0)]);
    expect(t.s.state.subsPaused).toBe("the app sent a bad reply.");
    expect(t.s.state.subs[subKey(seg(0))]).toBeUndefined();
  });

  it("turning the switch Off then On clears the pause", async () => {
    const t = setup();
    t.s.setSubs(true);
    await t.s.start();
    t.setReply(() => new Response(JSON.stringify({ error: "LM Studio isn't running." }), { status: 502 }));
    await t.feed([seg(0)]);
    expect(t.s.state.subsPaused).toBe("LM Studio isn't running.");
    t.s.setSubs(false);
    t.s.setSubs(true);
    expect(t.s.state.subsPaused).toBeNull();
  });

  it("Retry skips lines that left the window, and sends nothing when none are left", async () => {
    const t = setup();
    t.s.setSubs(true);
    await t.s.start();
    t.setReply(() => new Response(JSON.stringify({ error: "LM Studio isn't running." }), { status: 502 }));
    await t.feed([seg(0)]);
    // the server replaces line 0 (new start, so a new key); the old key is no longer in the window
    await t.feed([{ ...seg(0), start: 0.3, text: "OK." }]);
    expect(t.s.state.lines.map((l) => l.start)).toEqual([0.3]);
    t.setReply((b) => t.ok(`EN:${b.text}`));
    t.s.retrySubs();
    await new Promise((r) => setTimeout(r, 10));
    expect(t.calls()).toHaveLength(1); // no empty request (it would 422 and loop on Retry)
    expect(t.s.state.subsPaused).toBeNull();
    expect(t.s.state.subs).toEqual({});

    const u = setup();
    u.s.setSubs(true);
    await u.s.start();
    u.setReply(() => new Response(JSON.stringify({ error: "LM Studio isn't running." }), { status: 502 }));
    await u.feed([seg(0), seg(1)]);
    await u.feed([{ ...seg(0), start: 0.3 }, seg(1)]); // line 0 replaced; its new key is queued too
    u.setReply((b) => u.ok(`EN:${b.text}`));
    u.s.retrySubs();
    await new Promise((r) => setTimeout(r, 10));
    expect(u.calls().map((c) => JSON.parse(String(c[1]!.body)).text)).toEqual([`${AR[0]} ${AR[1]}`, `${AR[1]} ${AR[0]}`]);
  });

  it("skips English sessions, Latin lines, and lines finished while the switch was off", async () => {
    const en = setup("en");
    en.s.setSubs(true);
    await en.s.start();
    await en.feed([seg(0, true, "hello there")]);
    expect(en.calls()).toHaveLength(0);

    const t = setup();
    await t.s.start();
    await t.feed([seg(0)]); // switch off: no request, and no backfill when it goes on
    t.s.setSubs(true);
    await t.feed([seg(0), seg(1, true, "OK, thanks."), seg(2)]);
    expect(t.translate.map((x) => x.body.text)).toEqual([AR[2]]);
  });

  it("renders the English with lang/dir, a pending line in italics, and nothing under a partial line", () => {
    const lines = [seg(0), seg(1), seg(2, false)];
    const subs = { [subKey(seg(0))]: "Okay.", [subKey(seg(1))]: "behind", [subKey(seg(2))]: "never" };
    const { container } = render(createElement(LiveList, { lines, marks: [], two: false, language: "ar", subs }));
    const p = [...container.querySelectorAll("p.lsub")];
    expect(p.map((x) => [x.textContent, x.getAttribute("lang"), x.getAttribute("dir"), x.classList.contains("pending")])).toEqual([
      ["Okay.", "en", "ltr", false],
      ["not translated (behind)", "en", "ltr", true],
    ]);
  });
});
