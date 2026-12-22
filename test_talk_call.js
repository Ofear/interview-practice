"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const context = vm.createContext({document:{getElementById:() => ({checked:true})}, setTimeout, clearTimeout});
const load = (file, name) => vm.runInContext(readFileSync(__dirname + "/static/" + file, "utf8") + "\n" + name, context);
context.document.getElementById = () => null;
const Talk = load("talk.js", "Talk");
const RoomMedia = load("room-media.js", "RoomMedia");
context.document.getElementById = () => ({checked:true});

test("the first sentence is spoken before the rest", () => {
  assert.deepEqual([...Talk.speechParts("Good question. A cache is a copy. It is fast.")], ["Good question.", "A cache is a copy. It is fast."]);
  assert.deepEqual([...Talk.speechParts("Only one sentence here.")], ["Only one sentence here."]);
});

test("a quiet room at the end does not add words", () => {
  assert.equal(Talk.withoutLastSound("I walked my dog. Mm-hmm."), "I walked my dog.");
  assert.equal(Talk.withoutLastSound("That never changes. Yeah."), "That never changes.");
  assert.equal(Talk.withoutLastSound("Yeah."), "Yeah.");
  assert.equal(Talk.withoutLastSound("Oh yeah."), "Oh yeah.");
});

test("Robin reacts to the kind of words", () => {
  assert.equal(Talk.reactionKind("I am so nervous about tomorrow."), "hard");
  assert.equal(Talk.reactionKind("tell me a joke"), "joke");
  assert.equal(Talk.reactionKind("What is a cache"), "question");
  assert.equal(Talk.reactionKind("I went to the park."), "plain");
});

test("old rows leave in blocks of eight", () => {
  assert.equal(Talk.recentStart(16, 0), 0);
  assert.equal(Talk.recentStart(17, 0), 8);
  assert.equal(Talk.recentStart(24, 8), 8);
  assert.equal(Talk.recentStart(25, 8), 16);
});

test("a prepared reply is used only for the same words and the same pause", () => {
  const talk = Object.create(Talk.prototype);
  const preview = {at:5, controller:new AbortController()};
  talk.preview = {preview, words:"hello", reply:"ready"};
  assert.equal(talk.preparedReply("hello", 5), "ready");
  talk.preview = {preview, words:"hello", reply:"ready"};
  assert.equal(talk.preparedReply("hello there", 5), null);
  talk.preview = {preview, words:"hello", reply:"ready"};
  preview.controller.abort();
  assert.equal(talk.preparedReply("hello", 5), null);
});

test("the two parts of a reply are made at the same time", () => {
  const talk = Object.create(Talk.prototype), made = [];
  talk.media = {prepare:(payload, slot, accept) => made.push([payload.text, slot, accept])};
  talk.prepareSpeech("Hi there. How are you?");
  assert.deepEqual(made, [["Hi there.", "prepared", "audio/wav"], ["How are you?", "probe", undefined]]);
});

function fakeCall(extra = {}) {
  const parts = {};
  context.document.getElementById = id => parts[id] ??= {checked:true, value:"", hidden:false, textContent:""};
  const talk = Object.create(Talk.prototype);
  talk.reset();
  Object.assign(talk, {active:true, room:{dataset:{}}, el:id => context.document.getElementById(id), shown:[], posts:[],
    call:{handsFree:true, muted:false, listenWhenReady() {}}, listeningSince:-60000, reactions:new Map(),
    media:{recording:{}, speaking:false, transcribing:null, cancelled:0, cancelMic() { this.cancelled++; }, stopVoice() {}, prepare() {}, speak(text) { talk.shown.push(text); }},
    show() {}, showLessonPlace() {}, ...extra});
  talk.call.caption = () => {};
  return talk;
}

test("with the microphone button Robin never cuts you off", async () => {
  const talk = fakeCall({post:async () => ({say:"A topic.", lesson:null})});
  context.document.hidden = false;
  context.performance = {now:() => 0};
  talk.call.handsFree = false;
  await talk.checkQuiet();
  assert.equal(talk.media.cancelled, 0);
  talk.call.handsFree = true;
  await talk.checkQuiet();
  assert.equal(talk.media.cancelled, 1);
});

test("an empty Send ends a spoken turn, and does nothing when you did not speak", () => {
  let finished = 0;
  const talk = fakeCall({finishSpeaking() { finished++; }, send() { assert.fail("nothing to send"); }});
  talk.sendTyped();
  assert.equal(finished, 0);
  talk.media.recording.started = true;
  talk.sendTyped();
  assert.equal(finished, 1);
});

