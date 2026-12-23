"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const context = vm.createContext({document:{getElementById:() => ({checked:true})}, setTimeout, clearTimeout, AbortController, TextDecoderStream, Event});
const load = (file, name) => vm.runInContext(readFileSync(__dirname + "/../../robin/static/js/" + file, "utf8") + "\n" + name, context);
context.document.getElementById = () => null;
const Talk = load("talk.js", "Talk");
const RoomMedia = load("room-media.js", "RoomMedia");
const OpenMic = load("open-mic.js", "OpenMic");
context.document.getElementById = () => ({checked:true});

test("the first sentence is spoken before the rest", () => {
  assert.deepEqual([...Talk.speechParts("Good question. A cache is a copy. It is fast.")], ["Good question.", "A cache is a copy. It is fast."]);
  assert.deepEqual([...Talk.speechParts("Only one sentence here.")], ["Only one sentence here."]);
  const long = "Good choice. A cache keeps a copy of data in a faster place. Yes. It reads the database only when the copy is missing. Which data is good for it?";
  assert.deepEqual([...Talk.speechParts(long)], ["Good choice.", "A cache keeps a copy of data in a faster place.", "Yes. It reads the database only when the copy is missing.", "Which data is good for it?"]);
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
  talk.media = {canShowVideo:() => true, prepare:(payload, slot, accept) => made.push([payload.text, slot, accept])};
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
    media:{recording:{}, speaking:false, transcribing:null, cancelled:0, cancelMic() { this.cancelled++; }, stopVoice() {}, prepare() {}, canShowVideo:() => true, speak(text) { talk.shown.push(text); }},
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
  talk.waiting = true;
  const waiting = talk.reactWhileWaiting(new Promise(() => {}), "I went to the park.");
  await new Promise(resolve => setTimeout(resolve, Talk.REACTION_AFTER_MS + 30));
  talk.interrupt();
  const stoppedAt = Date.now();
  await waiting;
  assert.ok(Date.now() - stoppedAt < 500);
  assert.deepEqual(talk.shown, ["Mm-hm."]);
});

// A call where Robin's replies come from replies(words). Each spoken part ends at once, unless holdVoice is set.
function liveCall(replies, {holdVoice = false} = {}) {
  const log = [];
  const talk = fakeCall({sent:[], listened:0});
  delete talk.show;
  talk.el("talk-log").children = log;
  Object.assign(talk, {listen() { this.listened++; }, show(who, text) { const row = {who, text, remove() { log.splice(log.indexOf(row), 1); }, querySelector:() => ({set textContent(value) { row.text = value; }})}; log.push(row); },
    askRobin(words) { this.sent.push(words); return replies(words); }, reactWhileWaiting:async () => {}});
  Object.defineProperty(log, "lastElementChild", {get:() => log.at(-1)});
  talk.el("talk-log").lastElementChild = null;
  Object.defineProperty(talk.el("talk-log"), "lastElementChild", {get:() => log.at(-1)});
  talk.room.dispatchEvent = event => { talk.finishedSpeaking = event.type === "interviewer-finished"; };
  Object.assign(talk.media, {speaking:true, wordsSaid:() => "A cache keeps", speak(text, _payload, _start, after) { talk.shown.push(text); if (!holdVoice) after(); }});
  return {talk, log};
}
const settle = () => new Promise(resolve => setTimeout(resolve, 5));
const ready = say => ({first:Promise.resolve(""), turn:Promise.resolve({say, lesson:null})});

test("Robin says her first sentence before the whole reply is there, and says it once", async () => {
  let finish;
  const {talk} = liveCall(() => ({first:Promise.resolve("Good question."), turn:new Promise(resolve => { finish = resolve; })}));
  const sending = talk.send("What is a cache?", true);
  await settle();
  assert.deepEqual(talk.shown, ["Good question."]);
  assert.equal(talk.waiting, true);
  finish({say:"Good question. A cache is a copy.", lesson:null});
  await sending;
  await settle();
  assert.deepEqual(talk.shown, ["Good question.", "A cache is a copy."]);
  assert.equal(talk.finishedSpeaking, true);
});

test("when you go on while Robin thinks, your words become one turn", async () => {
  let answer;
  const {talk, log} = liveCall(words => talk.sent.length === 1 ? {first:new Promise(() => {}), turn:new Promise(resolve => { answer = resolve; })} : ready("Nice, music."));
  talk.send("I like music.", true);
  await settle();
  talk.youSpeak({text:"And I", startedAt:0});
  assert.equal(talk.waiting, false);
  assert.equal(talk.listened, 1);
  assert.equal(log.length, 0);
  answer({say:"Old answer.", lesson:null});
  talk.media.transcribe = async () => "And I play the guitar.";
  await talk.finishSpeaking();
  await settle();
  assert.deepEqual(talk.sent, ["I like music.", "I like music. And I play the guitar."]);
  assert.deepEqual(talk.shown, ["Nice, music."]);
  assert.deepEqual(log.map(row => row.text), ["I like music. And I play the guitar.", "Nice, music."]);
  assert.deepEqual([...talk.outsideLesson], ["I like music. And I play the guitar."]);
  assert.equal(talk.rows.length, 1);
});

