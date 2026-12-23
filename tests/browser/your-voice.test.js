"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const clock = {ms:100000};
const context = vm.createContext({performance:{now:() => clock.ms}, crypto, AbortController, AbortSignal, Event, CustomEvent, setTimeout, clearTimeout, queueMicrotask,
  document:{getElementById:() => ({checked:true, hidden:true, textContent:""})}});
const load = (file, name) => vm.runInContext(readFileSync(__dirname + "/../../robin/static/js/" + file, "utf8") + "\n" + name, context);
const YourVoice = load("your-voice.js", "YourVoice");
const TurnVoices = vm.runInContext("TurnVoices", context);
const OpenMic = load("open-mic.js", "OpenMic");
const RoomMedia = load("room-media.js", "RoomMedia");
const CallControls = load("call.js", "CallControls");

const RATE = 48000, SIZE = 2048;
const settle = async () => { for (let i = 0; i < 40; i++) await Promise.resolve(); };
// A made-up voice check: the first number says who speaks. `you` 1 is your voice, 0 is another person.
const numbers = you => [you, Math.sqrt(1 - you * you), 0];
const ROBIN = [0, 0, 1];
const chunk = (volume, who = 1) => Object.assign(new Float32Array(SIZE).fill(volume), {who});

function makeVoice({saved, fail = false} = {}) {
  const room = new EventTarget();
  room.dataset = {voiceNumbers:"/voice/numbers", yourVoice:saved ? JSON.stringify(saved) : "null", live:"/live"};
  const asked = [];
  const media = {room, audio:{sampleRate:RATE}, pcm:chunks => chunks, post:async (_url, chunks) => {
    asked.push(chunks);
    if (fail) throw new Error("offline");
    const loud = chunks.filter(part => part[0] > .001), who = loud.reduce((sum, part) => sum + part.who, 0) / loud.length;
    return {json:async () => ({numbers:chunks.isRobin ? ROBIN : numbers(who)})};
  }};
  return {voice:new YourVoice(media), media, room, asked};
}
const piece = (you, power, seconds = 1) => ({numbers:numbers(you), power, seconds});

test("Robin learns the loudest voice, because the closest person is the loudest", () => {
  const {voice} = makeVoice();
  voice.learn([piece(0, .001), piece(1, .01), piece(.95, .012), piece(0, .001)]);
  assert.equal(voice.isKnown, true);
  assert.ok(voice.numbers[0] > .95);
  assert.equal(voice.pieces.length, 2);
});

test("one short word is not enough to learn a voice", () => {
  const {voice} = makeVoice();
  voice.learn([piece(1, .01, .6)]);
  assert.equal(voice.isKnown, false);
  assert.equal(voice.isYou(piece(0, .01)), true, "until then everybody is you");
});

test("your voice passes, another voice and Robin's own voice do not", async () => {
  const {voice} = makeVoice();
  voice.use([piece(1, .01)]);
  assert.equal(voice.isYou(piece(.5, .01)), true);
  assert.equal(voice.isYou(piece(.1, .01)), false);
  assert.equal(voice.isYou(null), true, "without a working check the call goes on");
  voice.robin = numbers(.5);
  assert.equal(voice.isYou(piece(.5, .01)), false);
});

test("the volume helps: a far voice needs a better match, the loudest one needs less", () => {
  const {voice} = makeVoice();
  voice.use([piece(1, .01)]);
  assert.equal(voice.isYou(piece(.35, .01)), true);
  assert.equal(voice.isYou(piece(.35, .0005)), false);
  voice.otherPowers = [];
  assert.equal(voice.isYou(piece(.25, .01)), true, "nobody else was heard");
  voice.otherPowers = [.005];
  assert.equal(voice.isYou(piece(.25, .01)), false);
  voice.otherPowers = [.001];
  assert.equal(voice.isYou(piece(.25, .01)), true);
  voice.otherPowers = [.001];
  assert.equal(voice.isYou(piece(.25, .003)), false, "not clearly louder than the others");
});