test("a late quiet topic is dropped when something new happened", async () => {
  context.document.hidden = false;
  context.performance = {now:() => 0};
  for (const happens of [talk => { talk.media.recording = null; talk.media.transcribing = {}; }, talk => { talk.rows.push({you:"Teach me RAG.", robin:"Sure."}); },
    talk => { talk.media.recording.started = true; }]) {
    const talk = fakeCall();
    talk.post = async () => { happens(talk); return {say:"A topic.", lesson:null}; };
    await talk.checkQuiet();
    assert.equal(talk.media.cancelled, 0);
    assert.deepEqual(talk.shown, []);
  }
});

test("a lesson picked while Robin joins is kept", async () => {
  let arrive;
  const talk = fakeCall({active:false, opening:new Promise(resolve => { arrive = resolve; }), sent:[], send(words) { this.sent.push(words); }, post:async () => null});
  Object.assign(talk.media, {unlock:async () => {}});
  talk.call.state = () => {};
  talk.el("talk-log").replaceChildren = () => {};
  talk.el("after").hidden = true;
  const nextStep = () => new Promise(resolve => setTimeout(resolve, 5));
  const joined = talk.begin();
  await nextStep();
  talk.askForLesson("RAG");
  arrive({say:"Hi.", lesson:null});
  await joined;
  await nextStep();
  assert.deepEqual(talk.sent, ["Teach me about RAG."]);
  assert.deepEqual(talk.shown, []);
});

test("\"do not remember that\" is sent for saving also from inside a lesson", () => {
  const talk = fakeCall();
  talk.lesson = {id:"rag", step:0};
  talk.say({say:"Okay.", lesson:talk.lesson, forget:"last"}, "Don't remember that.");
  assert.deepEqual([...talk.outsideLesson], ["Don't remember that."]);
});

test("\"forget everything\" keeps nothing from this call, also a finished lesson and later words", async () => {
  const talk = fakeCall();
  let sent = 0;
  const saveMemory = Talk.prototype.saveMemory;
  talk.keepNothing = false;
  talk.finished.push("rag");
  talk.outsideLesson.push("My wife is ill and I am scared.");
  talk.say({say:"Okay.", lesson:null, forget:"all"}, "Don't remember anything from this call.");
  talk.outsideLesson.push("I have an exam on Friday.");
  talk.el("remember").checked = true;
  talk.room.dataset.remember = "/talk/remember";
  context.fetch = () => { sent++; return Promise.resolve({ok:true, json:() => ({added:1})}); };
  assert.equal(await saveMemory.call(talk), null);
  assert.equal(sent, 0);
});

test("reaction sounds are made once, one after the other, and a broken one is not used", async () => {
  const talk = fakeCall();
  let open = 0, most = 0, made = 0;
  talk.reactionsAsked = false;
  talk.reactions = new Map();
  talk.media.makeTurn = () => {
    const broken = made++ === 0;
    most = Math.max(most, ++open);
    return {first:new Promise((resolve, reject) => setTimeout(() => { open--; broken ? reject(new Error("no sound")) : resolve(); }, 1))};
  };
  const prepareReactions = Talk.prototype.prepareReactions;
  await prepareReactions.call(talk);
  await prepareReactions.call(talk);
  assert.equal(most, 1);
  assert.equal(talk.reactions.size, made - 1);
});

test("only the newest turns are sent when a talk is very long", () => {
  const turns = Array.from({length:100}, (_, number) => String(number).padEnd(1000, "x"));
  const sent = Talk.newestTurns(turns);
  assert.equal(sent.length, 40);
  assert.equal(sent.at(-1), turns.at(-1));
});

test("interrupting a short reaction does not hold back the reply", async () => {
  const talk = fakeCall();
  talk.reactions.set("Mm-hm.", {});
  const waiting = talk.reactWhileWaiting(new Promise(() => {}), "I went to the park.");
  await new Promise(resolve => setTimeout(resolve, Talk.REACTION_AFTER_MS + 30));
  talk.waiting = true;
  talk.interrupt();
  const stoppedAt = Date.now();
  await waiting;
  assert.ok(Date.now() - stoppedAt < 500);
  assert.deepEqual(talk.shown, ["Mm-hm."]);
});