test("when the new sound had no words, Robin still answers the first words", async () => {
  const {talk} = liveCall(() => ready("Nice."));
  talk.unanswered = "I like music.";
  talk.media.transcribe = async () => "";
  await talk.finishSpeaking();
  await settle();
  assert.deepEqual(talk.sent, ["I like music."]);
});

test("words that start while your last words are read are not lost", async () => {
  const {talk} = liveCall(() => ready("Nice."));
  let ready1;
  talk.media.transcribe = () => { talk.media.transcribing = {}; return new Promise(resolve => { ready1 = resolve; }); };
  const reading = talk.finishSpeaking();
  talk.youSpeak({text:"And I", startedAt:0});
  talk.media.transcribing = null;
  ready1("I like music.");
  await reading;
  assert.deepEqual(talk.sent, []);
  assert.equal(talk.unanswered, "I like music.");
});

test("a real interruption keeps only what Robin said until then", async () => {
  context.performance = {now:() => 60000};
  const {talk, log} = liveCall(() => ready("Sure. A cache keeps a copy of data in a faster place."), {holdVoice:true});
  talk.send("What is a cache?", true);
  await settle();
  talk.media.robinHeardAt = 1000;
  talk.youSpeak({text:"Wait, stop", startedAt:9000});
  assert.equal(talk.rows.at(-1).robin, "A cache keeps …");
  assert.equal(log.at(-1).text, "A cache keeps …");
  assert.equal(talk.unanswered, "");
  assert.equal(talk.listened, 1);
});

test("a taken back turn also takes back the lesson step", async () => {
  context.performance = {now:() => 0};
  const {talk} = liveCall(() => ({first:Promise.resolve(""), turn:Promise.resolve({say:"Step two.", lesson:{id:"rag", step:1}, finished:"rag"})}), {holdVoice:true});
  talk.lesson = {id:"rag", step:0};
  talk.send("It finds text.", true);
  await settle();
  assert.equal(talk.lesson.step, 1);
  talk.youSpeak({text:"and then it", startedAt:300});
  assert.equal(talk.lesson.step, 0);
  assert.deepEqual([...talk.finished], []);
  assert.equal(talk.rows.length, 0);
  assert.equal(talk.unanswered, "It finds text.");
});

test("a reply is read line by line: first the first sentence, then the whole turn", async () => {
  const talk = fakeCall();
  const chunks = ['{"first": "Good', ' question."}\n{"tu', 'rn": {"say": "Good question. Yes."}}\n'];
  talk.ask = async () => ({body:new ReadableStream({start(stream) { for (const chunk of chunks) stream.enqueue(new TextEncoder().encode(chunk)); stream.close(); }})});
  const reply = talk.askRobin("Is it?", true);
  assert.equal(await reply.first, "Good question.");
  assert.equal((await reply.turn).say, "Good question. Yes.");
  talk.ask = async () => { throw new Error("offline"); };
  const broken = talk.askRobin("Is it?", true);
  assert.equal(await broken.turn, null);
  assert.equal(await broken.first, "");
});

test("when you speak between two sentences, Robin does not start the next one", async () => {
  context.performance = {now:() => 60000};
  let quiet;
  const {talk} = liveCall(() => ready("Sure. A cache keeps a copy of data in a faster place."));
  talk.media.openMic = {untilQuiet:() => talk.shown.length ? new Promise(resolve => { quiet = resolve; }) : Promise.resolve()};
  await talk.send("What is a cache?", true);
  await settle();
  assert.deepEqual(talk.shown, ["Sure."]);
  talk.media.speaking = false;
  talk.media.wordsSaid = () => "";
  talk.media.robinHeardAt = 1000;
  talk.youSpeak({text:"Wait, stop", startedAt:9000});
  quiet();
  await settle();
  assert.deepEqual(talk.shown, ["Sure."]);
  assert.equal(talk.rows.at(-1).robin, "Sure. …");
});

test("an answer to a topic that Robin started does not take back older words", async () => {
  context.document.hidden = false;
  context.performance = {now:() => 60000};
  const {talk} = liveCall(() => ready("Nice."));
  await talk.send("I like music.", true);
  await settle();
  Object.assign(talk, {post:async () => ({say:"Do you like maps?", lesson:null}), listeningSince:-60000});
  Object.assign(talk.media, {speaking:false, recording:{}});
  await talk.checkQuiet();
  talk.media.robinHeardAt = 60000;
  talk.youSpeak({text:"I do like", startedAt:60300});
  assert.equal(talk.unanswered, "");
  assert.equal(talk.rows.length, 2);
});

test("a new turn is sent also when you spoke while the last one was read", async () => {
  const {talk} = liveCall(() => ready("Nice."));
  talk.goesOn = true;
  delete talk.listen;
  Object.assign(talk.media, {recording:null, record:async () => {}});
  await talk.listen();
  talk.media.transcribe = async () => "A full answer.";
  await talk.finishSpeaking();
  assert.deepEqual(talk.sent, ["A full answer."]);
  talk.goesOn = true;
  talk.reset();
  assert.equal(talk.goesOn, false);
});

