"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const clock = {ms:0};
class FakeNode { constructor() { this.port = {postMessage:() => this.port.onmessage({data:"checked"})}; } connect() {} disconnect() {} }
const context = vm.createContext({clearTimeout,performance:{now:() => clock.ms},fetch:(...args) => clock.fetch(...args),queueMicrotask,URL,WeakMap,AbortController,crypto,Event,AudioWorkletNode:FakeNode,AudioContext:class {},
  location:{href:"http://127.0.0.1/"},document:{getElementById:id => id === "terms" ? null : {checked:!["long-pauses", "keep-clip"].includes(id)}},
  AudioWorkletProcessor:class { constructor() {this.port = {};} }, registerProcessor() {}});
function load(file, name) {
  return vm.runInContext(readFileSync(__dirname + "/../../robin/static/js/" + file, "utf8") + "\n" + name, context);
}
const RoomMedia = load("room-media.js", "RoomMedia");
const MicInput = load("mic-worklet.js", "MicInput");

test("the writer leaves time for sound even after a late transcript", () => {
  const end = 686967;
  assert.equal(RoomMedia.writerTimeLeft(end, end + 1200), 1150);
  assert.equal(RoomMedia.writerTimeLeft(end, end + 2375), 0);
  assert.equal(RoomMedia.writerTimeLeft(end, end + 4000), 0);
});

test("a possible follow-up does not cancel the planned question", () => {
  const media = Object.create(RoomMedia.prototype);
  media.room = {dataset:{fastTurns:"1"}};
  media.canShowVideo = () => true;
  media.makeTurn = payload => ({key:JSON.stringify(payload),controller:new AbortController()});
  media.prepare({text:"Next topic"});
  const planned = media.prepared;
  media.prepare({text:"Another question"}, "probe");
  assert.equal(media.prepared,planned);
  assert.equal(planned.controller.signal.aborted,false);
  media.clearPrepared();
  assert.equal(planned.controller.signal.aborted,true);
});

test("checking the mic sends all sound and keeps listening for more", () => {
  const mic = new MicInput();
  const messages = [];
  mic.port.postMessage = data => messages.push(data);
  mic.process([[new Float32Array(96).fill(.1)]]);
  mic.port.onmessage({data:"check"});
  assert.equal(messages[0].length,96);
  assert.equal(messages[1],"checked");
  assert.equal(mic.process([[new Float32Array(128).fill(.1)]]),true);
  mic.port.onmessage({data:"finish"});
  assert.equal(messages[2].length,128);
  assert.equal(messages[3],"done");
});

test("new voice in the last buffer cancels the early transcript", () => {
  const media = Object.create(RoomMedia.prototype);
  media.audio = {sampleRate:48000};
  const controller = new AbortController();
  const rec = {preview:{controller}};
  media.checkFinalSamples(rec,new Float32Array(480));
  assert.equal(controller.signal.aborted,false);
  media.checkFinalSamples(rec,new Float32Array(480).fill(.04));
  assert.equal(controller.signal.aborted,true);
  assert.equal(rec.preview,null);
});

test("mute disables the audio track and ending a call releases it", () => {
  const media = Object.create(RoomMedia.prototype);
  const track = {enabled:true, stopped:false, stop() { this.stopped = true; }};
  media.turnStream = {getAudioTracks:() => [track], getTracks:() => [track]};
  media.cancelMic(false, true);
  assert.equal(track.enabled,false);
  assert.equal(track.stopped,false);
  media.cancelMic();
  assert.equal(track.stopped,true);
  assert.equal(media.turnStream,null);
});

test("words the user adds in the room go before the job's words", () => {
  const job = Array.from({length:16}, (_, n) => `Word${n}`).join(", ");
  const words = RoomMedia.ownWordsFirst(job + ", Jest, svelte", job).slice(0, 16);
  assert.deepEqual([...words.slice(0, 2)], ["Jest", "svelte"]);
  assert.equal(words.length, 16);
  assert.deepEqual([...RoomMedia.ownWordsFirst("SQL=sequel, API", "SQL, API")], ["SQL", "API"]);
  assert.equal(RoomMedia.ownWordsFirst("", "SQL").length, 0);
});