test("only a clear match changes what Robin knows about your voice", () => {
  const {voice} = makeVoice();
  voice.use([piece(1, .01)]);
  voice.remember(piece(.4, .01));
  voice.remember(piece(.9, .01, .5));
  assert.equal(voice.pieces.length, 1);
  voice.remember(piece(.9, .01));
  assert.equal(voice.pieces.length, 2);
});

async function turn(parts, {known = true} = {}) {
  const {voice} = makeVoice();
  if (known) voice.use([piece(1, .01)]);
  const events = [], voices = new TurnVoices(voice, () => events.push("other")), chunks = [];
  for (const [seconds, volume, who] of parts) {
    for (let n = 0; n < Math.round(seconds * RATE / SIZE); n++) {
      const data = chunk(volume, who);
      chunks.push(data);
      clock.ms += SIZE / RATE * 1000;
      voices.hear(data, volume > .01, RATE);
      await settle();
    }
  }
  const kept = voices.onlyYou(chunks, RATE);
  const share = who => { const mine = chunks.map((data, n) => [data, kept[n]]).filter(([data]) => data.who === who && data[0] > .01); return mine.filter(([, sound]) => sound[0] > 0).length / mine.length; };
  return {voices, voice, events, share, kept, chunks};
}

test("another person after your answer is taken out, your words stay", async () => {
  const {voices, events, share} = await turn([[3, .1, 1], [.4, 0, 1], [3, .05, 0]]);
  assert.equal(share(1), 1);
  assert.ok(share(0) < .15, `others kept ${share(0)}`);
  assert.ok(events.length >= 2);
  assert.equal(voices.isOther, true);
});

test("quiet talk that is no piece of its own is also taken out, but only in a busy room", async () => {
  const busy = await turn([[1.2, .05, 0], [.4, 0, 0], [3, .1, 1], [.4, 0, 1], [3, .009, 0]]);
  assert.equal(busy.kept.slice(-40).every(sound => sound[0] === 0), true);
  const quiet = await turn([[3, .1, 1], [.4, 0, 1], [3, .009, 1]]);
  assert.equal(quiet.kept, quiet.chunks, "nothing changes when nobody else speaks");
});

test("one doubtful piece in your sentence stays, two in a row are another person", async () => {
  const one = await turn([[2.1, .1, 1], [1, .1, .05], [2.1, .1, 1]]);
  assert.equal(one.events.length, 0);
  assert.equal(one.share(.05), 1);
  const two = await turn([[2.1, .1, 1], [3, .1, .05]]);
  assert.ok(two.events.length > 0);
  assert.ok(two.share(.05) < .35);
});

test("a doubtful last word stays when it gets quiet after it", async () => {
  const {share, voices} = await turn([[1.2, .05, 0], [.4, 0, 0], [2.1, .1, 1], [.7, .1, .05], [1, 0, 1]]);
  assert.equal(voices.isOther, false);
  assert.equal(share(.05), 1);
});

test("a short \"yes\" has no voice check, so the volume decides", async () => {
  const yes = await turn([[1.2, .03, 0], [.4, 0, 0], [.3, .1, 1], [.5, 0, 1]]);
  assert.equal(yes.voices.wasYou, true);
  assert.equal(yes.share(1), 1);
  const other = await turn([[1.2, .03, 0], [.4, 0, 0], [.3, .03, 0], [.5, 0, 0]]);
  assert.equal(other.voices.wasYou, false);
});

test("Robin learns in the middle of your first turn", async () => {
  const {voice, voices} = await turn([[3, .1, 1], [.4, 0, 1], [2, .02, 0]], {known:false});
  assert.equal(voice.isKnown, true);
  assert.equal(voices.isOther, true);
});

test("a long sound with small breaks is still checked in pieces of three seconds", async () => {
  const {voice, media, asked} = makeVoice();
  voice.use([piece(1, .01)]);
  const voices = new TurnVoices(voice, () => {});
  for (let n = 0; n < 200; n++) voices.hear(chunk(n % 5 ? 0 : .1), n % 5 === 0, RATE);
  await settle();
  assert.ok(asked.length >= 2);
  assert.ok(asked.every(chunks => chunks.length * SIZE / RATE < 3.1));
  assert.equal(media.room.dataset.voiceNumbers, "/voice/numbers");
});

