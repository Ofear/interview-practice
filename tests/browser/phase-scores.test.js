"use strict";

const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const panel = readFileSync(__dirname + "/../../robin/static/js/technical.js", "utf8");
const {phaseScore, phaseClock, phaseTimes, questionEnds} = vm.runInNewContext(panel + "\n({phaseScore, phaseClock, phaseTimes, questionEnds})");
const bank = JSON.parse(execFileSync("python3", ["-c", `
import json
from robin.technical.exercises import questions_for_task
from robin.technical.coding_problems import problem_by_id
from robin.technical.design_prompts import prompt_by_id
coding = questions_for_task("coding", problem_by_id("gift-card-pair"), True)
design = questions_for_task("design", prompt_by_id("url-shortener"), True)
print(json.dumps({"coding": {q["phase"]["key"]: q["phase"] for q in coding},
                  "design": {q["phase"]["key"]: q["phase"] for q in design},
                  "topics": prompt_by_id("url-shortener")["topics"]}))`], {cwd: __dirname + "/../.."}));
const coding = bank.coding, design = bank.design;
const passed = {value: "def find_gift_pair(prices, card):\n    seen = {}\n    return []", check: "10 of 10 tests passed · python. Next?", hints: [0, 3]};

function metLabels(result) {
  return result.signals.filter(signal => signal.proof).map(signal => signal.label);
}

test("a strong clarify answer scores 4 and quotes the user's own sentences", () => {
  const answer = "Can the list be empty? Prices can repeat, and one can be 0. How large can it get, up to 10,000 items?";
  const result = phaseScore(coding.clarify, [answer], null);
  assert.equal(result.score, 4);
  assert.equal(result.name, "Strong");
  for (const signal of result.signals) {
    assert.ok(answer.includes(signal.proof.quote), signal.proof.quote);
    assert.equal(signal.proof.from, "your answer");
  }
});

test("an answer with no signal scores 1 and lists what is missing", () => {
  const result = phaseScore(coding.clarify, ["I will just start."], null);
  assert.equal(result.score, 1);
  assert.equal(result.name, "Not shown yet");
  assert.deepEqual(metLabels(result), []);
});

test("replies to Robin's follow-up count for the same phase", () => {
  const result = phaseScore(coding.complexity, ["It is fast.", "Time is O(n). Space is O(n) for the map."], null);
  assert.equal(result.score, 4);
  assert.equal(result.signals[0].proof.quote, "Time is O(n).");
});

test("the complexity phase checks the best known time", () => {
  const slow = phaseScore(coding.complexity, ["Time is O(n^2) and space is constant."], null);
  assert.deepEqual(metLabels(slow), ["Gave a time cost", "Gave a space cost"]);
  assert.equal(phaseScore(coding.complexity, ["It is linear time and needs extra memory for the map."], null).score, 4);
});

test("the code phase is scored on the saved solution and the tests", () => {
  assert.equal(phaseScore(coding.code, [""], passed).score, 4);
  const half = phaseScore(coding.code, [""], {...passed, check: "5 of 10 tests passed · python."});
  assert.deepEqual(metLabels(half), ["Saved a solution", "Half or more of the tests pass"]);
  assert.equal(phaseScore(coding.code, [""], {...passed, check: "2 of 10 tests passed · python."}).score, 2);
  assert.equal(phaseScore(coding.code, [""], {...passed, check: ""}).score, 2);
  assert.equal(phaseScore(coding.code, ["I wrote it."], null).score, 1);
  assert.equal(phaseScore(coding.code, [""], passed).signals[0].proof.quote, "def find_gift_pair(prices, card):");
});

test("a hint keeps the code phase at 3 and says why", () => {
  const result = phaseScore(coding.code, [""], {...passed, hints: [1, 3]});
  assert.equal(result.score, 3);
  assert.match(result.note, /hint/);
  assert.equal(phaseScore(coding.code, [""], {...passed, hints: [1, 3], check: "5 of 10 tests passed"}).note, "");
});

test("the test phase needs a trace, an edge case and a test run", () => {
  const answer = "For the example it returns [2, 3]. With two items of the same price it returns [0, 1].";
  assert.equal(phaseScore(coding.test, [answer], passed).score, 4);
  assert.equal(phaseScore(coding.test, [answer], null).score, 3);
});

