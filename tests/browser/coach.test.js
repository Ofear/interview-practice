"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const read = file => readFileSync(__dirname + "/../../robin/static/js/" + file, "utf8");
const load = (name, files, more = {}) => vm.runInNewContext(files.map(read).join("\n") + "\n" + name, {setInterval() {}, ...more});
const plain = value => JSON.parse(JSON.stringify(value));

const VoiceMeasure = load("VoiceMeasure", ["delivery.js"]);
const DeliveryNotes = load("DeliveryNotes", ["look.js", "delivery.js"]);
const LookWatcher = load("LookWatcher", ["look.js"]);
const CoachReport = load("CoachReport", ["coach-report.js"]);
const BoardText = load("BoardText", ["drawing-board.js"]);

// Parts of [seconds, loudness] at 16 kHz.
function sound(...parts) {
  const samples = parts.flatMap(([seconds, loudness]) => Array.from({length:seconds * 16000}, (_, i) => Math.round(loudness * Math.sin(i / 5))));
  return Int16Array.from(samples).buffer;
}
const measure = (...parts) => plain(VoiceMeasure.from(VoiceMeasure.loudness(sound(...parts))));

test("the speaking time has no long pauses and no quiet ends", () => {
  assert.deepEqual(measure([1, 0], [2, 8000], [1.5, 0], [3, 8000], [2, 0]), {seconds:5, pauses:1, longest:1.5});
});

test("a short pause belongs to the speech, and room noise is not speech", () => {
  assert.deepEqual(measure([1, 150], [2, 6000], [.5, 150], [2, 6000], [1, 150]), {seconds:4.5, pauses:0, longest:0});
  assert.deepEqual(measure([1, 100], [2, 6000], [2, 100], [2, 6000]), {seconds:4, pauses:1, longest:2});
});

test("silence has no speech", () => assert.deepEqual(measure([2, 0]), {seconds:0, pauses:0, longest:0}));

test("the speed needs a long enough answer", () => {
  const notes = new DeliveryNotes();
  notes.addVoice(0, "one two three", {seconds:2, pauses:0, longest:0});
  assert.equal(notes.pace(0), null);
  notes.addVoice(0, "word ".repeat(27), {seconds:10, pauses:1, longest:1.4});
  assert.equal(notes.pace(0), 150);
  assert.match(notes.lines()[0], /about 150 words per minute\. That is easy to follow/);
  assert.match(notes.lines()[1], /Long pauses: 1\. The longest was 1.4 seconds/);
});

test("unsure words are counted and nothing is said about an empty practice", () => {
  const notes = new DeliveryNotes();
  assert.deepEqual(plain(notes.lines()), []);
  notes.addVoice(1, "I think it was maybe fine. I'm not sure.", {seconds:3, pauses:0, longest:0});
  assert.deepEqual(plain(notes.lines()), ["Unsure words, like “maybe” or “I think”: 3 times. Say what you know as a fact."]);
});

const at = (side, down = 4) => ({face:true, side, down});

test("your usual direction is the screen, also with a camera next to it", () => {
  const looks = [...Array(20).fill(at(18)), at(-4), at(-5), at(18), {face:true, closed:true}, {face:false}];
  assert.deepEqual(plain(LookWatcher.judge(looks)), {pictures:25, away:3, longestAway:1.2});
  assert.equal(LookWatcher.judge([]), null);
});

test("the report tells how often you looked at the screen", () => {
  const notes = new DeliveryNotes();
  notes.addLook(0, {pictures:20, away:5, longestAway:2.4});
  assert.deepEqual(plain(notes.lines()), ["You looked at the screen in 75% of your speaking time. Your longest look away was about 2.4 seconds."]);
});

test("the memory gets the answers of each question, without skipped ones", () => {
  const entries = [{answer:"A", reply:"B", extra:{answer:"C"}, retries:[{answer:"D"}]}, {skipped:true}, {answer:"E", reply:"", retries:[]}];
  assert.deepEqual(plain(CoachReport.rows(entries, new DeliveryNotes())),
    [{index:0, answers:["A", "B", "C", "D"], pace:null}, {index:2, answers:["E"], pace:null}]);
});

test("the board reads links and single boxes from the text", () => {
  assert.deepEqual(plain(BoardText.read("Notes here\nClient -> API → Cache\n[Queue]\nAPI -> Cache")),
    {boxes:["Client", "API", "Cache", "Queue"], links:[["Client", "API"], ["API", "Cache"]]});
});

test("a note after a link and another spelling do not make new parts", () => {
  assert.deepEqual(plain(BoardText.read("Client -> API : POST /links\nclient -> CDN")), {boxes:["Client", "API", "CDN"], links:[["Client", "API"], ["Client", "CDN"]]});
  assert.equal(BoardText.withBox("Client -> API", "client"), "Client -> API");
});

test("drawing changes only the lines it needs", () => {
  let text = BoardText.withBox("My notes", "Queue");
  assert.equal(text, "My notes\n[Queue]");
  text = BoardText.withLink(BoardText.withBox(text, "Worker"), "Queue", "Worker");
  assert.equal(text, "My notes\nQueue -> Worker");
  assert.equal(BoardText.withLink(text, "Queue", "Worker"), text);
  assert.equal(BoardText.withLink(text, "Queue", "Queue"), text);
  assert.equal(BoardText.withBox(text, " a -> b [x] "), text + "\n[a b x]");
});

test("a removed box leaves the other parts on the board", () => {
  assert.equal(BoardText.withoutBox("Notes\nClient -> API -> Cache -> DB", "API"), "Notes\nCache -> DB\n[Client]");
  assert.equal(BoardText.withoutBox("[Queue]\nNotes", "Queue"), "Notes");
  assert.equal(BoardText.withoutBox("Client -> API\n[client]", "Client"), "[API]");
  assert.equal(BoardText.withoutBox("A -> B -> C : by post", "C"), "A -> B : by post");
});

test("each box stands right of the parts that point to it, also in a circle", () => {
  assert.deepEqual(plain(BoardText.columns(BoardText.read("Client -> API -> DB\nAPI -> Cache"))), {Client:0, API:1, DB:2, Cache:2});
  assert.equal(Object.keys(BoardText.columns(BoardText.read("A -> B -> A"))).length, 2);
});