test("a newer turn may stop the reply to a spoken turn, not to a typed one", async () => {
  for (const spoken of [true, false]) {
    const talk = fakeCall();
    let body;
    talk.ask = async (_name, data) => { body = data; throw new Error("offline"); };
    await talk.askRobin("Hi", spoken).turn;
    assert.equal(body.preview, spoken);
  }
});

test("without video also the last part is prepared as sound", () => {
  const talk = Object.create(Talk.prototype), made = [];
  talk.media = {canShowVideo:() => false, prepare:(payload, slot, accept) => made.push(accept)};
  talk.prepareSpeech("Hi there. How are you?");
  assert.deepEqual(made, ["audio/wav", "audio/wav"]);
});

test("\"sorry, what?\" and the button also stop her early first sentence, and she remembers only that", async () => {
  for (const stop of [talk => talk.youSpeak({text:"Sorry, what?", startedAt:300}), talk => talk.interrupt()]) {
    const controller = new AbortController();
    let finish;
    const {talk, log} = liveCall(() => ({first:Promise.resolve("A cache keeps a copy."), turn:new Promise(resolve => { finish = resolve; }), controller}), {holdVoice:true});
    const sending = talk.send("What is a cache?", true);
    await settle();
    stop(talk);
    assert.equal(controller.signal.aborted, true);
    finish({say:"A cache keeps a copy. It is fast.", lesson:null});
    await sending;
    await settle();
    assert.deepEqual(talk.shown, ["A cache keeps a copy."]);
    assert.deepEqual([...talk.rows].map(row => ({...row})), [{you:"What is a cache?", robin:"A cache keeps …"}]);
    assert.deepEqual(log.map(row => row.text), ["What is a cache?", "A cache keeps …"]);
    assert.equal(talk.waiting, false);
    assert.equal(talk.unanswered, "");
  }
});

test("Robin does not start her reply while you speak", async () => {
  let quiet;
  const {talk} = liveCall(() => ready("Nice."));
  talk.media.openMic = {untilQuiet:() => new Promise(resolve => { quiet = resolve; })};
  talk.send("I like music.", true);
  await settle();
  assert.deepEqual(talk.shown, []);
  quiet();
  await settle();
  assert.deepEqual(talk.shown, ["Nice."]);
});

test("\"forget everything\" stays true when you go on speaking", async () => {
  context.performance = {now:() => 0};
  const {talk} = liveCall(() => ({first:Promise.resolve(""), turn:Promise.resolve({say:"Okay.", lesson:null, forget:"all"})}), {holdVoice:true});
  await talk.send("Forget everything I said.", true);
  talk.youSpeak({text:"and also", startedAt:300});
  assert.equal(talk.keepNothing, true);
});

test("a typed message over her voice is answered, also when you then add words by voice", async () => {
  context.performance = {now:() => 60000};
  const {talk} = liveCall(words => words === "What is RAG?" ? {first:new Promise(() => {}), turn:new Promise(() => {}), controller:new AbortController()} : ready("Sure. A cache keeps a copy of data in a faster place."), {holdVoice:true});
  await talk.send("What is a cache?", true);
  talk.media.robinHeardAt = 1000;
  talk.send("What is RAG?");
  await settle();
  assert.equal(talk.rows.at(-1).robin, "A cache keeps …", "she remembers only what you heard");
  talk.youSpeak({text:"and why", startedAt:59000});
  assert.equal(talk.unanswered, "What is RAG?");
  assert.equal(talk.rows.length, 1);
});

test("an interrupted reply is not asked again, a failed one is", async () => {
  let fail;
  const {talk} = liveCall(() => ({first:Promise.resolve("A cache keeps a copy."), turn:new Promise(resolve => { fail = () => resolve(null); }), controller:new AbortController()}), {holdVoice:true});
  const sending = talk.send("What is a cache?", true);
  await settle();
  talk.interrupt();
  fail();
  await sending;
  assert.equal(talk.sent.length, 1);
  const second = liveCall(() => second.talk.sent.length === 1 ? {first:Promise.resolve(""), turn:Promise.resolve(null)} : ready("Here I am."));
  await second.talk.send("Hello?", true);
  assert.deepEqual(second.talk.shown, ["Here I am."]);
});

test("when you turn the sound off, you can still read her whole line and then speak", async () => {
  const {talk, log} = liveCall(() => ready("Sure. A cache keeps a copy of data in a faster place."), {holdVoice:true});
  await talk.send("What is a cache?", true);
  talk.media.speak = (_text, _payload, _start, after) => after();
  talk.goOnInWriting();
  await settle();
  assert.equal(log.at(-1).text, "Sure. A cache keeps a copy of data in a faster place.");
  assert.equal(talk.rows.at(-1).robin, log.at(-1).text);
  assert.equal(talk.finishedSpeaking, true);
});