function makeRecording() {
  const {voice, media} = makeVoice();
  voice.use([piece(1, .01)]);
  const room = Object.create(RoomMedia.prototype);
  Object.assign(room, {room:media.room, audio:{sampleRate:RATE}, yourVoice:voice, discarded:0, discardLive() { this.discarded++; }});
  const rec = {started:true, chunks:Array.from({length:100}, () => chunk(.1, 0)), count:100 * SIZE, segments:[], preview:{controller:new AbortController()}, lastVoiceAt:clock.ms, lastSound:100 * SIZE};
  rec.voices = new TurnVoices(voice, () => room.hearOther(rec));
  room.recording = rec;
  return {room, rec};
}

test("a turn with only other people does not start", () => {
  const {room, rec} = makeRecording(), {preview} = rec;
  let told = 0;
  room.room.addEventListener("other-voice", () => told++);
  room.hearOther(rec);
  assert.equal(rec.started, false);
  assert.equal(preview.controller.signal.aborted, true);
  assert.equal(rec.chunks.length, 71);
  assert.equal(rec.count, 71 * SIZE);
  assert.deepEqual([told, room.discarded], [1, 1]);
});

test("your turn ends at your own last word, also when others go on", () => {
  const {room, rec} = makeRecording();
  Object.assign(rec.voices, {wasYou:true, yoursEndedAt:clock.ms - 2000});
  room.hearOther(rec);
  assert.equal(rec.started, true);
  assert.equal(rec.lastVoiceAt, clock.ms - 2000);
  assert.equal(Math.round((rec.count - rec.lastSound) / RATE * 10) / 10, 2);
});

// The open microphone while Robin speaks. who(t) says who speaks at that moment.
// others: the volume of other people that Robin heard before.
async function interrupt({who, words, seconds = 6, volume = .1, others = [.006]}) {
  const {voice, media} = makeVoice(), events = [];
  voice.use([piece(1, .01)]);
  voice.otherPowers = others;
  let now = 0;
  Object.assign(media, {yourVoice:voice, playing:{}, lineStartedAt:clock.ms, volumes:[], setVolume(value) { this.volumes.push(value); }, lastLines:() => "The sea is huge.",
    discardLive() {}, livePart:async () => words(now), robinSound:(from, to) => new Float32Array(Math.round((from - to) * RATE))});
  const mic = new OpenMic(media, () => true, speech => { events.push({at:now, ...speech}); });
  mic.rate = RATE;
  // Robin already knows how her echo sounds, and this sound is not her echo.
  mic.echo = {isReady:true, learn() {}, isEcho:() => ({surely:false, maybe:false})};
  mic.roomPowers = Array(30).fill(1e-7);
  mic.powers = Array(30).fill(1e-7);
  const start = clock.ms;
  for (let n = 0; n * SIZE < seconds * RATE; n++) {
    now = (n + 1) * SIZE / RATE;
    clock.ms = start + now * 1000;
    const speaker = who(now);
    mic.hear(speaker === null ? chunk(.0003) : chunk(n % 3 ? volume : volume * .8, speaker));
    await settle();
  }
  return {events, media, mic};
}

test("other people do not stop Robin and do not make her quieter", async () => {
  const {events, media} = await interrupt({who:t => t > 2 ? 0 : null, words:() => "wait stop I want to say something", seconds:9});
  assert.deepEqual(events, []);
  assert.deepEqual(media.volumes.filter(volume => volume < 1), []);
});

test("you stop her, also when others talk before you, and your first words are kept", async () => {
  const {events, media, mic} = await interrupt({who:t => t > 4 ? 1 : t > 2 ? 0 : null, words:t => t > 4.6 ? "I want to ask something" : "", seconds:6});
  assert.equal(events.length, 1);
  assert.ok(events[0].at < 5.5, `at ${events[0].at}`);
  assert.ok(media.volumes.includes(.3));
  const speech = mic.handOver();
  assert.equal(speech.isYourVoice, true);
  assert.ok(speech.chunks.filter(data => data.who === 1).length > .9 * RATE / SIZE);
});

