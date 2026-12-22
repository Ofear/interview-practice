"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const clock = {ms:0};
const context = vm.createContext({performance:{now:() => clock.ms}, crypto, AbortController, setTimeout, clearTimeout,
  document:{getElementById:() => ({checked:true})}});
const load = (file, name) => vm.runInContext(readFileSync(__dirname + "/static/" + file, "utf8") + "\n" + name, context);
const OpenMic = load("open-mic.js", "OpenMic");
const RoomMedia = load("room-media.js", "RoomMedia");
const CallControls = load("call.js", "CallControls");

const RATE = 48000, SIZE = 2048;
function makeRandom(seed) {
  let state = seed;
  return () => { state = (state * 16807) % 2147483647; return state / 2147483647 * 2 - 1; };
}
// A made-up voice: words of about .2 s with a new pitch each time.
function makeVoice(seconds, seed) {
  const random = makeRandom(seed), sound = new Float32Array(seconds * RATE);
  let pitch = 150, phase = 0;
  for (let i = 0; i < sound.length; i++) {
    if (i % 9600 === 0) pitch = 160 + 70 * random();
    phase += 2 * Math.PI * pitch / RATE;
    sound[i] = .12 * Math.abs(Math.sin(Math.PI * i / 9600)) * (Math.sin(phase) + .5 * Math.sin(3 * phase) + .3 * random());
  }
  return sound;
}

const settle = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };

// Plays one sound into the open microphone while Robin speaks. words(t) is what the live reader heard until then.
async function listen({you = () => 0, robin = new Float32Array(20 * RATE), echo = 0, noise = 0, words = () => "", seconds = 6, line = "", isOpen = () => true, afterEach = () => {}, onSpeech = () => {}, playing = {}}) {
  const events = [], random = makeRandom(5);
  let now = 0;
  const media = {audio:{sampleRate:RATE}, room:{dataset:{live:"/live"}}, playing, lineStartedAt:0, line, volumes:[],
    setVolume(volume) { this.volumes.push(volume); }, lastLines:() => line, discardLive() {}, pcm:() => new ArrayBuffer(2),
    livePart:async (_speech, mode) => words(now, mode),
    robinSound(from, to) { const start = Math.round((now - from) * RATE); return Float32Array.from({length:Math.round((from - to) * RATE)}, (_, i) => robin[start + i] || 0); }};
  const mic = new OpenMic(media, isOpen, speech => { events.push({at:now, ...speech}); return onSpeech(); });
  mic.rate = RATE;
  for (let first = 0; first < seconds * RATE; first += SIZE) {
    const data = Float32Array.from({length:SIZE}, (_, i) => {
      const place = first + i;
      return you(place / RATE, place) + echo * (robin[place - 4800] || 0) + noise * random();
    });
    now = (first + SIZE) / RATE;
    clock.ms = now * 1000;
    mic.hear(data);
    afterEach(mic);
    await settle();
  }
  return {events, media, mic};
}
const yourVoice = makeVoice(20, 11), robinVoice = makeVoice(20, 99);
const youFrom = (start, end, level = 1) => (t, place) => t >= start && t < end ? level * yourVoice[place] : 0;

test("\"mm-hm\" and \"okay\" show that you listen, other words stop Robin", () => {
  for (const text of ["Mm-hmm.", "MMH", "Yeah, right.", "Okay.", "I see.", "Uh-huh", ""]) assert.equal(OpenMic.wantsToSpeak(text, true), false, text);
  for (const text of ["Stop.", "Wait", "No", "Robin?", "Sorry", "what about jazz"]) assert.equal(OpenMic.wantsToSpeak(text, false), true, text);
  assert.equal(OpenMic.wantsToSpeak("Mountains", false), false, "one word can still change");
  assert.equal(OpenMic.wantsToSpeak("Mountains", true), true);
});

test("Robin's own words from the speaker are not yours", () => {
  const line = "Mountains are huge things. They look like giant wrinkles on the earth.";
  assert.equal(OpenMic.isEcho("Tins are huge things.", line), true);
  assert.equal(OpenMic.isEcho("look like giant wrinkles", line), true);
  assert.equal(OpenMic.isEcho("Are there huge trains too?", line), false);
  assert.equal(OpenMic.isEcho("Wait, tell me about the sea.", line), false);
  assert.equal(OpenMic.isEcho("earth", line), false);
});