test("a resumed practice gets the words saved on the job page later", () => {
  assert.equal(RoomMedia.withOwnWords("SQL=sequel, API", "Jest, API"), "Jest, SQL=sequel, API");
  assert.equal(RoomMedia.withOwnWords("", "Jest", "Jest, SQL"), "");
  assert.equal(RoomMedia.withOwnWords("", "Jira, Figma", "Jira, Figma"), "Jira, Figma");
  assert.equal(RoomMedia.withOwnWords("SQL", "Jira, Figma", "Jira, Figma, SQL", "Jira"), "Figma, SQL");
  assert.equal(RoomMedia.withOwnWords("", "Jira", "Jira", "Jira"), "");
  assert.equal(RoomMedia.withOwnWords("", "Jira, Figma", "Jira, Figma", "Jira"), "");
  const middle = RoomMedia.withOwnWords(["Short1", "x".repeat(295), "Short2"].join(", "), "");
  assert.equal(middle, "Short1");
  assert.equal(RoomMedia.withOwnWords("jest, SQL", "Jest"), "jest, SQL");
  assert.equal(RoomMedia.withOwnWords("SQL", ""), "SQL");
});

test("own words go first, then room words, then job words, and the saved text stays under 300 letters", () => {
  const job = Array.from({length:16}, (_, n) => `Word${n}`).join(", ");
  const own = Array.from({length:10}, (_, n) => `Own${n}`).join(", ");
  const words = RoomMedia.ownWordsFirst(`Extra, ${job}, ${own}`, `${own}, ${job}`, own).slice(0, 16);
  assert.deepEqual([...words.slice(0, 11)], [...own.split(", "), "Extra"]);
  const long = Array.from({length:40}, (_, n) => `SavedWord${n}`).join(", ");
  assert.ok(long.length > 300);
  const resumed = RoomMedia.withOwnWords(long, "Jest");
  assert.ok(resumed.length <= 300);
  assert.ok(resumed.startsWith("Jest, SavedWord0, SavedWord1"));
});

test("own words ignore letter case", () => {
  assert.deepEqual([...RoomMedia.ownWordsFirst("Jest, jest, SQL", "SQL", "JEST")], ["Jest", "SQL"]);
});

test("the room saves and restores the practice's own words under one name", () => {
  const room = readFileSync(__dirname + "/../../robin/static/js/room.js", "utf8");
  assert.match(room, /ownWordsText: el\("terms"\)\.dataset\.ownWords/);
  assert.match(room, /RoomMedia\.withOwnWords\(savedState\.termsText, el\("terms"\)\.dataset\.ownWords \|\| "",\s*el\("terms"\)\.defaultValue, savedState\.ownWordsText \?\? null\)/);
  const many = Array.from({length:16}, (_, n) => `Saved${n}`).join(", ");
  const resumed = RoomMedia.withOwnWords(many, "Own1", "", "");
  assert.equal(RoomMedia.ownWordsFirst(resumed, "", "Own1").slice(0, 16)[0], "Own1");
  assert.ok(resumed.split(", ").includes("Saved15"));
});