test("a short \"stop\" works by its volume", async () => {
  const say = volume => interrupt({others:[.002], who:t => t > 2 && t < 2.35 ? 1 : null, volume, words:t => t > 2.3 ? "Stop." : "", seconds:4});
  assert.equal((await say(.12)).events.length, 1);
  assert.equal((await say(.04)).events.length, 0);
});

test("a weak match must come two times", async () => {
  const {events} = await interrupt({who:t => t > 2 && t < 2.75 ? .3 : t >= 2.75 ? 0 : null, words:() => "I want to ask something", seconds:5});
  assert.deepEqual(events, []);
  const steady = await interrupt({who:t => t > 2 ? .38 : null, words:() => "I want to ask something", seconds:5});
  assert.equal(steady.events.length, 1);
});

test("Robin does not wait with her next sentence while other people talk", async () => {
  const {mic} = await interrupt({who:t => t > 2 ? 0 : null, words:() => "hello there", seconds:3.4});
  let isFree = false;
  mic.untilQuiet().then(() => { isFree = true; });
  await settle();
  assert.equal(isFree, true);
});

test("the page saves your voice only when you ask, and can forget it", async () => {
  const parts = {}, sent = [];
  context.document = {addEventListener() {}, querySelector:() => null, getElementById:id => parts[id] ??= {hidden:true, addEventListener() {}, setAttribute() {}, classList:{toggle() {}}, querySelector:() => ({}), dataset:{}}};
  context.window = {addEventListener() {}};
  context.MutationObserver = class { observe() {} };
  const {media, room} = makeVoice();
  Object.assign(room.dataset, {handsfree:"1", openMic:"1", voiceKeep:"/keep", voiceForget:"/forget", voiceSaved:"0"});
  Object.assign(media, {notice() {}, post:async (url, body) => { sent.push([url, body]); }});
  new CallControls(room, media, {youSpeak() {}});
  assert.deepEqual([parts["keep-voice"].hidden, parts["forget-voice"].hidden], [true, true]);
  media.yourVoice.use([piece(1, .01)]);
  assert.deepEqual([parts["keep-voice"].hidden, parts["forget-voice"].hidden, sent.length], [false, true, 0]);
  await parts["keep-voice"].onclick();
  assert.equal(sent[0][0], "/keep");
  assert.deepEqual([parts["keep-voice"].hidden, parts["forget-voice"].hidden], [true, false]);
  await parts["forget-voice"].onclick();
  assert.equal(sent[1][0], "/forget");
  assert.equal(media.yourVoice.isKnown, false);
  room.dispatchEvent(new Event("other-voice"));
  assert.equal(parts["that-was-me"].hidden, false);
  media.yourVoice.use([piece(0, .01)]);
  await parts["keep-voice"].onclick();
  parts["that-was-me"].onclick();
  assert.equal(media.yourVoice.isKnown, false);
  assert.equal(parts["forget-voice"].hidden, false, "the wrong voice is still saved");
  media.yourVoice.use([piece(1, .01)]);
  assert.equal(parts["keep-voice"].hidden, false, "you can save the right voice in its place");
});

test("an equally loud other voice is not mixed into yours", () => {
  const {voice} = makeVoice();
  voice.learn([piece(1, .012), piece(0, .011), piece(1, .01)]);
  assert.equal(voice.pieces.length, 2);
  assert.ok(voice.numbers[0] > .99);
});

test("a short word is yours only when it is clearly louder than the others", () => {
  const {voice} = makeVoice();
  voice.use([piece(1, .01)]);
  assert.equal(voice.isYourVolume([chunk(.03)]), true);
  assert.equal(voice.isYourVolume([chunk(.01)]), false);
  voice.otherPowers = [.002];
  assert.equal(voice.isYourVolume([chunk(.06)]), false);
  assert.equal(voice.isYourVolume([chunk(.1)]), true);
});

