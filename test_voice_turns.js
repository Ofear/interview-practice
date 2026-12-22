"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const context = vm.createContext({clearTimeout,document:{getElementById:() => ({checked:true})},
  AudioWorkletProcessor:class { constructor() {this.port = {};} }, registerProcessor() {}});
function load(file, name) {
  return vm.runInContext(readFileSync(__dirname + "/static/" + file, "utf8") + "\n" + name, context);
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
  const room = readFileSync(__dirname + "/static/room.js", "utf8");
  assert.match(room, /ownWordsText: el\("terms"\)\.dataset\.ownWords/);
  assert.match(room, /RoomMedia\.withOwnWords\(savedState\.termsText, el\("terms"\)\.dataset\.ownWords \|\| "",\s*el\("terms"\)\.defaultValue, savedState\.ownWordsText \?\? null\)/);
  const many = Array.from({length:16}, (_, n) => `Saved${n}`).join(", ");
  const resumed = RoomMedia.withOwnWords(many, "Own1", "", "");
  assert.equal(RoomMedia.ownWordsFirst(resumed, "", "Own1").slice(0, 16)[0], "Own1");
  assert.ok(resumed.split(", ").includes("Saved15"));
});