test("words right after Robin starts belong to your turn, but not \"sorry, what?\"", () => {
  assert.equal(OpenMic.isTurnGoingOn({text:"and I also", startedAt:1500}, 1000), true);
  assert.equal(OpenMic.isTurnGoingOn({text:"and I also", startedAt:3000}, 1000), false);
  assert.equal(OpenMic.isTurnGoingOn({text:"Sorry, what?", startedAt:1500}, 1000), false);
  assert.equal(OpenMic.isTurnGoingOn({text:"and I also", startedAt:9000}, 0), true, "you did not hear her yet");
});

test("an echo is the same sound as Robin's, your voice is not", () => {
  const outline = sound => OpenMic.outline(sound, 12), part = (sound, start) => sound.slice(start, start + 24576);
  const robin = outline(robinVoice.slice(40000 - 33600, 40000 + 24576));
  assert.ok(OpenMic.sameSound(outline(part(robinVoice, 40000 - 9600).map(value => value * .2)), robin) > .9);
  assert.ok(OpenMic.sameSound(outline(part(yourVoice, 40000)), robin) < .3);
  assert.equal(OpenMic.sameSound(outline(part(yourVoice, 40000)), new Float32Array(robin.length)), 0);
});

test("Robin gets quieter when you start, and you get the turn when real words come", async () => {
  const {events, media, mic} = await listen({you:youFrom(2, 4), words:t => t > 2.8 ? "Wait, stop" : ""});
  assert.equal(events.length, 1);
  assert.ok(events[0].at > 2.7 && events[0].at < 3.1, `at ${events[0].at}`);
  assert.ok(events[0].startedAt > 2000 && events[0].startedAt < 2500);
  assert.equal(media.volumes[0], .3);
  const speech = mic.handOver();
  assert.ok(speech.chunks.length * SIZE / RATE > 4.3, "the first word and all later sound are kept");
  assert.equal(mic.speech, null);
});

test("a listening sound does not stop her, and her volume comes back", async () => {
  const {events, media} = await listen({you:youFrom(2, 2.6), words:t => t > 2.4 ? "Mm-hmm." : ""});
  assert.deepEqual(events, []);
  assert.deepEqual(media.volumes, [.3, 1]);
});

test("her own echo does not stop her, but you do, also over the echo", async () => {
  const quiet = await listen({robin:robinVoice, echo:.4, words:() => "They always have the car", seconds:8});
  assert.deepEqual(quiet.events, []);
  assert.deepEqual(quiet.media.volumes, [], "she also does not get quieter");
  const both = await listen({robin:robinVoice, echo:.15, you:youFrom(4, 7), words:t => t > 4.8 ? "Hold on, what is" : "They always have", seconds:8});
  assert.equal(both.events.length, 1);
  assert.ok(both.events[0].at > 4 && both.events[0].at < 6, `at ${both.events[0].at}`);
});

test("a fan does not count as your voice, and you are heard over it", async () => {
  const alone = await listen({noise:.03, words:() => "", seconds:8});
  assert.deepEqual(alone.events, []);
  assert.equal(alone.mic.speech, null);
  const {events} = await listen({noise:.03, you:youFrom(4, 6), words:t => t > 4.9 ? "Wait, stop" : "", seconds:8});
  assert.equal(events.length, 1);
});

test("a listening sound at the start of her echo does not stop her, but \"stop\" does", async () => {
  const call = text => listen({robin:robinVoice, echo:.3, you:youFrom(1.2, 1.7), words:t => t > 2.2 ? text : "", seconds:5});
  assert.deepEqual((await call("And alright, how much")).events, []);
  assert.equal((await call("Stop how much")).events.length, 1);
});

test("you are heard when you start in the same moment as Robin", async () => {
  const later = new Float32Array(20 * RATE);
  later.set(robinVoice.slice(0, 17 * RATE), 3 * RATE);
  const {events} = await listen({robin:later, echo:.3, you:youFrom(2.9, 4.2), words:t => t > 3.9 ? "I like music" : "", seconds:5});
  assert.equal(events.length, 1);
  assert.ok(events[0].startedAt < 3300, `started at ${events[0].startedAt}`);
});