function makeOpenMic(who, others = [.006]) {
  const {voice, media} = makeVoice();
  voice.use([piece(1, .01)]);
  voice.otherPowers = others;
  Object.assign(media, {yourVoice:voice, volumes:[], setVolume(value) { this.volumes.push(value); }, discardLive() {}});
  const mic = new OpenMic(media, () => true, () => {});
  mic.rate = RATE;
  mic.speech = {chunks:Array.from({length:20}, () => chunk(.1, who)), controller:new AbortController(), startedAt:clock.ms};
  return {mic, media};
}

test("one weak check does not make a voice yours, the second one does", async () => {
  const {mic, media} = makeOpenMic(.31);
  mic.speech.chunks.length = 14;
  await mic.checkVoice();
  assert.equal(mic.speech.isYourVoice, undefined);
  assert.deepEqual(media.volumes, []);
  mic.speech.chunks.push(...Array.from({length:8}, () => chunk(.1, .31)));
  await mic.checkVoice();
  assert.equal(mic.speech.isYourVoice, undefined, "only a little new sound");
  mic.speech.chunks.push(...Array.from({length:8}, () => chunk(.1, .5)));
  await mic.checkVoice();
  assert.equal(mic.speech.isYourVoice, true);
  assert.deepEqual(media.volumes, [.3]);
});

test("after one second of another voice the page starts again with the last sound", async () => {
  const {mic} = makeOpenMic(0);
  mic.speech.chunks = Array.from({length:60}, () => chunk(.1, 0));
  await mic.checkVoice();
  assert.equal(mic.speech, null);
  assert.equal(mic.recent.length, Math.ceil(1.5 * RATE / SIZE));
});

test("Robin does not wait for a voice that is not yours", async () => {
  const {mic} = makeOpenMic(0);
  Object.assign(mic.speech, {isYou:true, isYourVoice:false, text:"hello there"});
  let isFree = false;
  mic.untilQuiet().then(() => { isFree = true; });
  await settle();
  assert.equal(isFree, true);
});

test("the microphone reader has a buffer that is big enough for the echo filter", () => {
  // With the smallest buffer Chrome lost 29% of the sound (Talk to Robin/evidence/real-microphone/gaps.py).
  for (const file of ["open-mic.js", "room-media.js"]) {
    const source = readFileSync(__dirname + "/../../robin/static/js/" + file, "utf8");
    const readers = source.match(/new AudioContext\(\{sinkId:\{type:"none"\}.*?\}\)/g);
    assert.ok(readers.length && readers.every(reader => reader.includes('latencyHint:"playback"')), file);
  }
});

// The check of a piece takes some time. Meanwhile the page can already prepare your answer.
test("your last words stay while their check is still running", async () => {
  const {voice, media} = makeVoice();
  voice.use([piece(1, .01)]);
  voice.otherHeardAt = clock.ms;
  let answer;
  media.post = () => new Promise(resolve => { answer = you => resolve({json:async () => ({numbers:numbers(you)})}); });
  const voices = new TurnVoices(voice, () => {}), chunks = [];
  const say = (count, volume) => { for (let n = 0; n < count; n++) { const data = chunk(volume); chunks.push(data); voices.hear(data, volume > .01, RATE); } };
  const kept = () => voices.onlyYou(chunks, RATE).filter(data => data[0] > .01).length;
  say(40, .1);
  assert.equal(kept(), 40, "one piece waits for its check, the next piece is still open");
  await settle();
  answer(1);
  await settle();
  say(8, 0);
  assert.equal(kept(), 40);
});

test("asking if a voice is yours changes nothing", () => {
  const {voice} = makeVoice();
  voice.use([piece(1, .01)]);
  assert.equal(voice.isYou(piece(.25, .01)), true);
  assert.equal(voice.isYou(piece(.25, .01), .1), false);
  assert.deepEqual([voice.otherPowers.length, voice.otherHeardAt], [0, undefined]);
});

