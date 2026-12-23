"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const clock = {ms:0};
const context = vm.createContext({performance:{now:() => clock.ms}, crypto, AbortController, setTimeout, clearTimeout,
  document:{getElementById:() => ({checked:true})}});
const load = (file, name) => vm.runInContext(readFileSync(__dirname + "/../../robin/static/js/" + file, "utf8") + "\n" + name, context);
const OpenMic = load("open-mic.js", "OpenMic");
const EchoFinder = vm.runInContext("EchoFinder", context);
const RoomMedia = load("room-media.js", "RoomMedia");
const CallControls = load("call.js", "CallControls");

const RATE = 48000, SIZE = 2048;
function makeRandom(seed) {
  let state = seed;
  return () => { state = (state * 16807) % 2147483647; return state / 2147483647 * 2 - 1; };
}
// A made-up voice: words of about .2 s. The pitch moves all the time and there is breath in it, as in a real voice.
function makeVoice(seconds, seed) {
  const random = makeRandom(seed), sound = new Float32Array(seconds * RATE);
  let pitch = 150, goal = 150, phase = 0;
  for (let i = 0; i < sound.length; i++) {
    if (i % 2400 === 0) goal = 170 + 90 * random();
    pitch += (goal - pitch) / 1200;
    phase += 2 * Math.PI * pitch / RATE;
    const tone = Math.sin(phase) + .7 * Math.sin(3 * phase) + .7 * Math.sin(5 * phase) + .5 * Math.sin(8 * phase);
    sound[i] = .1 * Math.abs(Math.sin(Math.PI * i / 9600)) * (tone + 1.5 * random());
  }
  return sound;
}

const settle = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };

// Plays one sound into the open microphone while Robin speaks. words(t) is what the live reader heard until then.
async function listen({you = () => 0, robin = new Float32Array(20 * RATE), echo = 0, noise = 0, words = () => "", seconds = 6, line = "", isOpen = () => true, afterEach = () => {}, onSpeech = () => {}, playing = {}, lineStart = 0, lines = [[lineStart, Infinity]], answerMs = 0, room = noise}) {
  const events = [], random = makeRandom(5);
  let now = 0;
  const media = {audio:{sampleRate:RATE}, room:{dataset:{live:"/live"}}, get playing() { return lines.some(([start, end]) => now >= start && now < end) ? playing : null; },
    get lineStartedAt() { return 1000 * Math.max(...lines.map(([start]) => start).filter(start => start <= now), 0); }, line, volumes:[],
    setVolume(volume) { this.volumes.push(volume); }, lastLines:() => line, discardLive() {}, pcm:() => new ArrayBuffer(2),
    livePart:async (_speech, mode) => words(now, mode),
    robinSound(from, to) { const start = Math.round((clock.ms / 1000 - from) * RATE); return Float32Array.from({length:Math.round((from - to) * RATE)}, (_, i) => robin[start + i] || 0); }};
  const mic = new OpenMic(media, isOpen, speech => { events.push({at:now, ...speech}); return onSpeech(); });
  mic.rate = RATE;
  // The microphone was open for a moment before her first line.
  if (room !== null) mic.roomPowers = Array(20).fill(room * room / 3);
  for (let first = 0; first < seconds * RATE; first += SIZE) {
    const data = Float32Array.from({length:SIZE}, (_, i) => {
      const place = first + i;
      return you(place / RATE, place) + echo * (robin[place - 4800] || 0) + noise * random();
    });
    now = (first + SIZE) / RATE;
    clock.ms = now * 1000;
    mic.hear(data);
    clock.ms += answerMs;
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

const HALF = RATE / 2, EARLIER = EchoFinder.LONGEST_DELAY * RATE;
const robinUntil = end => robinVoice.slice(end - HALF - EARLIER, end);
// A small loud speaker bends the sound, and the filter leaves only a weak rest of it next to a fan.
const brokenEcho = (end, delay = 9600, random = makeRandom(end)) =>
  robinVoice.slice(end - HALF - delay, end - delay).map(value => Math.tanh(value * 20) * .02 + .02 * random());

test("an echo is the same sound as Robin's, your voice is not", () => {
  const echo = new EchoFinder(RATE), end = 3 * RATE;
  assert.equal(echo.isEcho(robinVoice.slice(end - HALF - 9600, end - 9600).map(value => value * .2), robinUntil(end)).surely, true);
  assert.equal(echo.isEcho(yourVoice.slice(end - HALF, end), robinUntil(end)).maybe, false);
  assert.equal(echo.isEcho(yourVoice.slice(end - HALF, end), new Float32Array(HALF + EARLIER)).maybe, false);
});

test("a weak, broken echo is clear when the delay of the speaker is known", () => {
  const echo = new EchoFinder(RATE), ends = [2, 3, 4, 5, 6].map(second => second * RATE);
  for (const end of ends.slice(0, 3)) echo.learn(brokenEcho(end), robinUntil(end));
  assert.ok(Math.abs(echo.delay * echo.step - 9600) < 100, `delay ${echo.delay}`);
  const isEcho = sound => end => echo.isEcho(sound(end), robinUntil(end)).maybe;
  assert.equal(ends.filter(isEcho(end => brokenEcho(end))).length, 5);
  assert.ok(ends.filter(isEcho(end => yourVoice.slice(end - HALF, end))).length <= 1, "two voices can be alike by chance, but not often");
});

test("a moment when Robin is almost silent is not the source of a loud sound", () => {
  const robin = new Float32Array(5000).map((_, i) => (i < 3000 ? .1 : .0001) * Math.sin(i * i / 900));
  const scores = EchoFinder.sameness(robin.slice(3000), robin);
  assert.ok(scores[0] < .01, `score ${scores[0]}`);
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

test("a fan that gets quieter while Robin speaks does not start your turn", async () => {
  // The echo filter takes most of the fan away while she speaks, and lets it back in her short breaks.
  const fan = makeRandom(8), isBreak = t => t > 4 && t % 2 > 1.4;
  const you = t => fan() * (t < 4 || isBreak(t) ? .02 : .005);
  const {events, media} = await listen({you, room:.02, lineStart:4, words:() => "Is that cool", seconds:10});
  assert.deepEqual(events, []);
  assert.deepEqual(media.volumes, []);
});

test("pieces of her voice from a loud speaker do not stop her, also when they sound like other words", async () => {
  const loudPiece = t => t % 2 > .9 && t % 2 < 1.6;
  const you = (t, place) => loudPiece(t) ? Math.tanh((robinVoice[place - 19200] || 0) * 20) * .06 : 0;
  const {events} = await listen({robin:robinVoice, you, noise:.004, words:() => "Oh nice and cool", seconds:12});
  assert.deepEqual(events, []);
});

test("\"wait\" always stops her, but not when it is her own word", async () => {
  const call = line => listen({robin:robinVoice, echo:.3, line, you:youFrom(3, 4), words:t => t > 3.6 ? "Wait a second" : "", seconds:5});
  assert.equal((await call("The sea is huge.")).events.length, 1);
  assert.equal((await call("Then you wait for the train.")).events.length, 0);
});

// What a loud small speaker and the filter leave of her voice: bent, weak, and with noise in it.
const weakEcho = (delay, noise = .035, random = makeRandom(6)) => (t, place) => Math.tanh((robinVoice[place - delay] || 0) * 20) * .03 + noise * random();

test("a piece of her echo and then only the fan is not you", async () => {
  const isPiece = t => t > 1 && t % 3 < .7, echo = weakEcho(9600), fan = makeRandom(8);
  const {events} = await listen({robin:robinVoice, you:(t, place) => isPiece(t) ? 2 * echo(t, place) : .008 * fan(),
    words:(t, mode) => mode === "end" ? "That is cool" : "", seconds:12});
  assert.deepEqual(events, []);
});

const weakEcho9600 = weakEcho(9600, .02), weakEcho7200 = weakEcho(7200);
test("Robin keeps her volume for a weak echo that she knows", async () => {
  const {media} = await listen({robin:robinVoice, you:(t, place) => t % 4 > 2.2 ? 2 * weakEcho9600(t, place) : 0, words:() => "", seconds:14});
  assert.ok(media.volumes.filter(volume => volume < 1).length <= 1, `${media.volumes}`);
});

test("you start while Robin thinks, and her reply starts over your voice", async () => {
  const lines = [[2.4, 8]], robin = linesOnly(lines);
  const {events} = await listen({robin, lines, echo:.6, you:youFrom(1.9, 4), words:t => t > 3.2 ? "And I also like" : "", seconds:5});
  assert.equal(events.length, 1);
});

test("Robin does not vote when she has no sound yet, or for a delay that is too short", () => {
  const echo = new EchoFinder(RATE), end = 3 * RATE;
  echo.learn(yourVoice.slice(end - HALF, end), new Float32Array(HALF + EARLIER));
  assert.equal(echo.votes.length, 0);
  echo.learn(robinVoice.slice(end - HALF, end), robinUntil(end));
  assert.ok(echo.votes[0].delay >= .05 * 4000);
});

// Robin's sound only while one of her lines plays.
const linesOnly = lines => robinVoice.map((value, i) => lines.some(([start, end]) => i >= start * RATE && i < end * RATE) ? value : 0);

test("the echo of a line after a short \"Nice!\" is still her echo", async () => {
  for (const [delay, pause] of [[.2, .05], [.3, .05], [.2, .01]]) {
    const lines = [[2, 2.7], [2.7 + pause, 6], [6.1, 6.7], [6.7 + pause, 10]], robin = linesOnly(lines);
    const you = (t, place) => .5 * (robin[place - delay * RATE] || 0);
    const {events} = await listen({robin, lines, you, words:() => "They always have", seconds:10});
    assert.deepEqual(events, [], `delay ${delay}`);
  }
});

test("your turn starts with the real level of a fan, also when the filter hides the fan while Robin speaks", async () => {
  const lines = [[3, 9]], fan = makeRandom(8);
  const you = (t, place) => fan() * (t > 3 && t < 9 ? .005 : .02) + youFrom(5, 6.5)(t, place);
  const {mic} = await listen({robin:linesOnly(lines), lines, you, words:t => t > 5.8 ? "Wait, stop" : "", seconds:6.6});
  const rec = {chunks:[], count:0, early:mic.handOver()};
  const media = Object.create(RoomMedia.prototype);
  Object.assign(media, {audio:{sampleRate:RATE}, openMic:{endHandOver() {}}});
  media.startWithEarlyWords(rec);
  const fanAlone = Float32Array.from({length:SIZE}, () => .02 * fan());
  for (let n = 0; n < 20; n++) {
    const limit = media.speechPowerLimit(rec, fanAlone, RATE);
    assert.equal(media.lastSpokenSample(rec, fanAlone, 480, limit), 0, `buffer ${n}`);
  }
});

test("in her very first line, before the room is known, wrong words do not stop her, but \"wait\" does", async () => {
  const call = text => listen({robin:robinVoice, room:null, you:youFrom(2, 4.5), words:t => t > 2.8 ? text : "", seconds:5});
  assert.equal((await call("I could not do it")).events.length, 0);
  assert.equal((await call("Wait, stop")).events.length, 1);
});

test("\"stop\" works at any moment over a loud echo", async () => {
  for (const start of [3, 5.5]) {
    const {events} = await listen({robin:robinVoice, lines:[[2, 9]], echo:.5, you:youFrom(start, start + 1.2), words:t => t > start + .8 ? "Stop please" : "", seconds:start + 2});
    assert.equal(events.length, 1, `at ${start}`);
  }
});

test("Robin waits for a quick \"yes\" that starts before her line ends", async () => {
  const lines = [[1, 6]], robin = linesOnly(lines);
  const you = (t, place) => youFrom(5.9, 6.5)(t, place) + .1 * (robin[place - 9600] || 0);
  let waited;
  const {events} = await listen({robin, lines, you, words:t => t > 6.6 ? "Yes" : "", seconds:8, afterEach:mic => {
    if (waited !== undefined || clock.ms < 6050 || !mic.speech) return;
    waited = true;
    mic.speech.lineEnded = true;
    mic.untilQuiet().then(() => { waited = clock.ms; });
  }});
  assert.equal(events.length, 1);
  assert.ok(waited === true || waited > 6600, `waited until ${waited}`);
});

test("a bump before her line does not make the whole echo yours", async () => {
  const robin = linesOnly([[2, 8]]), bump = makeRandom(3);
  const you = (t, place) => (t > 1.5 && t < 1.8 ? .1 * bump() : 0) + .3 * (robin[place - 9600] || 0);
  const {events} = await listen({robin, lines:[[2, 8]], you, words:t => t > 2.5 ? "They always have" : "", seconds:8});
  assert.deepEqual(events, []);
});

test("a quick \"yes\" right after her line is your answer", async () => {
  const lines = [[1, 6]], robin = linesOnly(lines);
  const you = (t, place) => youFrom(6.25, 6.8)(t, place) + .3 * (robin[place - 9600] || 0);
  const {events} = await listen({robin, lines, you, words:t => t > 6.5 ? "Yes" : "", seconds:8,
    afterEach:mic => { if (mic.speech && clock.ms > 6000) mic.speech.lineEnded = true; }});
  assert.equal(events.length, 1);
});

test("a steady echo with many wrong words does not stop her", async () => {
  // The filter also shifts her echo a little all the time, so the match is weak.
  const random = makeRandom(6);
  const you = (t, place) => .12 * (robinVoice[place - 9600] || 0) + .02 * random();
  const {events} = await listen({robin:robinVoice, you, words:() => "That is so cool now", seconds:15});
  assert.deepEqual(events, []);
});

test("the filter still makes the room quiet right after her line, and Robin does not learn that", async () => {
  const lines = [[2, 4], [4.6, 6], [6.6, 8]], fan = makeRandom(8);
  const isFiltered = t => lines.some(([start, end]) => t > start && t < end + .3);
  const {mic} = await listen({robin:linesOnly(lines), lines, room:.02, you:t => fan() * (isFiltered(t) ? .005 : .02), seconds:9});
  assert.ok(Math.abs(Math.log10(mic.roomPower() / (.02 ** 2 / 3))) < .1, `room ${mic.roomPower()}`);
});

test("words that come late do not make her echo look like you", async () => {
  for (const answerMs of [0, 20, 40]) {
    const {events, mic} = await listen({robin:robinVoice, answerMs, words:() => "They always have", seconds:10,
      you:(t, place) => t > 1 && t % 2 < 1.2 ? weakEcho7200(t, place) : 0});
    assert.deepEqual(events, [], `${answerMs} ms`);
    assert.ok(Math.abs(mic.echo.delay * mic.echo.step - 7200) < 150, `delay ${mic.echo.delay}`);
  }
});

test("you can stop her with \"hey Robin, stop\" and \"no, wait\" over her echo", async () => {
  for (const text of ["Hey Robin, stop", "No, wait", "Oh sorry"]) {
    const {events} = await listen({robin:robinVoice, echo:.3, you:youFrom(4, 5.2, .7), words:t => t > 4.8 ? text : "", seconds:6});
    assert.equal(events.length, 1, text);
  }
});

test("a long sentence without a stop word also gets through over her echo", async () => {
  const {events} = await listen({robin:robinVoice, echo:.2, you:youFrom(4, 8.5), words:t => t > 4.8 ? "Can I ask you about my work" : "", seconds:9});
  assert.equal(events.length, 1);
  assert.ok(events[0].at < 7.5, `at ${events[0].at}`);
});

test("one weak match does not set the delay, two that agree do", () => {
  const echo = new EchoFinder(RATE), pieces = [2, 3].map(second => [brokenEcho(second * RATE), robinUntil(second * RATE)]);
  EchoFinder.ONE_CLEAR_VOTE = 2;
  echo.learn(...pieces[0]);
  assert.equal(echo.delay, null);
  echo.learn(...pieces[1]);
  EchoFinder.ONE_CLEAR_VOTE = .24;
  assert.ok(Math.abs(echo.delay * echo.step - 9600) < 100);
});

test("Robin learns the new delay when you change the speaker", () => {
  const echo = new EchoFinder(RATE);
  const learn = (delay, seconds) => seconds.forEach(second => echo.learn(brokenEcho(second * RATE, delay), robinUntil(second * RATE)));
  learn(4800, [2, 2.5, 3, 3.5, 4, 4.5, 5, 5.5, 6, 6.5, 7, 7.5, 8, 8.5, 9, 9.5, 10, 10.5, 11, 11.5, 12]);
  assert.ok(Math.abs(echo.delay * echo.step - 4800) < 100);
  learn(14400, [2, 2.5, 3, 3.5, 4, 4.5, 5, 5.5, 6, 6.5, 7, 7.5]);
  assert.ok(Math.abs(echo.delay * echo.step - 14400) < 100, `delay ${echo.delay}`);
});

test("before Robin knows the speaker, a short loud sound does not stop her, but longer speech does", async () => {
  const call = end => listen({robin:robinVoice, you:youFrom(2, end), words:t => t > 2.4 ? "Thank you" : "", seconds:5});
  assert.equal((await call(2.55)).events.length, 0);
  assert.equal((await call(3.6)).events.length, 1);
});

test("a listening sound at the start of her echo does not stop her, but \"stop\" does", async () => {
  const call = text => listen({robin:robinVoice, echo:.3, you:youFrom(1.2, 1.7), words:t => t > 2.2 ? text : "", seconds:5});
  assert.deepEqual((await call("And alright, how much")).events, []);
  assert.equal((await call("Stop how much")).events.length, 1);
});

test("you are heard when you start in the same moment as Robin", async () => {
  const later = new Float32Array(20 * RATE);
  later.set(robinVoice.slice(0, 17 * RATE), 3 * RATE);
  const {events} = await listen({robin:later, lineStart:3, echo:.3, you:youFrom(2.9, 4.2), words:t => t > 3.9 ? "I like music" : "", seconds:5});
  assert.equal(events.length, 1);
  assert.ok(events[0].startedAt < 3300, `started at ${events[0].startedAt}`);
});

test("when her line ends while you speak, also one word or \"yeah\" is an answer, and a fan is not", async () => {
  for (const [text, count] of [["Yeah", 1], ["Mountains", 1], ["", 0]]) {
    const {events} = await listen({you:youFrom(2, 9), lines:[[0, 2.6]], words:t => t > 2.8 ? text : "", seconds:4, afterEach:mic => { if (mic.speech) mic.speech.lineEnded = true; }});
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
  mic.speech = {isYou:true, controller:new AbortController(), startedAt:0};
  let isFree = false;
  const waiting = mic.untilQuiet().then(() => { isFree = true; });
  await new Promise(resolve => setTimeout(resolve, 60));
  assert.equal(isFree, false);
  mic.letGo();
  await waiting;
  mic.speech = {isYou:true, startedAt:0};
  clock.ms = OpenMic.FIRST_WORDS_MS + 1;
  await mic.untilQuiet();
  mic.speech = {isYou:true, startedAt:0, text:"And then"};
  clock.ms = 0;
  setTimeout(() => { clock.ms = OpenMic.LONGEST_WAIT_MS + 1; }, 10);
  await mic.untilQuiet();
});

test("Robin does not wait for her own echo before her next sentence", async () => {
  const waitsFor = async sound => {
    const {mic} = await listen({robin:robinVoice, you:(t, place) => t % 2 > 1 ? weakEcho7200(t, place) : 0, words:() => "", seconds:6});
    const chunks = Array.from({length:12}, (_, n) => Float32Array.from({length:SIZE}, (_, i) => sound(5, 6 * RATE - (12 - n) * SIZE + i)));
    mic.speech = {chunks, startedAt:clock.ms, controller:new AbortController()};
    let isWaiting = true;
    const waiting = mic.untilQuiet().then(() => { isWaiting = false; });
    await settle();
    const result = isWaiting;
    mic.letGo();
    await waiting;
    return result;
  };
  assert.equal(await waitsFor(weakEcho7200), false);
  assert.equal(await waitsFor((_, place) => yourVoice[place]), true);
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
  const {events} = await listen({you:youFrom(1, 2.6), isOpen:() => clock.ms > 2300, words:t => t > 2.9 ? "And I also" : "", seconds:4, playing:null});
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