test("when her line ends while you speak, also one word or \"yeah\" is an answer, and a fan is not", async () => {
  for (const [text, count] of [["Yeah", 1], ["Mountains", 1], ["", 0]]) {
    const {events} = await listen({you:youFrom(2, 9), words:t => t > 2.8 ? text : "", seconds:4, afterEach:mic => { if (mic.speech) mic.speech.lineEnded = true; }});
    assert.equal(events.length, count, text);
  }
});

test("one unknown word does not stop her while she speaks, but it counts while she thinks", async () => {
  const say = playing => listen({you:youFrom(2, 2.6), words:t => t > 2.4 ? "Waterworks." : "", playing});
  assert.deepEqual((await say({})).events, []);
  assert.equal((await say(null)).events.length, 1);
});

test("when the page does not take the turn, Robin gets her volume back", async () => {
  const {events, media, mic} = await listen({you:youFrom(2, 2.9), words:t => t > 2.8 ? "Wait, stop" : "", seconds:3.2, onSpeech:() => false});
  assert.equal(events.length, 1);
  assert.equal(media.volumes.at(-1), 1);
  assert.equal(mic.speech, null);
});

test("in your own turn the open microphone keeps nothing", async () => {
  const {events, mic} = await listen({you:youFrom(2, 5), words:() => "Wait, stop", isOpen:() => false});
  assert.deepEqual(events, []);
  assert.equal(mic.recent.length, 0);
});

test("Robin waits with her reply while you speak, but not for ever", async () => {
  clock.ms = 0;
  const mic = new OpenMic({setVolume() {}, discardLive() {}}, () => true, () => {});
  await mic.untilQuiet();
  mic.speech = {controller:new AbortController(), startedAt:0};
  let isFree = false;
  const waiting = mic.untilQuiet().then(() => { isFree = true; });
  await new Promise(resolve => setTimeout(resolve, 60));
  assert.equal(isFree, false);
  mic.letGo();
  await waiting;
  mic.speech = {startedAt:0};
  clock.ms = OpenMic.FIRST_WORDS_MS + 1;
  await mic.untilQuiet();
  mic.speech = {startedAt:0, text:"And then"};
  clock.ms = 0;
  setTimeout(() => { clock.ms = OpenMic.LONGEST_WAIT_MS + 1; }, 10);
  await mic.untilQuiet();
});

test("words from before your turn are its start, without Robin's own sentence", () => {
  const media = Object.create(RoomMedia.prototype);
  Object.assign(media, {audio:{sampleRate:RATE}, openMic:{endHandOver() { this.ended = true; }}});
  clock.ms = 10000;
  const chunks = Array.from({length:40}, (_, n) => n < 30 ? yourVoice.slice(n * SIZE, (n + 1) * SIZE) : new Float32Array(SIZE));
  const rec = {chunks:[], count:0, early:{chunks, roomPowers:Array(20).fill(1e-7), mayBeEcho:true, wanted:true, robinLines:"Of course. A cache keeps a copy."}};
  media.startWithEarlyWords(rec);
  assert.equal(rec.started, true);
  assert.equal(rec.count, 40 * SIZE);
  assert.equal(rec.early, null);
  assert.equal(media.openMic.ended, true);
  const quietMs = 10000 - rec.lastVoiceAt;
  assert.ok(quietMs > 400 && quietMs < 520, `quiet for ${quietMs}`);
  assert.equal(media.withoutRobin(rec, "Of course. Wait, what is a cache?"), "Wait, what is a cache?");
  assert.equal(media.withoutRobin(rec, "Of course."), "");
  assert.equal(media.withoutRobin({}, "Of course."), "Of course.");
});

test("the microphone does not stay on when the call ended before it was ready", async () => {
  const track = {readyState:"live", stopped:false, stop() { this.stopped = true; }};
  context.navigator = {mediaDevices:{getUserMedia:async () => ({getTracks:() => [track], getAudioTracks:() => [track]})}};
  const media = Object.create(RoomMedia.prototype);
  Object.assign(media, {room:{dataset:{fastTurns:"1"}}, openMic:{on:false}});
  await assert.rejects(media.handsFreeStream());
  assert.equal(track.stopped, true);
  assert.equal(media.turnStream, undefined);
  track.stopped = false;
  media.openMic.on = true;
  assert.equal(await media.handsFreeStream(), media.turnStream);
  assert.equal(track.stopped, false);
});