// Sound for the microphone: a voice with syllables, and room noise. Levels are like a laptop microphone.
const RATE = 48000;
function makeRandom() { let seed = 7; return () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647 * 2 - 1; }; }
const ROOM_NOISE = {
  quiet: () => (t, random) => .0006 * random(),
  "some noise": () => (t, random) => .012 * random(),
  hiss: () => (t, random) => .035 * random(),
  "loud hiss": () => (t, random) => .055 * random(),
  hum: () => t => .028 * Math.sin(2 * Math.PI * 50 * t),
  shifted: () => (t, random) => .02 + .0004 * random(),
  fan: () => (t, random) => .017 * random() * (1 + .6 * Math.sin(2 * Math.PI * .7 * t)),
  "soft tv": () => (t, random) => .008 * random() * Math.abs(Math.sin(2 * Math.PI * 1.7 * t)) * (t % 1.9 < 1.7),
  tv: () => (t, random) => .022 * random() * Math.abs(Math.sin(2 * Math.PI * 1.7 * t)) * (t % 1.9 < 1.7),
  "wild fan": () => (t, random) => .035 * random() * (1 + .9 * Math.sin(2 * Math.PI * .7 * t)),
  typing: () => (t, random) => t % .43 < .012 ? .1 * random() : .0004 * random()
};
// live: {delay, delayUntil, failsAt, knowsUntil} is a live-words server. It writes one new word for each .4 s of speech that it got.
async function endOfTurn(noise, spoken, {seconds = 14, live = null, noiseFrom = 0} = {}) {
  const media = Object.create(RoomMedia.prototype);
  const track = {readyState:"live", enabled:true, stop() {}};
  Object.assign(media, {room:{dataset:{fastTurns:"1", worklet:"/w.js", ...(live && {live:"/live"})}, dispatchEvent() {}}, micId:0, moduleFailures:0, stopVoice() {}, cancelMic() {}, unlock:async () => {}, status() {},
    turnStream:{getAudioTracks:() => [track], getTracks:() => [track]},
    audio:{sampleRate:RATE, audioWorklet:{addModule:async () => {}}, createMediaStreamSource:() => ({connect:node => node, disconnect() {}})}});
  let endedAt = null, now = 0;
  const waiting = [];
  let part = "", partStart = 0;
  clock.ms = 0;
  clock.fetch = (url, {headers}) => new Promise((resolve, reject) => {
    if (headers["X-Recording"] !== part) { part = headers["X-Recording"]; partStart = now; }
    const heard = spoken.reduce((sum, [from, to]) => sum + Math.max(0, Math.min(to, now, live.knowsUntil || Infinity) - Math.max(from, partStart)), 0);
    const text = Array.from({length:Math.floor(heard / .4)}, (_, n) => "word" + n).join(" ");
    const fails = live.failsAt?.some(([from, to]) => now >= from && now < to);
    waiting.push({at:now + (live.delay && now < (live.delayUntil || Infinity) ? live.delay : .2), done:() => fails ? reject(new Error("offline")) : resolve({ok:true, json:async () => ({text})})});
  });
  Object.assign(media, {pcm:chunks => ({byteLength:chunks.length}), readClip:async () => "", discardLive() {}});
  await media.record(() => { endedAt ??= now; }, true);
  const random = makeRandom(), sound = ROOM_NOISE[noise]();
  for (let first = 0; first < seconds * RATE && endedAt === null; first += 2048) {
    const data = new Float32Array(2048);
    for (let i = 0; i < 2048; i++) {
      const t = (first + i) / RATE;
      const spokenPart = spoken.find(([from, to]) => t >= from && t < to);
      const syllable = spokenPart ? spokenPart[2] * (spokenPart[3] === "mmm" ? .5 : .25 + Math.abs(Math.sin(2 * Math.PI * 2.2 * (t - spokenPart[0])))) : 0;
      data[i] = (t < noiseFrom ? .0004 * random() : sound(t, random)) + syllable * Math.sin(2 * Math.PI * 180 * t);
    }
    now = (first + 2048) / RATE;
    clock.ms = now * 1000;
    media.recording?.node.port.onmessage({data});
    for (const request of waiting.filter(item => item.at <= now)) { waiting.splice(waiting.indexOf(request), 1); request.done(); }
    for (let i = 0; i < 12; i++) await Promise.resolve();
  }
  return endedAt;
}

for (const noise of Object.keys(ROOM_NOISE).filter(name => name !== "wild fan")) {
  test(`Robin notices the end of a turn with room noise: ${noise}`, async () => {
    const end = await endOfTurn(noise, [[2, 4, .15]]);
    assert.ok(end > 5.5 && end < 7, `ended at ${end}`);
  });
  test(`a thinking pause does not end the turn with room noise: ${noise}`, async () => {
    const end = await endOfTurn(noise, [[2, 4, .15], [5.3, 7, .15]]);
    assert.ok(end > 8.5 && end < 10, `ended at ${end}`);
  });
}

test("noise without a voice does not end a turn", async () => {
  for (const noise of ["quiet", "hiss", "loud hiss", "hum", "shifted"]) assert.equal(await endOfTurn(noise, []), null, noise);
});

test("a short yes at once is heard", async () => {
  for (const noise of ["quiet", "hiss", "fan"]) {
    const end = await endOfTurn(noise, [[.3, .7, .15]]);
    assert.ok(end > 2 && end < 4, `${noise} ended at ${end}`);
  }
});

test("a slow or broken live-words server does not cut an answer with a pause", async () => {
  const spoken = [[1, 5, .15], [6.2, 12, .15]];
  for (const live of [{}, {delay:1.5}, {delay:3.8}, {failsAt:[[5, 7]]}]) {
    const end = await endOfTurn("quiet", spoken, {seconds:20, live});
    assert.ok(end > 13.5 && end < 15, `${JSON.stringify(live)} ended at ${end}`);
  }
});

