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

function openRoom({dialogue = true, openMic = true, questions = 3, people = [], data = {}, savedRoom, fresh = [], askers = people.map(person => person.key), handsFree = true} = {}) {
  const parts = {};
  const el = id => parts[id] ??= fakePart(id);
  const page = {el, posts:[], now:0, savedRoom};
  el("question-data").textContent = JSON.stringify(Array.from({length:questions}, (_, n) => ({text:"Question " + (n + 1), origin:"plan", person:askers[n % askers.length]})));
  el("group-data").textContent = JSON.stringify(people);
  el("room").querySelector = () => el("stage-part");
  el("work-answer").value = "";
  el("fresh-data").textContent = JSON.stringify(fresh);
  el("report-data").textContent = "[]";
  el("technical-data").textContent = "null";
  Object.assign(el("room").dataset, {handsfree:"1", fastTurns:"1", plan:"p", ...(dialogue ? {dialogue:"/dialogue"} : {feedback:"/feedback"}), ...data});

  class RoomMedia {
    static writerTimeLeft() { return 0; }
    constructor() {
      page.media = this;
      Object.assign(this, {pauses:{sure:1.85, unsure:2.36}, spoken:[], robinHeardAt:0, openMic:openMic ? {untilQuiet:() => page.untilQuiet?.()} : undefined});
    }
    speak(text, request, _startTurn, after) {
      this.spoken.push(text);
      (page.requests ??= []).push(request);
      if (after) after();
    }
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
    get handsFree() { return handsFree; }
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
    async load() { return page.savedRoom || null; }
  }
  const context = vm.createContext({setTimeout, clearTimeout, setInterval:() => 0, clearInterval() {}, queueMicrotask, structuredClone, AbortController, Event, URL, location:{}, crypto,
    performance:{now:() => page.now}, window:{addEventListener() {}},
    MutationObserver:class { observe() {} }, ResizeObserver:class { observe() {} },
    document:{getElementById:el, createElement:fakePart, createTextNode:text => text, querySelectorAll:() => [], querySelector:() => fakePart("")},
    solutionPanel:() => ({save() {}, load() {}, saveDraft() {}}), phaseTimes:() => [],
    WorkPanel:class { constructor() { this.input = el("work-answer"); } offer() {} close() {} show() {} }, RoomMedia, CallControls, PracticeSession});
  const scripts = ["open-mic", "look", "delivery", "coach-report", "group", "shared-work", "room"];
  context.page = page;
  const code = Object.fromEntries(scripts.map(name => [name, read(name + ".js")]));
  code["shared-work"] += "\nSharedWork = class extends SharedWork { constructor(...all) { super(...all); page.shared = this; } };";
  vm.runInContext(Object.values(code).join("\n"), context);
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

const GROUP = [{key:"lead", name:"Robin", title:"Hiring manager", film:"r.webm", picture:"r.webp"},
  {key:"partner", name:"Daniel", title:"Senior engineer", film:"d.webm", picture:"d.webp"}, {key:"third", name:"Emma", title:"Product lead", film:null}];

test("in a group each person says hello once and asks with an own voice", async () => {
  const page = await firstQuestion({people:GROUP, questions:4});
  assert.deepEqual([page.requests.at(-1).person, page.media.spoken.at(-1)], ["lead", "Question 1"]);
  await answer(page, "First.");
  page.answer({...nextQuestion, say:"Thanks.", person:"lead"});
  await settle();
  assert.deepEqual(page.media.spoken.slice(-3), ["Thanks.", "Hi, I'm Daniel, the senior engineer here.", "Question 2"]);
  assert.deepEqual(page.requests.slice(-3).map(request => request.person), ["lead", "partner", "partner"]);
  await answer(page, "Second.");
  page.answer({move:"probe", say:"How many?", origin:"AI", person:"partner"});
  await settle();
  await answer(page, "Five.");
  page.answer({move:"probe", say:"How did it help the users?", origin:"AI", person:"third"});
  await settle();
  assert.deepEqual(page.media.spoken.slice(-2), ["Hi, I'm Emma, the product lead here.", "How did it help the users?"]);
  assert.equal(page.requests.at(-1).soundOnly, true);
});

test("without a group a line has no person", async () => {
  const page = await firstQuestion();
  assert.deepEqual(Object.keys(page.requests.at(-1)), ["text"]);
});

test("the report sends the answers to the memory only when you allow it", async () => {
  for (const allowed of [true, false]) {
    const page = openRoom({data:{practised:"/practised", startLine:"Say a number today."}});
    page.el("remember-practice").checked = allowed;
    page.el("start").dispatchEvent({type:"click"});
    await settle();
    page.answer?.({});
    await settle();
    await answer(page, "Hello.");
    page.answer(nextQuestion);
    await settle();
    assert.equal(page.media.spoken.includes("Say a number today."), allowed);
    await answer(page, "I built it.");
    page.answer(nextQuestion);
    await settle();
    page.options.end();
    await settle();
    const report = page.posts.find(post => post.url === "/practised");
    assert.equal(Boolean(report), allowed);
    if (allowed) assert.deepEqual(JSON.parse(JSON.stringify(report.body.answers)), [{index:0, answers:["I built it."], pace:null}]);
  }
});

test("a question about your work does not end the interview question", async () => {
  const page = await firstQuestion({data:{workStep:"/work-step"}});
  const {shared} = page;
  shared.load({index:0, value:""});
  shared.ask("What does this loop do?");
  await answer(page, "It reads each number.");
  assert.deepEqual([page.snapshot().phase, page.snapshot().index, page.snapshot().entries.length], ["main", 0, 0]);
  assert.deepEqual(JSON.parse(JSON.stringify(shared.steps)), [{question:"What does this loop do?", reply:"It reads each number."}]);
  assert.match(page.media.spoken.at(-1), /go on/i);
  assert.equal(page.posts.filter(post => post.url === "/dialogue" && post.body.answer === "It reads each number.").length, 0);
  await answer(page, "My real answer.");
  assert.equal(page.posts.at(-1).body.answer, "My real answer.");
});

test("Robin asks after a pause in your work, one time for each change", async () => {
  const page = await firstQuestion({data:{workStep:"/work-step"}});
  const {shared} = page;
  shared.load({index:0, value:""});
  page.el("step-questions").checked = true;
  page.el("work-answer").value = "for i in nums:";
  const looking = shared.look();
  await settle();
  assert.equal(page.posts.at(-1).url, "/work-step");
  page.answer({question:"“for i in nums:” How many times?"});
  await looking;
  assert.equal(page.media.spoken.at(-1), "About your last step. How many times?");
  shared.close();
  const posts = page.posts.length;
  await shared.look();
  assert.equal(page.posts.length, posts);
});

const flow = value => JSON.parse(JSON.stringify(value));

async function openStep(page) {
  page.shared.load({index:0, value:""});
  page.shared.ask("What does this loop do?");
}

test("an open work question does not take the answer of the next question", async () => {
  for (const leave of ["skip", "pause"]) {
    const page = await firstQuestion({data:{workStep:"/work-step", save:"/save"}});
    await openStep(page);
    if (leave === "skip") page.el("skip").dispatchEvent({type:"click"});
    else {
      page.options.pause();
      page.el("resume").dispatchEvent({type:"click"});
    }
    await answer(page, "My real answer.");
    assert.deepEqual([page.posts.at(-1).url, page.posts.at(-1).body.answer], ["/dialogue", "My real answer."], leave);
  }
});

test("after a work answer and a pause the interview question is back", async () => {
  const page = await firstQuestion({data:{workStep:"/work-step", save:"/save"}});
  await openStep(page);
  await answer(page, "It reads each number.");
  page.options.pause();
  page.el("resume").dispatchEvent({type:"click"});
  assert.equal(page.el("prompt").textContent, "Question 1");
});

test("a typed work answer leaves your half written interview answer alone", async () => {
  const page = await firstQuestion({data:{workStep:"/work-step"}});
  await openStep(page);
  page.el("room-answer").value = "Half an answer";
  page.el("step-reply").value = "It counts.";
  page.shared.sendTyped();
  assert.equal(page.el("room-answer").value, "Half an answer");
  assert.equal(flow(page.shared.steps).at(-1).reply, "It counts.");
});

test("Robin asks at most six questions, also when you press Not now", async () => {
  const page = await firstQuestion({data:{workStep:"/work-step"}});
  const {shared} = page;
  shared.load({index:0, value:""});
  page.el("step-questions").checked = true;
  let asked = 0;
  for (let n = 0; n < 9; n++) {
    page.now += 60000;
    page.media.recording = null;
    page.el("work-answer").value = "line " + n;
    const looking = shared.look(), before = page.posts.length;
    await settle();
    if (page.posts.length >= before && shared.canAsk) page.answer({question:"Question about line " + n + "?"});
    await looking;
    asked += shared.open ? 1 : 0;
    shared.close();
  }
  assert.equal(asked, 6);
  shared.load({index:0, value:"", asked:flow(shared.work.asked)});
  assert.equal(shared.canAsk, false);
});

test("a fresh question in a finished group report has a speaker", async () => {
  const page = await firstQuestion({people:GROUP, questions:1, fresh:["A new question"]});
  await answer(page, "I built it.");
  page.answer(nextQuestion);
  await settle();
  const card = page.el("entries").children[0];
  const again = card.children.find(part => part.textContent === "Try a fresh question");
  again.onclick();
  assert.deepEqual([page.requests.at(-1).person, page.el("prompt").textContent], ["lead", "A new question"]);
});

test("an old report sends no answers, and your choice about the memory comes back", async () => {
  const saved = {phase:"report", index:1, entries:[{answer:"I built it.", retries:[]}], baseline:[], background:"", termsText:"", minutes:0, elapsed:9000, run:"a".repeat(32)};
  const sent = async (more, clearInLobby) => {
    const page = openRoom({data:{practised:"/practised", save:"/save"}, savedRoom:{...saved, ...more}});
    const box = page.el("remember-practice");
    box.checked = true;
    page.media.constructor.withOwnWords = () => "";
    await settle();
    if (clearInLobby) {
      box.checked = false;
      box.dispatchEvent({type:"change"});
    }
    page.el("restore").dispatchEvent({type:"click"});
    await settle();
    if (more.phase === "main") page.options.end();
    await settle();
    return flow(page.posts.filter(post => post.url === "/practised").map(post => post.body.answers.length));
  };
  assert.deepEqual(await sent({remembers:true}), [0]);
  assert.deepEqual(await sent({remembers:false}), []);
  assert.deepEqual(await sent({remembers:true, phase:"main"}), [1]);
  assert.deepEqual(await sent({remembers:false, phase:"main"}), []);
  assert.deepEqual(await sent({remembers:true, phase:"main"}, true), []);
});

test("the camera opens again after a pause when you use the look check", async () => {
  const page = openRoom({data:{look:"/look", save:"/save"}});
  let opened = 0;
  page.media.toggleCamera = () => { opened++; page.media.cameraStream = {}; };
  page.media.closeCamera = () => { page.media.cameraStream = null; };
  page.el("watch-look").checked = true;
  page.el("start").dispatchEvent({type:"click"});
  await settle();
  page.answer?.({});
  await settle();
  assert.equal(opened, 1);
  page.options.pause();
  assert.equal(page.media.cameraStream, null);
  page.el("resume").dispatchEvent({type:"click"});
  assert.equal(opened, 2);
});

test("with the microphone button, a spoken work answer goes to the work question", async () => {
  const page = openRoom({handsFree:false, data:{workStep:"/work-step"}});
  page.el("start").dispatchEvent({type:"click"});
  await settle();
  page.answer?.({});
  await settle();
  page.el("room-answer").value = "Hello.";
  page.el("send").dispatchEvent({type:"click"});
  await settle();
  page.answer(nextQuestion);
  await settle();
  await openStep(page);
  page.el("mic").dispatchEvent({type:"click"});
  await settle();
  page.el("mic").dispatchEvent({type:"click"});
  await settle();
  page.heard("It reads each number.");
  await settle();
  page.el("send").dispatchEvent({type:"click"});
  await settle();
  assert.equal(flow(page.shared.steps).at(-1).reply, "It reads each number.");
  await openStep(page);
  page.el("room-answer").value = "My typed answer.";
  page.el("send").dispatchEvent({type:"click"});
  await settle();
  assert.deepEqual([page.posts.at(-1).url, page.posts.at(-1).body.answer], ["/dialogue", "My typed answer."]);
});

test("a person who cannot join any more does not stop a saved group interview", async () => {
  const page = await firstQuestion({people:GROUP.slice(0, 2), questions:2, askers:["lead", "third"]});
  await answer(page, "First.");
  page.answer({...nextQuestion, person:"lead"});
  await settle();
  assert.deepEqual([page.el("prompt").textContent, page.requests.at(-1).person], ["Question 2", "lead"]);
});