test("without the open microphone each turn asks for its own stream, with the old settings", async () => {
  const asked = [];
  context.navigator = {mediaDevices:{getUserMedia:async ({audio}) => { asked.push(audio); return {}; }}};
  const media = Object.create(RoomMedia.prototype);
  media.room = {dataset:{fastTurns:"1"}};
  const [first, second] = await Promise.all([media.handsFreeStream(), media.handsFreeStream()]);
  assert.notEqual(first, second);
  assert.equal(media.turnStream, undefined);
  assert.equal(asked[0].echoCancellation, false);
});

test("Robin remembers only the words that you heard", () => {
  const media = Object.create(RoomMedia.prototype);
  Object.assign(media, {line:"one two three four five six seven eight nine ten", playing:{buffer:{duration:10}}, lineClock:() => 4});
  assert.equal(media.wordsSaid(), "one two three four");
  media.playing = null;
  assert.equal(media.wordsSaid(), "");
});

test("a page waits less for the end of a turn only while the open microphone works", async () => {
  const media = Object.create(RoomMedia.prototype);
  Object.assign(media, {room:{dataset:{turnEnd:"/end"}}, pauses:{sure:1.85, unsure:2.36}, quickPauses:{sure:.7, unsure:1.8}});
  const rec = {continuous:true, lastVoiceAt:5, turnCheck:{at:5, chance:.95}};
  assert.equal(media.turnIsOver(rec, .8, .4), false);
  media.openMic = {stream:{}};
  assert.equal(media.turnIsOver(rec, .8, .4), true);
  rec.turnCheck.chance = .3;
  assert.equal(media.turnIsOver(rec, .8, .4), false);
  assert.equal(media.turnIsOver(rec, 1.9, .4), true);
});

test("you can go on at once after your turn ended, because the room is already known", async () => {
  const {events} = await listen({you:youFrom(1, 2.6), isOpen:() => clock.ms > 2300, words:t => t > 2.9 ? "And I also" : "", seconds:4});
  assert.equal(events.length, 1);
  assert.ok(events[0].startedAt < 2600, `started at ${events[0].startedAt}`);
});

test("Robin's end waits for your first words before a new turn starts", async () => {
  const call = Object.create(CallControls.prototype);
  let quiet, listened = 0;
  Object.assign(call, {listenWhenReady() { listened++; }, media:{openMic:{speech:{}, untilQuiet:() => new Promise(resolve => { quiet = resolve; })}}});
  const listening = call.listenAfterLine();
  await settle();
  assert.equal(call.media.openMic.speech.lineEnded, true);
  assert.equal(listened, 0);
  quiet();
  await listening;
  assert.equal(listened, 1);
  call.media = {};
  await call.listenAfterLine();
  assert.equal(listened, 2);
});

test("only a hands-free page with the switch on gets the open microphone", () => {
  const make = (dataset, options) => {
    const part = () => ({addEventListener() {}, setAttribute() {}, classList:{toggle() {}}, querySelector:() => ({}), dataset:{}});
    context.document = {addEventListener() {}, getElementById:part};
    context.window = {addEventListener() {}};
    context.MutationObserver = class { observe() {} };
    const media = {};
    new CallControls({...part(), dataset}, media, options);
    return Boolean(media.openMic);
  };
  const youSpeak = () => {};
  assert.equal(make({handsfree:"1", openMic:"1"}, {youSpeak}), true);
  assert.equal(make({handsfree:"1", openMic:"0"}, {youSpeak}), false);
  assert.equal(make({handsfree:"0", openMic:"1"}, {youSpeak}), false);
  assert.equal(make({handsfree:"1", openMic:"1"}, {}), false);
});

test("the page knows when you first heard Robin's reply, not her later sentences", () => {
  const media = Object.create(RoomMedia.prototype);
  media.robinHeardAt = 0;
  clock.ms = 5000;
  media.noteVoiceStart();
  clock.ms = 9000;
  media.noteVoiceStart();
  assert.deepEqual([media.robinHeardAt, media.lineStartedAt], [5000, 9000]);
});
