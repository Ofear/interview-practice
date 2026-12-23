"use strict";

// Runs the interview page script with a small fake page. The tests play the microphone and the server.
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const read = file => readFileSync(__dirname + "/../../robin/static/js/" + file, "utf8");
const settle = () => new Promise(resolve => setTimeout(resolve, 5));

function fakePart(id) {
  const listeners = {};
  const part = {id, value:"", checked:id === "auto-turn", hidden:id === "work-panel", textContent:"", dataset:{}, children:[], maxLength:4000, open:false,
    classList:{toggle() {}, contains:() => false, add() {}, remove() {}},
    addEventListener(name, listener) { (listeners[name] ??= []).push(listener); },
    dispatchEvent(event) { for (const listener of listeners[event.type] || []) listener(event); },
    replaceChildren(...children) { part.children = children; }, append(...children) { part.children.push(...children); },
    querySelectorAll:() => [], querySelector:() => null};
  for (const name of ["setAttribute", "removeAttribute", "after", "focus", "pause", "scrollIntoView", "close", "showModal"]) part[name] = () => {};
  return part;
}

function openRoom({dialogue = true, openMic = true, questions = 3} = {}) {
  const parts = {};
  const el = id => parts[id] ??= fakePart(id);
  const page = {el, posts:[], now:0};
  el("question-data").textContent = JSON.stringify(Array.from({length:questions}, (_, n) => ({text:"Question " + (n + 1), origin:"plan"})));
  el("fresh-data").textContent = el("report-data").textContent = "[]";
  el("technical-data").textContent = "null";
  Object.assign(el("room").dataset, {handsfree:"1", fastTurns:"1", plan:"p", ...(dialogue ? {dialogue:"/dialogue"} : {feedback:"/feedback"})});

  class RoomMedia {
    static writerTimeLeft() { return 0; }
    constructor() {
      page.media = this;
      Object.assign(this, {pauses:{sure:1.85, unsure:2.36}, spoken:[], robinHeardAt:0, openMic:openMic ? {untilQuiet:() => page.untilQuiet?.()} : undefined});
    }
    speak(text) { this.spoken.push(text); }
    cancelMic() { this.recording = null; this.stopReading?.(); }
    async record() { this.recording = {started:true}; return true; }
    transcribe() {
      this.recording = null;
      return new Promise(resolve => { page.heard = resolve; this.stopReading = () => resolve(""); });
    }
    putSpokenAnswer(field, words) { field.value = [field.value.trim(), words].filter(Boolean).join(" "); return ""; }
    post(url, body) {
      page.posts.push({url, body});
      return new Promise(resolve => { page.answer = data => resolve({json:async () => data}); });
    }
  }
  for (const name of ["stopVoice", "clearPrepared", "prepare", "closeCamera", "status"]) RoomMedia.prototype[name] = () => {};

  class CallControls {
    constructor(_room, _media, options) { page.options = options; page.call = this; this.muted = false; }
    get handsFree() { return true; }
    state(active) { this.active = active; }
    caption() {}
    listenWhenReady() { if (this.active && !this.muted) page.options.listen(); }
    setMuted(muted) {
      this.muted = muted;
      if (muted) page.options.cancelMic(true);
      page.options.onMute(muted);
      this.listenWhenReady();
    }
  }
  class PracticeSession {
    constructor(_room, snapshot, timeUp) { Object.assign(page, {snapshot, timeUp}); this.minutes = 0; this.queue = Promise.resolve(); }
    time() { return page.now; }
    start() {}
    stop() {}
    save() { page.saved = page.snapshot(); }
    async load() { return null; }
  }
  const context = vm.createContext({setTimeout, clearTimeout, setInterval:() => 0, clearInterval() {}, queueMicrotask, structuredClone, AbortController, Event, URL, location:{},
    performance:{now:() => page.now}, window:{addEventListener() {}},
    MutationObserver:class { observe() {} }, ResizeObserver:class { observe() {} },
    document:{getElementById:el, createElement:fakePart, createTextNode:text => text, querySelectorAll:() => [], querySelector:() => fakePart("")},
    solutionPanel:() => ({save() {}, load() {}, saveDraft() {}}), phaseTimes:() => [],
    WorkPanel:class { offer() {} close() {} show() {} }, RoomMedia, CallControls, PracticeSession});
  vm.runInContext(read("open-mic.js") + "\n" + read("room.js"), context);
  return page;
}

async function answer(page, words) {
  page.call.listenWhenReady();
  await settle();
  page.options.mic();
  await settle();
  page.heard(words);
  await settle();
}
const goOn = async (page, text = "and also", after = 300) => { const took = page.options.youSpeak({text, startedAt:page.now + after}); await settle(); return took; };
const nextQuestion = {move:"advance", say:"", origin:"plan"};