function finishTurn({timesOther}) {
  const {room, rec} = makeRecording();
  Object.assign(rec, {node:{port:{postMessage() {}}}, flushed:Promise.resolve(), autoStopped:true, continuous:true, pending:null, lastVoiceAt:5,
    preview:{at:5, timesOther:0, text:Promise.resolve("your words and foreign words"), controller:new AbortController()}});
  Object.assign(rec.voices, {timesOther, wasYou:true});
  Object.assign(room, {cancelMic() {}, status() {}, finishSegment:async () => "your words"});
  return room.transcribe();
}

test("an answer that was prepared before another person was found is read again", async () => {
  assert.equal(await finishTurn({timesOther:0}), "your words and foreign words");
  assert.equal(await finishTurn({timesOther:1}), "your words");
});

test("a check that never answers does not hold the call", async () => {
  const {voice, media} = makeVoice();
  voice.use([piece(1, .01)]);
  YourVoice.SLOWEST_CHECK_MS = 20;
  media.post = (_url, _body, _binary, signal) => new Promise((_, reject) => signal.addEventListener("abort", () => reject(new Error("late"))));
  assert.equal(await voice.read([chunk(.1)]), null);
  YourVoice.SLOWEST_CHECK_MS = 1500;
});

test("a louder voice in the first turn takes the place of the first voice", async () => {
  const {voice} = await turn([[2.2, .02, 0], [.4, 0, 0], [3, .1, 1]], {known:false});
  assert.ok(voice.numbers[0] > .9, "you are closer than the TV");
});

test("Robin corrects herself when a much louder person speaks later, but not a voice that you saved", () => {
  for (const saved of [null, {numbers:numbers(0), power:.001}]) {
    const {voice} = makeVoice({saved});
    if (!saved) voice.use([piece(0, .001)]);
    voice.noteOther(piece(1, .01));
    assert.ok(voice.numbers[0] < .1);
    voice.noteOther(piece(1, .01));
    assert.equal(voice.numbers[0] > .9, !saved);
  }
});

test("a short word in your own sentence stays, also in a busy room", async () => {
  const {share} = await turn([[1.2, .05, 0], [.4, 0, 0], [2.1, .1, 1], [.4, 0, 1], [.35, .03, 1], [.5, 0, 1]]);
  assert.equal(share(1), 1);
});

test("the turn waits a moment for you when a sound with your volume starts after another person", () => {
  const {voice} = makeVoice();
  voice.use([piece(1, .01)]);
  const voices = new TurnVoices(voice, () => {});
  Object.assign(voices, {isOther:true, yoursEndedAt:clock.ms - 1000, piece:{chunks:[chunk(.1)]}});
  assert.equal(voices.mayBeYouAgain(), true);
  voices.piece = {chunks:[chunk(.02)]};
  assert.equal(voices.mayBeYouAgain(), false, "too quiet to be you");
  Object.assign(voices, {piece:{chunks:[chunk(.1)]}, yoursEndedAt:clock.ms - 9000});
  assert.equal(voices.mayBeYouAgain(), false, "not for ever");
});

test("a part of a long answer is read after the voice check, and is then forgotten", async () => {
  const {room, rec} = makeRecording(), read = [];
  room.finishSegment = async (_rec, _segment, sound) => { read.push(sound); return "words"; };
  room.pcm = chunks => chunks.filter(data => data[0] > 0).length;
  room.yourVoice.otherHeardAt = clock.ms;
  let finishCheck;
  rec.voices.checks = new Promise(resolve => { finishCheck = resolve; });
  const chunks = rec.chunks;
  room.saveSegment(rec);
  await settle();
  assert.deepEqual(read, []);
  chunks.slice(0, 60).forEach(data => rec.voices.yours.add(data));
  chunks.slice(60).forEach(data => rec.voices.others.add(data));
  finishCheck();
  await settle();
  assert.deepEqual(read, [60]);
  assert.deepEqual([rec.voices.yours.size, rec.voices.others.size], [0, 0]);
});