test("words that came late or not at all do not cut a thinking pause", async () => {
  const cases = [
    [[[1, 5.2, .15], [7, 12, .15]], {failsAt:[[1.5, 2.5]]}],
    [[[1, 5.2, .15], [7, 12, .15]], {delay:3.8, delayUntil:3}]
  ];
  for (const [spoken, live] of cases) {
    const end = await endOfTurn("quiet", spoken, {seconds:20, live});
    assert.ok(end > 13.5 && end < 15, `${JSON.stringify(live)} ended at ${end}`);
  }
});

test("the turn stays open while you speak words that the live reader does not know", async () => {
  const end = await endOfTurn("quiet", [[1, 12, .15]], {seconds:20, live:{knowsUntil:3}});
  assert.ok(end > 13.5 && end < 15, `ended at ${end}`);
});

test("live words end a turn when the noise hides the silence", async () => {
  const end = await endOfTurn("wild fan", [[2, 4, .15]], {seconds:20, live:{}});
  assert.ok(end > 6 && end < 12, `ended at ${end}`);
});

test("a fan that is almost as loud as you does not keep the turn open", async () => {
  const end = await endOfTurn("fan", [[2, 4, .09]]);
  assert.ok(end > 5.5 && end < 7, `ended at ${end}`);
});

test("a short yes with a fan ends as fast as a long answer", async () => {
  const end = await endOfTurn("fan", [[2, 2.35, .12]]);
  assert.ok(end > 3.8 && end < 5.2, `ended at ${end}`);
});

test("a clap before a soft answer does not cut it", async () => {
  const end = await endOfTurn("some noise", [[1, 1.1, .9], [2, 6, .05]]);
  assert.ok(end > 7.5 && end < 9, `ended at ${end}`);
});

test("a noise that starts after the answer does not keep the turn open", async () => {
  const end = await endOfTurn("hiss", [[1, 3, .15]], {noiseFrom:3.2});
  assert.ok(end > 4.5 && end < 7, `ended at ${end}`);
});

test("a soft word ending belongs to the word, a later click does not", () => {
  const media = Object.create(RoomMedia.prototype);
  const lastSound = clickAt => {
    const sound = new Float32Array(RATE);
    sound.fill(.1, 0, RATE * .2);
    sound.fill(.1, RATE * clickAt, RATE * (clickAt + .01));
    return media.lastSpokenSample({}, sound, 480, .00002) / RATE;
  };
  assert.equal(lastSound(.4), .41);
  assert.equal(lastSound(.7), .2);
});

test("a soft voice is heard in a quiet room", async () => {
  const end = await endOfTurn("quiet", [[2, 6, .02]]);
  assert.ok(end > 7.5 && end < 9, `ended at ${end}`);
});

test("a softer second half is not cut in a room with some noise", async () => {
  const end = await endOfTurn("some noise", [[2, 4, .15], [4.2, 9, .035]]);
  assert.ok(end > 10.5 && end < 12, `ended at ${end}`);
});

test("a long mmm in the middle does not end the turn", async () => {
  const end = await endOfTurn("quiet", [[1, 2, .15], [2.3, 4, .15, "mmm"], [5.6, 7, .15]]);
  assert.ok(end > 8.5 && end < 10, `ended at ${end}`);
});

test("a quieter second half and a clap do not cut the answer", async () => {
  const end = await endOfTurn("quiet", [[1, 1.1, .9], [2, 4, .15], [4.2, 8, .03]]);
  assert.ok(end > 9.5 && end < 11, `ended at ${end}`);
});

test("no new live words for 5 seconds end the turn, and new words start the wait again", () => {
  const media = Object.create(RoomMedia.prototype);
  const rec = {};
  assert.equal(media.noNewWords(rec, true), false);
  media.noteLiveWords(rec, "Hi Robin", 1000);
  media.noteLiveWords(rec, "Hi Robin, how are", 2000);
  media.noteLiveWords(rec, "Hi Robin, how are", 6900);
  assert.equal(media.noNewWords(rec, true), false);
  media.noteLiveWords(rec, "", 7000);
  assert.equal(media.noNewWords(rec, true), true);
  assert.equal(media.noNewWords(rec, false), false);
  media.noteLiveWords(rec, "Hi Robin, how are you", 7100);
  assert.equal(media.noNewWords(rec, true), false);
});