async function firstQuestion(options) {
  const page = openRoom(options);
  page.el("start").dispatchEvent({type:"click"});
  await settle();
  page.answer?.({});
  await settle();
  await answer(page, "Hello.");
  if (options?.dialogue !== false) page.answer(nextQuestion);
  await settle();
  page.now = 20000;
  page.media.robinHeardAt = page.now;
  assert.deepEqual([page.snapshot().phase, page.snapshot().index], ["main", 0]);
  return page;
}

test("words that you add while Robin thinks belong to the same answer", async () => {
  const page = await firstQuestion();
  await answer(page, "First half.");
  const late = page.answer;
  assert.equal(await goOn(page), true);
  late(nextQuestion);
  await answer(page, "Second half.");
  assert.equal(page.posts.at(-1).body.answer, "First half. Second half.");
  assert.equal(page.snapshot().entries.length, 0);
});

test("when the added sound had no words, the first words are still sent", async () => {
  const page = await firstQuestion();
  await answer(page, "First half.");
  await goOn(page);
  await answer(page, "");
  assert.equal(page.posts.at(-1).body.answer, "First half.");
});

test("Robin takes a new question back when you go on right after it, without a sound", async () => {
  const page = await firstQuestion();
  await answer(page, "First half.");
  page.answer(nextQuestion);
  await settle();
  assert.equal(page.snapshot().index, 1);
  const spoken = page.media.spoken.length;
  page.media.robinHeardAt = page.now;
  await goOn(page);
  assert.equal(page.media.spoken.length, spoken);
  assert.deepEqual([page.saved.index, page.saved.entries.length, page.saved.pendingWords], [0, 0, "First half."]);
  await answer(page, "Second half.");
  const {body} = page.posts.at(-1);
  assert.deepEqual([body.index, body.answer], [0, "First half. Second half."]);
});

test("the time to go on starts when you hear her, not when her words are ready", async () => {
  const page = await firstQuestion();
  await answer(page, "First half.");
  page.answer(nextQuestion);
  await settle();
  await goOn(page, "and also", 5000);
  assert.equal(page.snapshot().index, 0);
});

test("\"sorry, what?\" and late words are for the new question", async () => {
  for (const [text, after] of [["Sorry, what?", 300], ["and also", 1500]]) {
    const page = await firstQuestion();
    await answer(page, "First half.");
    page.answer(nextQuestion);
    await settle();
    page.media.robinHeardAt = page.now;
    await goOn(page, text, after);
    assert.deepEqual([page.snapshot().index, page.snapshot().entries.length], [1, 1], text);
  }
});

test("a taken back answer stays in the report when you end or the time is up", async () => {
  const ended = await firstQuestion();
  await answer(ended, "First half.");
  await goOn(ended);
  ended.options.end();
  assert.equal(ended.snapshot().pendingWords, "First half.");
  const late = await firstQuestion();
  await answer(late, "First half.");
  await goOn(late);
  late.timeUp();
  await settle();
  late.heard("Second half.");
  await settle();
  assert.equal(late.snapshot().phase, "report");
  assert.equal(late.snapshot().pendingWords, "First half. Second half.");
});

test("after mute and unmute a full answer is sent at once", async () => {
  const page = await firstQuestion();
  page.call.listenWhenReady();
  await settle();
  page.options.mic();
  await settle();
  await goOn(page);
  page.call.setMuted(true);
  await settle();
  page.call.setMuted(false);
  await settle();
  const before = page.posts.length;
  page.options.mic();
  await settle();
  page.heard("My whole answer.");
  await settle();
  assert.equal(page.posts.length, before + 1);
});

test("without dialogue Robin does not take back an answer that is already saved", async () => {
  const page = await firstQuestion({dialogue:false});
  await answer(page, "One.");
  assert.equal(await goOn(page), false);
  assert.equal(page.snapshot().entries.length, 1);
});

test("Robin does not start while you speak", async () => {
  const page = await firstQuestion();
  await answer(page, "First half.");
  let quiet;
  page.untilQuiet = () => new Promise(resolve => { quiet = resolve; });
  page.answer(nextQuestion);
  await settle();
  assert.equal(page.snapshot().index, 0);
  quiet();
  await settle();
  assert.equal(page.snapshot().index, 1);
});

test("the last answer has the long wait, because it ends the interview", async () => {
  const page = await firstQuestion({questions:2});
  page.call.listenWhenReady();
  await settle();
  assert.equal(page.media.quickPauses.sure, 1.2);
  page.options.cancelMic(true);
  await answer(page, "One.");
  page.answer(nextQuestion);
  await settle();
  page.call.listenWhenReady();
  await settle();
  assert.equal(page.media.quickPauses.sure, 1.85);
});

test("a skipped question stays skipped when you speak right after it", async () => {
  const page = await firstQuestion();
  await answer(page, "First answer.");
  page.answer(nextQuestion);
  await settle();
  page.el("skip").dispatchEvent({type:"click"});
  await settle();
  assert.equal(page.snapshot().index, 2);
  await goOn(page);
  assert.equal(page.snapshot().index, 2);
});
