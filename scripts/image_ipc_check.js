/** Offline checks for the actual Panorama image transport, with a fake clock. */
"use strict";

const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const rootDir = path.resolve(__dirname, "..");
const sourcePath = path.join(rootDir, "mod", "panorama", "scripts", "dlchat.js");
const source = fs.readFileSync(sourcePath, "utf8");
const bootTail = '\ttry { $.Schedule(0.3, boot); } catch (e) {}\n})();';
assert.strictEqual(source.split(bootTail).length, 2, "Cannot identify the boot tail");
const instrumented = source.replace(bootTail,
  '\tglobalThis.__imageIpcTest = { bus: bus, channel: channel, imageChannel: imageChannel, boot: boot, scanAllSurfaces: scanAllSurfaces, settingsUrl: settingsUrl, cacheGet, cachePut };\n})();');

function crc32(bytes) {
  let crc = 0xffffffff;
  for (const byte of bytes) {
    crc ^= byte;
    for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function packLzss(bytes) {
  const output = [], literals = [];
  function flush() {
    if (literals.length) { output.push(literals.length - 1, ...literals); literals.length = 0; }
  }
  for (let at = 0; at < bytes.length;) {
    let best = 0, distance = 0;
    for (let before = Math.max(0, at - 4096); before < at; before++) {
      let length = 0;
      while (length < 130 && at + length < bytes.length && bytes[before + length] === bytes[at + length]) length++;
      if (length > best && length >= 3) { best = length; distance = at - before; }
    }
    if (best >= 3) { flush(); output.push(0x80 | (best - 3), distance & 255, distance >>> 8); at += best; }
    else { literals.push(bytes[at++]); if (literals.length === 128) flush(); }
  }
  flush();
  return Buffer.from(output);
}

function frame(id, result, changes = {}) {
  const raw = Buffer.from(JSON.stringify({ id: changes.id || id, result }), "utf8");
  const packed = packLzss(raw);
  const header = Buffer.alloc(12);
  header.write("TYI1", 0, "ascii");
  header.writeUInt16LE(packed.length, 4);
  header.writeUInt16LE(raw.length, 6);
  header.writeUInt32LE((crc32(raw) ^ (changes.corruptCrc ? 1 : 0)) >>> 0, 8);
  return Buffer.concat([header, packed]);
}

class Clock {
  constructor() { this.time = 1000; this.queue = []; this.sequence = 0; }
  schedule(seconds, fn) { this.queue.push({ at: this.time + seconds, order: this.sequence++, fn }); }
  runUntil(done, limit = 180) {
    const deadline = this.time + limit;
    for (let iterations = 0; iterations < 100000; iterations++) {
      if (done()) return;
      this.queue.sort((a, b) => a.at - b.at || a.order - b.order);
      const task = this.queue.shift();
      if (!task || task.at > deadline) break;
      this.time = task.at;
      task.fn();
    }
    assert(done(), "Fake clock exhausted before the operation settled");
  }
  advance(seconds) { let done = false; this.schedule(seconds, () => { done = true; }); this.runUntil(() => done, seconds + 1); }
}

class FakeServer {
  constructor(clock, options = {}) { this.clock = clock; this.options = options; this.jobs = new Map(); this.requests = []; this.firstId = null; }
  request(url, complete) {
    const parsed = new URL(url), query = parsed.searchParams;
    this.requests.push({ time: this.clock.time, path: parsed.pathname, query: Object.fromEntries(query), url });
    if (this.options.blockHost && parsed.hostname === this.options.blockHost) {
      complete({ failed: true }); return;
    }
    if (this.options.listenPort && Number(parsed.port || 80) !== Number(this.options.listenPort)) {
      complete({ failed: true }); return;
    }
    const q16 = !this.options.legacyOnly && query.get("fmt") === "q16";
    if (parsed.pathname.endsWith("probe.png")) {
      complete(q16 ? { width: 160, height: 240 } : { width: 17, height: 29 }); return;
    }
    const id = query.get("id");
    if (!this.firstId) this.firstId = id;
    if (parsed.pathname.endsWith("start.png")) {
      const op = query.get("op");
      if (op === "translate_batch" && this.options.rejectBatch) {
        complete({ failed: true }); return;
      }
      let job = this.jobs.get(id);
      if (!job) {
        const payload = JSON.parse(query.get("d") || "{}");
        let result;
        if (op === "health") {
          result = this.options.legacyBridge ? { ok: true, provider: "offline-image-test" }
            : { ok: true, r: this.options.rev || 1, bv: this.options.bridgeVersion || "0.4.5", provider: "offline-image-test" };
        } else if (op === "settings") {
          result = { ok: true, marker: payload.marker || "settings" };
        } else if (op === "translate_batch") {
          const texts = payload.texts || [];
          result = {
            ok: true,
            results: texts.map(t => ({ ok: true, translation: this.options.translations?.[t] || ("译:" + t) })),
          };
        } else {
          result = { ok: true, translation: this.options.translations?.[payload.text] || payload.text || "推进中路，keep pushing 👋" };
        }
        job = { id, op, payload, result, starts: 0, rounds: 0 };
        this.jobs.set(id, job);
      }
      job.starts++;
      if (this.options.blackholeFirst && id === this.firstId) return;
      complete(q16 ? { width: 16, height: 16 } : { width: 1, height: 1 }); return;
    }
    if (parsed.pathname.endsWith("read.png")) {
      const job = this.jobs.get(id);
      assert(job, "read.png must reference a submitted job");
      const part = Number(query.get("part"));
      assert(Number.isInteger(part) && part >= 0, "Invalid PNG part index");
      if (part === 0) job.rounds++;
      const first = id === this.firstId;
      if (first && this.options.failOnce && !job.failed) { job.failed = true; complete({ failed: true }); return; }
      const failMin = q16 ? 12 : 6, failMax = q16 ? 20 : 14;
      if (first && this.options.failManyData && job.rounds <= 1 && part >= failMin && part < failMax) {
        job.parallelFailures = (job.parallelFailures || 0) + 1; complete({ failed: true }); return;
      }
      const changes = { id: first && this.options.wrongId ? "old-unrelated-job" : id,
        corruptCrc: first && (this.options.corruptAlways || (this.options.corruptOnce && job.rounds <= 1)) };
      const bytes = first && this.options.replayOldFrame
        ? frame("prior-completed-job-17", { ok: true, translation: "old cached success" })
        : frame(id, job.result, changes);
      if (q16) {
        if (part >= bytes.length) { job.outOfRange = (job.outOfRange || 0) + 1; complete({ failed: true }); return; }
        const b = bytes[part];
        complete({ width: ((b >> 4) + 1) * 16, height: ((b & 15) + 1) * 16 }); return;
      }
      const offset = part * 2;
      if (offset >= bytes.length + 1) { job.outOfRange = (job.outOfRange || 0) + 1; complete({ failed: true }); return; }
      complete({ width: (bytes[offset] || 0) + 1, height: (bytes[offset + 1] || 0) + 1 }); return;
    }
    throw new Error("Unexpected network route: " + parsed.pathname);
  }
}

function makeSurface(clock, server, options = {}, sharedHud) {
  const serial = options.serial || 1, handlers = (sharedHud && sharedHud._handlers) || new WeakMap(), messages = [], created = [];
  const scaleState = {
    x: options.scaleX !== undefined ? options.scaleX : (options.scale || 1),
    y: options.scaleY !== undefined ? options.scaleY : (options.scale || 1),
  };
  const roundFn = options.roundMode === "floor" ? Math.floor
    : options.roundMode === "ceil" ? Math.ceil : Math.round;
  let jitterSeq = 0;
  function applyScale(raw, s) {
    const jitter = options.jitter ? (((jitterSeq++) % 3) - 1) * options.jitter : 0;
    return Math.max(1, roundFn(raw * s) + jitter);
  }
  function panel(type, parent, id) {
    const attrs = {}, classes = new Set();
    const value = { id, type, visible: true, text: "", style: {}, Children: [], _parent: parent, _deleted: false,
      contentwidth: type === "Image" ? 0 : 1280, contentheight: type === "Image" ? 0 : 720,
      desiredlayoutwidth: type === "Image" ? 0 : 1280, desiredlayoutheight: type === "Image" ? 0 : 720,
      actuallayoutwidth: type === "Image" ? 0 : 1280, actuallayoutheight: type === "Image" ? 0 : 720,
      get actualuiscale_x() { return scaleState.x; },
      get actualuiscale_y() { return scaleState.y; },
      IsValid() { return !this._deleted; }, IsVisible() { return this.visible; }, GetParent() { return this._parent; },
      GetChildCount() { return this.Children.length; }, GetChild(index) { return this.Children[index] || null; },
      FindChildTraverse(wanted) { for (const child of this.Children) { if (child.id === wanted) return child; const nested = child.FindChildTraverse(wanted); if (nested) return nested; } return null; },
      FindChildrenWithClassTraverse(wanted) { let found = []; for (const child of this.Children) { if (child.HasClass(wanted)) found.push(child); found = found.concat(child.FindChildrenWithClassTraverse(wanted)); } return found; },
      GetAttributeString(name, fallback) { return Object.hasOwn(attrs, name) ? attrs[name] : fallback; }, SetAttributeString(name, text) { attrs[name] = text; },
      SetHasClass(name, on) { if (on) classes.add(name); else classes.delete(name); }, AddClass(name) { classes.add(name); }, RemoveClass(name) { classes.delete(name); }, HasClass(name) { return classes.has(name); }, BHasClass(name) { return classes.has(name); },
      SetPanelEvent() {}, SetFocus() {}, ApplyStyles() {}, GetWidth() { return this.actuallayoutwidth; }, GetHeight() { return this.actuallayoutheight; },
      SetParent(next) { if (this._parent) this._parent.Children = this._parent.Children.filter(x => x !== this); this._parent = next; next.Children.push(this); },
      DeleteAsync() { this._deleted = true; },
      SetURL() { throw new Error("Image mode must not navigate the HTML panel"); },
      SetImage(url) {
        if (!url || url.startsWith("s2r://")) return;
        const generation = this._generation = (this._generation || 0) + 1;
        server.request(url, response => {
          const delay = typeof options.loadDelay === "function" ? options.loadDelay(url) : (options.loadDelay || 0.01);
          clock.schedule(delay, () => {
            if (this._deleted) return;
            const current = this._generation === generation;
            function emit(name) { const map = handlers.get(value) || {}; for (const callback of map[name] || []) callback(value, { width: response.width, height: response.height, url }); }
            if (response.failed) { emit("ImageFailedLoad"); return; }
            if (current) clock.schedule(options.layoutDelay === undefined ? 0.2 : options.layoutDelay, () => {
              if (this._generation !== generation || this._deleted) return;
              const rawW = /^\d+px$/.test(this.style.width || "") ? parseInt(this.style.width, 10) : response.width;
              const rawH = /^\d+px$/.test(this.style.height || "") ? parseInt(this.style.height, 10) : response.height;
              const w = applyScale(rawW, scaleState.x);
              const h = applyScale(rawH, scaleState.y);
              this.contentwidth = this.desiredlayoutwidth = this.actuallayoutwidth = w;
              this.contentheight = this.desiredlayoutheight = this.actuallayoutheight = h;
            });
            emit("ImageLoaded");
            if (options.lateDuplicate) clock.schedule(0.6, () => emit("ImageLoaded"));
          });
        });
      },
    };
    if (parent) parent.Children.push(value);
    return value;
  }
  const hud = sharedHud || panel("Panel", null, "HUD");
  hud._handlers = handlers;
  const contextPanel = panel("Panel", hud, options.teamId || (options.scope === "bubble" ? "CitadelHudTopBarChat" : "CitadelChat"));
  contextPanel.visible = !options.closedChat;
  if (options.scope !== "bubble") panel("TextEntry", contextPanel, "ChatInput");
  else panel("Panel", contextPanel, "Messages");
  panel("HTML", contextPanel, "DLChatBridge");
  panel("Label", contextPanel, "DLChatStatus"); panel("Panel", contextPanel, "DLChatDot");
  const $ = { GetContextPanel: () => contextPanel, Schedule: (seconds, fn) => clock.schedule(seconds, fn), Msg: text => messages.push(String(text)),
    CreatePanel(type, parent, id) { const existing = parent.Children.find(x => x.id === id && !x._deleted); if (existing) return existing; const value = panel(type, parent, id); created.push(value); return value; },
    RegisterEventHandler(name, target, fn) { let map = handlers.get(target); if (!map) { map = {}; handlers.set(target, map); } (map[name] ||= []).push(fn); },
    RegisterForUnhandledEvent() {}, AsyncWebRequest() { throw new Error("AsyncWebRequest has been removed"); }, DispatchEvent() {},
  };
  const math = Object.create(Math); math.random = () => serial / 10;
  const context = { $, Math: math, Date: { now: () => Math.round(clock.time * 1000) }, JSON, String, Number, encodeURIComponent, decodeURIComponent };
  vm.createContext(context); vm.runInContext(instrumented, context, { filename: sourcePath });
  const state = context.__imageIpcTest;
  state.channel.mode = "image";
  return { state, hud, contextPanel, created, messages, panel, scaleState };
}

function send(surface, op, payload, timeout = 20) {
  const result = { done: false, count: 0, value: null };
  surface.state.bus.send(op, payload, timeout, value => { result.count++; result.done = true; result.value = value; });
  return result;
}

const checks = [];
function check(name, test) { test(); checks.push(name); }
if (process.argv.includes("--prepare")) { console.log("image_ipc_check: fake-clock/PNG framing harness prepared"); process.exit(0); }

check("Python golden frames decode with the real JavaScript codec", () => {
  const clock = new Clock(), server = new FakeServer(clock), surface = makeSurface(clock, server);
  const golden = [
    { id: "g1", translation: "hello", wire: "545949313700360045324760357b226964223a226731222c22726573756c74223a7b226f6b223a747275652c227472616e736c6174696f6e223a2268656c6c6f227d7d" },
    { id: "g2", translation: "你好，世界🌍", wire: "5459493145004400859d80fc437b226964223a226732222c22726573756c74223a7b226f6b223a747275652c227472616e736c6174696f6e223a22e4bda0e5a5bdefbc8ce4b896e7958cf09f8c8d227d7d" },
    { id: "g3", translation: "abc".repeat(48), wire: "545949313c00c100a1974f0a307b226964223a226733222c22726573756c74223a7b226f6b223a747275652c227472616e736c6174696f6e223a22616263ff030088030002227d7d" },
  ];
  for (const item of golden) {
    const bytes = Buffer.from(item.wire, "hex"), packedLength = bytes.readUInt16LE(4), rawLength = bytes.readUInt16LE(6);
    assert.strictEqual(bytes.length, 12 + packedLength);
    const raw = surface.state.imageChannel.unpack(Array.from(bytes.subarray(12)), rawLength);
    assert.strictEqual(surface.state.imageChannel.crc32(raw), bytes.readUInt32LE(8));
    assert.deepStrictEqual(JSON.parse(Buffer.from(raw).toString("utf8")), { id: item.id, result: { ok: true, translation: item.translation } });
  }
});

check("early zero layout and UTF-8/LZSS round-trip", () => {
  const clock = new Clock(), server = new FakeServer(clock), surface = makeSurface(clock, server);
  const text = "推进中路，keep pushing 👋 " + "中路推进 ".repeat(12);
  const pending = send(surface, "translate", { text });
  clock.runUntil(() => pending.done);
  assert(pending.value.ok, JSON.stringify(pending.value)); assert.strictEqual(pending.value.translation, text); assert.strictEqual(pending.count, 1);
  assert(surface.created.filter(x => x.type === "Image").length <= 18, "Image pool must remain bounded to <=18 panels");
  const reads = server.requests.filter(x => x.path.endsWith("read.png"));
  assert(reads.every(x => x.query.nonce), "Every image read needs a cache-busting nonce");
  assert.strictEqual(new Set(reads.map(x => x.query.nonce)).size, reads.length, "Image read nonces must be unique");
});
check("delayed and duplicate ImageLoaded events", () => {
  const clock = new Clock(), server = new FakeServer(clock), surface = makeSurface(clock, server, { lateDuplicate: true, loadDelay: url => url.includes("part=1&") ? 0.4 : 0.01 });
  const pending = send(surface, "translate", { text: "晚到的图片事件" }); clock.runUntil(() => pending.done);
  clock.advance(2);
  assert(pending.value.ok, JSON.stringify(pending.value)); assert.strictEqual(pending.value.translation, "晚到的图片事件"); assert.strictEqual(pending.count, 1);
});
check("400 ms layout publication with old nonzero dimensions recovers", () => {
  const clock = new Clock(), server = new FakeServer(clock), surface = makeSurface(clock, server, { layoutDelay: 0.4 });
  const pending = send(surface, "translate", { text: "慢布局保留旧尺寸 " + "abcd".repeat(12) });
  clock.runUntil(() => pending.done);
  assert(pending.value.ok, JSON.stringify(pending.value));
  assert.strictEqual(pending.value.translation, "慢布局保留旧尺寸 " + "abcd".repeat(12));
  assert(surface.state.imageChannel.layoutGrace >= 0.6, "Slow geometry should activate the longer read grace");
  assert.strictEqual(server.jobs.size, 1); assert.strictEqual(pending.count, 1);
});
check("wrong response id cannot become success", () => {
  const clock = new Clock(), server = new FakeServer(clock, { wrongId: true }), surface = makeSurface(clock, server);
  const bad = send(surface, "translate", { text: "first" }), next = send(surface, "settings", { marker: "next" });
  clock.runUntil(() => bad.done && next.done); assert(!bad.value.ok); assert(next.value.ok, JSON.stringify(next.value)); assert.strictEqual(next.value.marker, "next");
  assert(server.jobs.get(server.firstId).starts <= 2, "Retry budget must be bounded");
});
check("a complete valid old frame cannot impersonate the current job", () => {
  const clock = new Clock(), server = new FakeServer(clock, { replayOldFrame: true }), surface = makeSurface(clock, server);
  const stale = send(surface, "translate", { text: "new result" }), next = send(surface, "settings", { marker: "after-old-frame" });
  clock.runUntil(() => stale.done && next.done);
  assert(!stale.value.ok); assert.strictEqual(stale.value.error, "image_bad_identity");
  assert.strictEqual(next.value.marker, "after-old-frame"); assert.strictEqual(stale.count, 1);
  assert.strictEqual(server.jobs.get(server.firstId).rounds, 2, "An old frame may be retried only once");
});
check("parallel packet failures trigger one full-frame retry", () => {
  const clock = new Clock(), server = new FakeServer(clock, { failManyData: true }), surface = makeSurface(clock, server);
  const pending = send(surface, "translate", { text: "parallel-data-failures-abcdefghijk".repeat(3) });
  clock.runUntil(() => pending.done);
  assert(pending.value.ok, JSON.stringify(pending.value));
  const job = server.jobs.get(server.firstId);
  assert(job.parallelFailures >= 8, "The fixture must fail multiple concurrent packets");
  assert.strictEqual(job.rounds, 2, "Concurrent failures must share the single retry budget");
  assert.strictEqual(job.starts, 1, "Frame retries must not execute the operation again");
  assert.strictEqual(pending.count, 1);
});
for (const mode of ["corruptOnce", "failOnce"]) check(mode + " retry preserves the same job", () => {
  const clock = new Clock(), server = new FakeServer(clock, { [mode]: true }), surface = makeSurface(clock, server);
  const pending = send(surface, "translate", { text: "重试同一条" }); clock.runUntil(() => pending.done);
  assert(pending.value.ok, JSON.stringify(pending.value)); assert.strictEqual(pending.value.translation, "重试同一条"); assert.strictEqual(server.jobs.size, 1);
  assert(server.jobs.get(server.firstId).starts <= 2);
});
check("persistent CRC failure settles and releases queue", () => {
  const clock = new Clock(), server = new FakeServer(clock, { corruptAlways: true }), surface = makeSurface(clock, server);
  const bad = send(surface, "translate", { text: "bad" }), next = send(surface, "settings", { marker: "after-crc" });
  clock.runUntil(() => bad.done && next.done); assert(!bad.value.ok); assert.strictEqual(next.value.marker, "after-crc");
  assert(server.jobs.get(server.firstId).starts <= 2);
});
check("long request timeout releases queue", () => {
  const clock = new Clock(), server = new FakeServer(clock, { blackholeFirst: true }), surface = makeSurface(clock, server);
  const bad = send(surface, "health", null, 1), next = send(surface, "settings", { marker: "after-timeout" });
  clock.runUntil(() => bad.done && next.done); assert(!bad.value.ok); assert.strictEqual(next.value.marker, "after-timeout"); assert.strictEqual(bad.count, 1);
});
check("two script contexts have isolated request ids", () => {
  const clock = new Clock(), server = new FakeServer(clock), chat = makeSurface(clock, server, { serial: 1 }), bubble = makeSurface(clock, server, { serial: 2, scope: "bubble" }, chat.hud);
  const a = send(chat, "translate", { text: "chat-result" }), b = send(bubble, "translate", { text: "bubble-result" });
  clock.runUntil(() => a.done && b.done); assert.strictEqual(a.value.translation, "chat-result"); assert.strictEqual(b.value.translation, "bubble-result"); assert.strictEqual(server.jobs.size, 2);
});
check("chat and both teams' overhead bubbles render their own translations", () => {
  const translations = { "go left": "走左路", "hold mid": "守中路" };
  for (const teamOrder of [["Team1Chat", "Team2Chat"], ["Team2Chat", "Team1Chat"]]) {
    const clock = new Clock();
    const server = new FakeServer(clock, { translations });
    const chat = makeSurface(clock, server);
    const chatList = chat.panel("Panel", chat.contextPanel, "ChatMessages");
    const chatRow = chat.panel("Panel", chatList, "");
    chatRow.AddClass("ChatMessage");
    const contents = chat.panel("Panel", chatRow, "MessageContents");
    const body = chat.panel("Panel", contents, "");
    body.AddClass("Text");
    const chatText = chat.panel("Label", body, "");
    chatText.text = "go left";
    chat.state.scanAllSurfaces();

    const bubbles = teamOrder.map((teamId, index) => {
      const surface = makeSurface(clock, server, { serial: index + 2, scope: "bubble", teamId }, chat.hud);
      const list = surface.contextPanel.FindChildTraverse("Messages");
      const row = surface.panel("Panel", list, "");
      row.AddClass("ChatMessage");
      const box = surface.panel("Panel", row, "MessageContents");
      const bubble = surface.panel("Panel", box, "");
      bubble.AddClass("ChatBubble");
      const original = teamId === "Team1Chat" ? "go left" : "hold mid";
      surface.panel("Label", bubble, "MessageText").text = original;
      surface.state.scanAllSurfaces();
      return { teamId, surface, box, original };
    });

    clock.advance(6);
    assert.strictEqual(chatText.text, "go left | 走左路");
    for (const { teamId, box, original } of bubbles) {
      const labels = box.FindChildrenWithClassTraverse("DLChatTranslation");
      const failures = box.FindChildrenWithClassTraverse("DLChatFailed");
      assert.deepStrictEqual(failures.map(label => label.text), [], teamId + " displayed a translation failure");
      assert.deepStrictEqual(labels.map(label => label.text), [translations[original]], teamId);
    }

    // Rebuilding one team's layout must leave the other team's live controls alone.
    const [first, other] = bubbles;
    const rebuilt = makeSurface(clock, server, { serial: 4, scope: "bubble", teamId: first.teamId }, chat.hud);
    rebuilt.state.imageChannel.ensureHost();
    assert.strictEqual(rebuilt.state.imageChannel.host, first.surface.state.imageChannel.host);
    assert(!first.surface.state.imageChannel.ownsHost());
    assert(other.surface.state.imageChannel.ownsHost());
    assert(chat.state.imageChannel.ownsHost());
  }
});
check("closed chat uses a visible ancestor", () => {
  const clock = new Clock(), server = new FakeServer(clock), surface = makeSurface(clock, server, { closedChat: true });
  const pending = send(surface, "health", null); clock.runUntil(() => pending.done); assert(pending.value.ok, JSON.stringify(pending.value));
  const images = surface.created.filter(x => x.type === "Image");
  assert(images.length); for (const image of images) { for (let node = image; node; node = node.GetParent()) assert(node.visible !== false, "Transport image is under a closed chat panel"); }
});
check("pool stays bounded across repeated jobs and a fractional UI scale", () => {
  const clock = new Clock(), server = new FakeServer(clock), surface = makeSurface(clock, server, { scale: 0.4444444477558136 });
  for (let index = 0; index < 8; index++) {
    const pending = send(surface, "translate", { text: "pool-job-" + index }); clock.runUntil(() => pending.done);
    assert.strictEqual(pending.value.translation, "pool-job-" + index, JSON.stringify(pending.value));
  }
  assert(surface.created.filter(x => x.type === "Image").length <= 18, "Repeated jobs must reuse the fixed 16+1 image pool");
});
check("multi-resolution 480p to 4K, asymmetric scaling, floor/ceil rounding and jitter", () => {
  const cases = [
    { name: "480p", scaleX: 0.44444445, scaleY: 0.44444445, roundMode: "round", jitter: 1 },
    { name: "720p", scaleX: 720 / 1080, scaleY: 720 / 1080, roundMode: "floor", jitter: 1 },
    { name: "900p", scaleX: 900 / 1080, scaleY: 900 / 1080, roundMode: "ceil", jitter: 1 },
    { name: "1080p", scaleX: 1, scaleY: 1, roundMode: "round", jitter: 2 },
    { name: "1200p", scaleX: 1200 / 1080, scaleY: 1200 / 1080, roundMode: "floor", jitter: 2 },
    { name: "2K-1440p", scaleX: 1440 / 1080, scaleY: 1440 / 1080, roundMode: "round", jitter: 2 },
    { name: "2K-floor", scaleX: 1440 / 1080, scaleY: 1440 / 1080, roundMode: "floor", jitter: 2 },
    { name: "1600p", scaleX: 1600 / 1080, scaleY: 1600 / 1080, roundMode: "ceil", jitter: 2 },
    { name: "4K-2160p", scaleX: 2.0, scaleY: 2.0, roundMode: "round", jitter: 3 },
    { name: "stretched", scaleX: 1.3333, scaleY: 1.12, roundMode: "round", jitter: 2 },
  ];
  for (const cfg of cases) {
    const clock = new Clock(), server = new FakeServer(clock);
    const surface = makeSurface(clock, server, cfg);
    const text = cfg.name + " 中文测试 · mid boss & 魂瓮 🎯";
    const pending = send(surface, "translate", { text });
    clock.runUntil(() => pending.done);
    assert(pending.value.ok, cfg.name + " failed: " + JSON.stringify(pending.value));
    assert.strictEqual(pending.value.translation, text, cfg.name + " mismatch");
    assert.strictEqual(surface.state.imageChannel.mode, "q16");
  }
});
check("mid-session resolution switches recalibrate immediately on first request", () => {
  const clock = new Clock(), server = new FakeServer(clock);
  const surface = makeSurface(clock, server, { scale: 1.0 });
  const hops = [
    { x: 1.0, y: 1.0, text: "先在1080p翻译", expectedU: 16 },
    { x: 1440 / 1080, y: 1440 / 1080, text: "中途切到2K直接成功", expectedU: 21.33 },
    { x: 2.0, y: 2.0, text: "再切到4K直接成功", expectedU: 32 },
    { x: 720 / 1080, y: 720 / 1080, text: "再切到720p依然一次成功", expectedU: 10.67 },
    { x: 1.3333, y: 1.05, text: "非等比窗口缩放一次成功", expectedU: 21.33 },
  ];
  for (const hop of hops) {
    surface.scaleState.x = hop.x; surface.scaleState.y = hop.y;
    const pending = send(surface, "translate", { text: hop.text });
    clock.runUntil(() => pending.done);
    assert(pending.value.ok, hop.text + " failed on first request: " + JSON.stringify(pending.value));
    assert.strictEqual(pending.value.translation, hop.text);
    assert(Math.abs(surface.state.imageChannel.unitX - hop.expectedU) < 0.5);
  }
});
check("localhost blocked automatically falls back to 127.0.0.1", () => {
  const clock = new Clock(), server = new FakeServer(clock, { blockHost: "localhost" });
  const surface = makeSurface(clock, server, { scale: 1440 / 1080 });
  const pending = send(surface, "translate", { text: "回退127成功" });
  clock.runUntil(() => pending.done);
  assert(pending.value.ok, JSON.stringify(pending.value));
  assert.strictEqual(pending.value.translation, "回退127成功");
  assert.strictEqual(surface.state.imageChannel.baseIndex, 1);
});
check("legacy 17x29 bridge on 1080p remains backward compatible", () => {
  const clock = new Clock(), server = new FakeServer(clock, { legacyOnly: true });
  const surface = makeSurface(clock, server, { scale: 1.0 });
  const pending = send(surface, "translate", { text: "兼容旧版桥" });
  clock.runUntil(() => pending.done);
  assert(pending.value.ok, JSON.stringify(pending.value));
  assert.strictEqual(pending.value.translation, "兼容旧版桥");
  assert.strictEqual(surface.state.imageChannel.mode, "legacy");
});
check("layoutGrace recovers back to 0.05 after clean successes", () => {
  const clock = new Clock(), server = new FakeServer(clock, { corruptOnce: true });
  const surface = makeSurface(clock, server, { layoutDelay: 0.03 });
  const first = send(surface, "translate", { text: "once-corrupt" });
  clock.runUntil(() => first.done);
  assert(first.value.ok);
  assert(surface.state.imageChannel.layoutGrace >= 0.6);
  for (const text of ["clean-1", "clean-2"]) {
    const req = send(surface, "translate", { text });
    clock.runUntil(() => req.done);
    assert(req.value.ok);
  }
  assert.strictEqual(surface.state.imageChannel.layoutGrace, 0.05);
});
check("frame-paced 16-slot pipeline delivers compact translation under 0.75s with <=8 SetImage per wave", () => {
  const clock = new Clock(), server = new FakeServer(clock, { translations: { "he is low, dive him": "他残血，冲他" } });
  const surface = makeSurface(clock, server, { scale: 1440 / 1080, layoutDelay: 0.03, loadDelay: 0.01 });
  // Pre-calibrate once (as done by initial health check)
  const warmup = send(surface, "health", { view: "compact" });
  clock.runUntil(() => warmup.done);
  assert(warmup.value.ok);
  const reqCountBefore = server.requests.length;
  const t0 = clock.time;
  const req = send(surface, "translate", { text: "he is low, dive him", compact: true });
  clock.runUntil(() => req.done);
  const elapsed = clock.time - t0;
  assert(req.value.ok && req.value.translation === "他残血，冲他");
  assert(elapsed < 0.75, "Frame-paced compact image transport took too long: " + elapsed.toFixed(3) + "s");
  // Verify wave pacing: no single clock instant fires more than 8 SetImage calls
  const byTime = new Map();
  for (const r of server.requests.slice(reqCountBefore)) {
    const k = r.time.toFixed(4);
    byTime.set(k, (byTime.get(k) || 0) + 1);
  }
  const peakBurst = Math.max(...byTime.values());
  assert(peakBurst <= 8, "Single-frame SetImage burst exceeded wave cap: " + peakBurst);
  // Shared ticker must stop completely once idle
  clock.advance(0.1);
  assert.strictEqual(surface.state.imageChannel.tickerActive, false, "Shared ticker must stop when idle");
});
check("dedicated probeSlot prevents stale data slot size from corrupting recalibration", () => {
  const clock = new Clock(), server = new FakeServer(clock);
  const surface = makeSurface(clock, server, { scale: 1.0 });
  const first = send(surface, "translate", { text: "seed-data" });
  clock.runUntil(() => first.done);
  assert(first.value.ok);
  assert(surface.state.imageChannel.probeSlot && surface.state.imageChannel.probeSlot !== surface.state.imageChannel.slots[0]);
  // Contaminate data slot 0 with a misleading 128x128 size and force recalibration
  surface.state.imageChannel.slots[0].panel.contentwidth = 128;
  surface.state.imageChannel.slots[0].panel.contentheight = 128;
  surface.state.imageChannel.ready = false;
  const second = send(surface, "translate", { text: "after-recal" });
  clock.runUntil(() => second.done);
  assert(second.value.ok, JSON.stringify(second.value));
  assert.strictEqual(second.value.translation, "after-recal");
  assert.strictEqual(Math.round(surface.state.imageChannel.unitX), 16);
  assert.strictEqual(Math.round(surface.state.imageChannel.unitY), 16);
});
check("visible chat surface reclaims host ownership after lobby-match switch", () => {
  const clock = new Clock(), server = new FakeServer(clock);
  const lobby = makeSurface(clock, server, { serial: 1 });
  const p1 = send(lobby, "health", { view: "compact" });
  clock.runUntil(() => p1.done);
  assert(p1.value.ok);
  // Simulate another chat instance taking over the same host while lobby is hidden
  lobby.contextPanel.visible = false;
  const match = makeSurface(clock, server, { serial: 2 }, lobby.hud);
  const p2 = send(match, "health", { view: "compact" });
  clock.runUntil(() => p2.done);
  assert(p2.value.ok);
  assert(!lobby.state.imageChannel.ownsHost());
  // Return to lobby: lobby becomes visible again and must reclaim ownership instead of staying red forever
  lobby.contextPanel.visible = true;
  const p3 = send(lobby, "health", { view: "compact" });
  clock.runUntil(() => p3.done);
  assert(p3.value.ok, JSON.stringify(p3.value));
  assert(lobby.state.imageChannel.ownsHost());
});
check("missing key and cloud API errors show yellow warning dot instead of false green", () => {
  const clock = new Clock(), server = new FakeServer(clock);
  const surface = makeSurface(clock, server);
  const dot = surface.contextPanel.FindChildTraverse("DLChatDot");
  const origReq = server.request.bind(server);
  let phase = "noKey";
  server.request = (url, complete) => {
    const parsed = new URL(url);
    if (parsed.pathname.endsWith("start.png")) {
      const id = parsed.searchParams.get("id");
      const op = parsed.searchParams.get("op");
      let result = { ok: true, keySet: true, translation: "ok" };
      if (phase === "noKey" && op === "health") result = { ok: true, keySet: false };
      else if (phase === "apiErr" && op === "translate") result = { ok: false, error: "API Key 无效或未设置" };
      server.jobs.set(id, { id, op, payload: {}, result, starts: 1, rounds: 0 });
      complete({ width: 16, height: 16 });
      return;
    }
    origReq(url, complete);
  };
  const h1 = send(surface, "health", { view: "compact" });
  clock.runUntil(() => h1.done);
  assert(dot.HasClass("DLChatDotWarn") && !dot.HasClass("DLChatDotOk"), "Missing key must warn instead of false green");
  phase = "ok";
  const h2 = send(surface, "health", { view: "compact" });
  clock.runUntil(() => h2.done);
  assert(dot.HasClass("DLChatDotOk") && !dot.HasClass("DLChatDotWarn"), "Configured key must turn green");
  phase = "apiErr";
  const t1 = send(surface, "translate", { text: "mid no" });
  clock.runUntil(() => t1.done);
  assert(dot.HasClass("DLChatDotWarn") && !dot.HasClass("DLChatDotOk"), "Cloud API error must turn dot yellow");
  phase = "ok";
  const t2 = send(surface, "translate", { text: "mid no" });
  clock.runUntil(() => t2.done);
  assert(dot.HasClass("DLChatDotOk") && !dot.HasClass("DLChatDotWarn"), "Successful translation must restore green");
});
check("port conflict automatically falls back from 8791 to 8792 and updates settingsUrl", () => {
  const clock = new Clock(), server = new FakeServer(clock, { listenPort: 8792 });
  const surface = makeSurface(clock, server, { scale: 1.0, layoutDelay: 0.03, loadDelay: 0.01 });
  const pending = send(surface, "health", { view: "compact", mod: "0.4.3" });
  clock.runUntil(() => pending.done);
  assert(pending.value.ok, JSON.stringify(pending.value));
  assert.strictEqual(surface.state.imageChannel.portIndex, 1);
  assert.strictEqual(surface.state.settingsUrl(), "http://localhost:8792/settings");
});
check("multiple simultaneous incoming rows merge into one translate_batch request", () => {
  const clock = new Clock();
  const translations = { "push yellow": "推黄线", "grab urn": "拿魂瓮", "mid boss now": "现在打大怪" };
  const server = new FakeServer(clock, { translations });
  const chat = makeSurface(clock, server, { layoutDelay: 0.03, loadDelay: 0.01 });
  const chatList = chat.panel("Panel", chat.contextPanel, "ChatMessages");
  const labels = [];
  for (const text of Object.keys(translations)) {
    const row = chat.panel("Panel", chatList, "");
    row.AddClass("ChatMessage");
    const contents = chat.panel("Panel", row, "MessageContents");
    const body = chat.panel("Panel", contents, "");
    body.AddClass("Text");
    const lbl = chat.panel("Label", body, "");
    lbl.text = text;
    labels.push({ lbl, text });
  }
  chat.state.scanAllSurfaces();
  clock.advance(4);
  const batchJobs = Array.from(server.jobs.values()).filter(j => j.op === "translate_batch");
  assert.strictEqual(batchJobs.length, 1, "Three simultaneous rows must merge into one translate_batch");
  assert.deepStrictEqual(batchJobs[0].payload.texts, ["push yellow", "grab urn", "mid boss now"]);
  for (const { lbl, text } of labels) {
    assert.strictEqual(lbl.text, text + " | " + translations[text]);
  }
});
function checkBatchFallback(afterHeartbeat) {
  const clock = new Clock();
  const translations = { "go blue": "去蓝线", "defend base": "守家", "Haze missing": "岚梦不见了" };
  const server = new FakeServer(clock, { translations, rejectBatch: true, bridgeVersion: "0.4.4" });
  const chat = makeSurface(clock, server, { layoutDelay: 0.03, loadDelay: 0.01 });
  if (afterHeartbeat) {
    const health = send(chat, "health", { view: "compact" });
    clock.runUntil(() => health.done);
    assert.strictEqual(chat.state.bus.bridgeVersion, "0.4.4");
  }
  const chatList = chat.panel("Panel", chat.contextPanel, "ChatMessages");
  const labels = [];
  for (const text of Object.keys(translations)) {
    const row = chat.panel("Panel", chatList, "");
    row.AddClass("ChatMessage");
    const contents = chat.panel("Panel", row, "MessageContents");
    const body = chat.panel("Panel", contents, "");
    body.AddClass("Text");
    const lbl = chat.panel("Label", body, "");
    lbl.text = text;
    labels.push({ lbl, text });
  }
  chat.state.scanAllSurfaces();
  clock.advance(6);
  assert.strictEqual(chat.state.bus.batchSupported, false);
  assert(server.requests.some(r => r.query.op === "translate_batch"));
  assert.deepStrictEqual(Array.from(server.jobs.values()).filter(j => j.op === "translate")
    .map(j => j.payload.text), Object.keys(translations));
  for (const { lbl, text } of labels) {
    assert.strictEqual(lbl.text, text + " | " + translations[text]);
  }
}
check("old bridge without translate_batch gracefully falls back to single translate", () => checkBatchFallback(false));
check("failed batch after versioned heartbeat retries all rows in order", () => checkBatchFallback(true));
check("a new settings revision clears same-language cached translations", () => {
  const clock = new Clock(), server = new FakeServer(clock), chat = makeSurface(clock, server);
  function heartbeat() {
    const health = send(chat, "health", { view: "compact" });
    clock.runUntil(() => health.done);
    assert(health.value.ok);
  }
  heartbeat();
  chat.state.cachePut("Warden", "沃督");
  heartbeat();
  assert.strictEqual(chat.state.cacheGet("Warden"), "沃督");
  server.options.rev = 2;
  heartbeat();
  assert.strictEqual(chat.state.cacheGet("Warden"), null);
});
console.log("image_ipc_check: " + checks.length + " checks passed\n" + checks.map(x => "  ✓ " + x).join("\n"));