test("a turn in a busy room without your voice gives no words", async () => {
  const {room, rec} = makeRecording();
  Object.assign(rec, {node:{port:{postMessage() {}}}, flushed:Promise.resolve(), continuous:true, preview:null});
  Object.assign(room, {cancelMic() {}, status() {}, finishSegment:async () => "foreign words"});
  room.yourVoice.otherHeardAt = clock.ms;
  assert.equal(await room.transcribe(), "");
});

test("when the voice check fails, the echo check still protects Robin", async () => {
  const {mic, media} = makeOpenMic(1);
  media.post = async () => { throw new Error("offline"); };
  await mic.checkVoice();
  assert.equal(mic.speech.isYourVoice, undefined);
  Object.assign(mic.speech, {robinLines:"The sea is huge.", isYou:false});
  mic.isRobin = () => true;
  assert.equal(mic.isYourWord("this is an echo", false), false);
  mic.isRobin = () => false;
  assert.equal(mic.isYourWord("I want to ask something", false), true);
});

test("after \"That was me\" Robin listens to everybody again", () => {
  const {voice} = makeVoice();
  voice.use([piece(0, .01)]);
  const voices = new TurnVoices(voice, () => {});
  voices.isOther = true;
  assert.equal(voices.isIgnoring, true);
  voice.forget();
  assert.equal(voices.isIgnoring, false);
});

test("while Robin speaks, your volume is enough when the voice check does not know you", async () => {
  const say = options => interrupt({who:t => t > 2 ? .05 : null, words:t => t > 2.8 ? "That is a good question" : "", seconds:5, ...options});
  const alone = await say({others:[]});
  assert.equal(alone.events.length, 1);
  assert.equal(alone.media.volumes[0], .3);
  const early = await say({others:[], seconds:2.3});
  assert.deepEqual(early.media.volumes, [.3], "at once, before any check");
  const busy = await say({others:[.001], seconds:2.3});
  assert.deepEqual(busy.media.volumes, []);
  assert.equal((await say({others:[.001]})).events.length, 1, "you are much louder than the others");
  assert.equal((await say({others:[.006]})).events.length, 0, "another person is as loud as you");
  assert.equal((await say({others:[], volume:.03})).events.length, 1, "the echo filter can make you quiet");
  assert.equal((await say({others:[.0001], volume:.03})).events.length, 0, "a far voice in a room with other people");
});

test("in her greeting only \"stop\" and \"wait\" interrupt Robin, until she knows her echo or your voice", () => {
  const {mic, media} = makeOpenMic(1);
  Object.assign(media, {playing:{}, lineStartedAt:clock.ms - 3000});
  mic.roomPowers = Array(30).fill(1e-7);
  mic.echo = {isReady:true, delay:null, isEcho:() => ({maybe:false})};
  Object.assign(mic.speech, {robinLines:"The sea is huge.", isYou:false, isYourVoice:true, voiceSeconds:.8});
  mic.loudPartsAreEcho = () => false;
  assert.equal(mic.isYourWord("mother paper", false), true, "she knows your voice");
  media.yourVoice.forget();
  assert.equal(mic.isYourWord("mother paper", false), false);
  assert.equal(mic.isYourWord("wait a second", false), true);
  mic.echo.delay = 1900;
  assert.equal(mic.isYourWord("mother paper", false), true);
});

test("your first words come back when they were almost your voice", async () => {
  const almost = await turn([[1.2, .08, 0], [.4, 0, 0], [1, .1, .26], [.4, 0, 1], [2, .1, 1]]);
  assert.equal(almost.share(.26), 1);
  const other = await turn([[1.2, .08, 0], [.4, 0, 0], [1, .1, .1], [.4, 0, 1], [2, .1, 1]]);
  assert.ok(other.share(.1) < .5);
});

test("a new person in the middle of your turn is found, also when nobody else was heard before", async () => {
  const {share} = await turn([[2.1, .1, 1], [.4, 0, 1], [2.2, .08, .25]]);
  assert.ok(share(.25) < .3, `kept ${share(.25)}`);
  const first = await turn([[1, .1, .25], [.4, 0, 1], [2, .1, 1]]);
  assert.equal(first.share(.25), 1, "but a doubtful first piece is you");
});