test("design phases read numbers, the board and the design topics", () => {
  assert.equal(phaseScore(design.estimates, ["About 4,000 reads per second and 3 TB of storage."], null).score, 4);
  assert.equal(phaseScore(design.estimates, ["A lot of traffic."], null).score, 1);
  const board = {value: "Client -> load balancer -> API\nAPI -> cache -> database"};
  const high = phaseScore(design.high_level, ["A request goes to the API first."], board);
  assert.equal(high.score, 4);
  assert.equal(high.signals[0].proof.from, "your board");
  assert.equal(phaseScore(design.high_level, ["A request goes to the API first."], {value: "Client -> cache"}).score, 3);
  const deep = phaseScore(design.deep_dive, ["A hot link can overload the cache, so I add replicas. A counter in base62 keeps codes unique. " +
    "POST /links and GET /code use a 302 redirect. Rate limit abuse. Shard the key-value database. Clicks go to a queue for analytics."],
    {value: "Client -> API"}, bank.topics);
  assert.equal(deep.score, 4);
  assert.match(deep.signals[2].proof.quote, /^\d+ of 10: /);
  assert.equal(phaseScore(design.deep_dive, ["A hot link can overload one node, so I add replicas."], null, bank.topics).score, 3);
});

test("the API phase does not count a plain verb as a method", () => {
  const result = phaseScore(design.api, ["We get the link and return it."], null);
  assert.deepEqual(metLabels(result), ["Named the input or output"]);
  assert.equal(phaseScore(design.api, ["POST /links returns the code. GET /{code} returns a 302."], null).score, 4);
});

test("the timer shows the phase, its share and the time over", () => {
  const phase = coding.approach;
  assert.deepEqual({...phaseClock(phase, 75000)}, {text: "Phase 2 of 6 · Approach · 1:15 of 6:00", over: false});
  assert.deepEqual({...phaseClock(phase, 6 * 60000 + 30000)}, {text: "Phase 2 of 6 · Approach · 6:30 of 6:00 · 0:30 over", over: true});
  assert.deepEqual({...phaseClock(phase, 6 * 60000 + 400)}, {text: "Phase 2 of 6 · Approach · 6:00 of 6:00", over: false});
  assert.equal(phaseClock(phase, 6 * 60000 + 1000).text, "Phase 2 of 6 · Approach · 6:01 of 6:00 · 0:01 over");
});

test("each phase lasts until the next phase that started", () => {
  assert.deepEqual([...phaseTimes([0, 60000, null, 200000], 260000)], [60000, 140000, null, 60000]);
  assert.deepEqual([...phaseTimes([0, 30000, undefined, undefined, undefined, undefined, 90000], 500000)],
    [30000, 60000, null, null, null, null, 410000]);
  assert.deepEqual([...phaseTimes([], 1000)], []);
});

test("Robin's pacing follows the phase shares, and old rounds keep the equal split", () => {
  const phases = Object.values(coding).map(phase => ({phase}));
  assert.deepEqual([...questionEnds(phases, 35 * 60000, true)].map(ms => ms / 60000), [3, 9, 24, 29, 31, 35]);
  assert.deepEqual([...questionEnds(phases, 30 * 60000, false)].map(ms => ms / 60000), [5, 10, 15, 20, 25, 30]);
  const old = [{}, {}, {}];
  assert.deepEqual([...questionEnds(old, 30 * 60000, true)], [1, 2, 3].map(n => 30 * 60000 / 3 * n));
});

test("words that every answer has do not count as a signal", () => {
  assert.ok(phaseScore(design.trade_offs, ["I am not sure or I don't know, but I would pick one."], null).score < 4);
  assert.ok(phaseScore(coding.approach, ["First I set up the input and count step by step, simple."], null).score < 4);
  assert.ok(phaseScore(design.requirements, ["Users can do it, it should be fast first."], null).score < 4);
  assert.ok(!metLabels(phaseScore(design.api, ["We support read/write for the links."], null)).includes("Named a path"));
});

test("spoken answers can still meet the clarify and cost signals", () => {
  assert.ok(metLabels(phaseScore(coding.clarify, ["I want to know if the list can be empty."], null)).includes("Asked a clarifying question"));
  assert.ok(metLabels(phaseScore(coding.complexity, ["The time is big O of n."], null)).includes("Gave a time cost"));
});

test("zero tests is not half of the tests", () => {
  const result = phaseScore(coding.code, [], {value: "def f(): pass", check: "0 of 0 tests passed · python.", hints: [0, 3]});
  assert.deepEqual(metLabels(result), ["Saved a solution"]);
});
