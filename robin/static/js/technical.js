"use strict";

function mentionsDesignTerm(text, word) {
  const literal = word.replace(/[.*+?^$()|[\]{}\\]/g, "\\$&");
  const start = /^\w/.test(word) ? "(?<!\\w)" : "";
  const end = /\w$/.test(word) ? "(?!\\w)" : "";
  return new RegExp(start + literal + end, "i").test(text);
}

const PHASE_SCORE_NAMES = ["", "Not shown yet", "Some signs", "Good", "Strong"];

function clockText(ms) {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
}

function phaseClock(phase, usedMs) {
  const shareMs = phase.minutes * 60000;
  const over = Math.floor(usedMs / 1000) * 1000 > shareMs;
  let text = "Phase " + phase.number + " of " + phase.count + " · " + phase.name + " · " +
    clockText(usedMs) + " of " + clockText(shareMs);
  if (over) text += " · " + clockText(usedMs - shareMs) + " over";
  return {text, over};
}

// A phase lasts until the next phase starts. The last one lasts until the end mark.
function phaseTimes(starts, end) {
  return Array.from(starts, (start, i) => {
    if (start === undefined || start === null) return null;
    const next = starts.slice(i + 1).find(value => value !== undefined && value !== null);
    return (next ?? end) - start;
  });
}

// When each question should end, in ms. Phase questions get their phase share; other questions share equally.
function questionEnds(questions, totalMs, usePhases) {
  const weights = questions.map(question => usePhases && question.phase ? question.phase.minutes : 1);
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  let done = 0;
  return weights.map(weight => {
    done += weight;
    return totalMs * done / total;
  });
}

function sentences(text) {
  return text.split(/(?<=[.!?])\s+|\n+/).map(line => line.trim()).filter(Boolean);
}

function findLine(sources, matches) {
  for (const {from, text} of sources) {
    const line = sentences(text).find(matches);
    if (line) return {from, quote: line.slice(0, 200)};
  }
  return null;
}

function testCounts(check) {
  const match = /(\d+) of (\d+) tests passed/.exec(check || "");
  return match ? {passed: Number(match[1]), total: Number(match[2]), line: match[0]} : null;
}

function longestLine(code) {
  const lines = code.split("\n").map(line => line.trim()).filter(line => line && !/^(#|\/\/)/.test(line));
  return lines.reduce((longest, line) => line.length > longest.length ? line : longest, "").slice(0, 160);
}

function checkProof(name, sources, work, topics) {
  const tests = testCounts(work?.check);
  const value = work?.value || "";
  if (name === "solution") return value.trim() ? {from: "your code", quote: longestLine(value)} : null;
  if (name === "tests_ran") return tests ? {from: "tests", quote: tests.line} : null;
  if (name === "tests_half") return tests && tests.total && tests.passed * 2 >= tests.total ? {from: "tests", quote: tests.line} : null;
  if (name === "tests_all") return tests && tests.total && tests.passed === tests.total ? {from: "tests", quote: tests.line} : null;
  if (name === "numbers") return findLine(sources, line => /\d/.test(line));
  if (name === "links") {
    const links = value.split("\n").map(line => line.trim()).filter(line => line.includes("->") || line.includes("→"));
    return links.length >= 2 ? {from: "your board", quote: links.slice(0, 3).join(" · ")} : null;
  }
  if (name === "topics") {
    const said = sources.map(source => source.text).join("\n");
    const covered = topics.filter(topic => topic.words.some(word => mentionsDesignTerm(said, word)));
    if (!topics.length || covered.length * 2 < topics.length) return null;
    return {from: "design topics", quote: covered.length + " of " + topics.length + ": " + covered.map(topic => topic.name).join(", ")};
  }
  return null;
}

// Score 1-4 = 1 + the rubric signals the user showed. Every met signal keeps its proof.
function phaseScore(phase, answers, work, topics = []) {
  const sources = answers.filter(Boolean).map(text => ({from: "your answer", text}));
  if (phase.board && work?.value) sources.push({from: "your board", text: work.value});
  const signals = phase.signals.map(signal => ({label: signal.label, proof: signal.check ?
    checkProof(signal.check, sources, work, topics) :
    findLine(sources, line => signal.words.some(word => mentionsDesignTerm(line, word)))}));
  let score = 1 + signals.filter(signal => signal.proof).length;
  let note = "";
  if (phase.key === "code" && work?.hints?.[0] > 0 && score > 3) {
    score = 3;
    note = "Highest score is 3 because you opened a hint.";
  }
  return {score, name: PHASE_SCORE_NAMES[score], signals, note};
}

function solutionPanel(room, media, pad) {
  const el = id => document.getElementById(id);
  const spec = JSON.parse(el("technical-data").textContent);
  const input = pad.input;
  const drafts = {};
  const tools = document.createElement("div");
  const output = document.createElement("div");
  const language = document.createElement("select");
  const hint = document.createElement("p");
  let checkedText, checkedLanguage, active, result, hintIndex = 0, current;
  const run = document.createElement("button");
  const help = document.createElement("button");
  const summary = document.createElement("p");
  const coding = Boolean(spec?.starter);
  const design = spec && !coding;

  function links(text) {
    return text.split("\n").filter(line => line.includes("->") || line.includes("→"))
      .map(line => line.split(/\s*(?:->|→)\s*/).filter(Boolean)).filter(nodes => nodes.length > 1);
  }

  function coverage(text) {
    const covered = spec.topics.filter(t => t.words.some(word => mentionsDesignTerm(text, word)));
    return covered.length + " of " + spec.topics.length + " design topics mentioned" +
      (covered.length ? " · " + covered.map(t => t.name).join(", ") : "");
  }

  const board = design && room.dataset.workStep ? new DrawingBoard(input, boardHost()) : null;
  function boardHost() {
    const host = document.createElement("div");
    host.id = "drawing-board";
    input.before(host);
    return host;
  }

  function update() {
    if (coding) {
      if (checkedText !== input.value || checkedLanguage !== language.value) {
        result = "";
        output.replaceChildren();
      }
      return;
    }
    if (!design) return;
    output.replaceChildren();
    summary.textContent = coverage(input.value);
    if (board) return board.draw();
    for (const nodes of links(input.value)) {
      const row = document.createElement("div");
      for (const name of nodes) {
        if (row.childNodes.length) row.append(" → ");
        const node = document.createElement("span");
        node.textContent = name;
        row.append(node);
      }
      output.append(row);
    }
  }

  function showHint() {
    hint.textContent = spec.hints[hintIndex - 1] || "";
    help.disabled = hintIndex === spec.hints.length;
  }

  function load(work) {
    if (!spec) return;
    current = work;
    if (coding) {
      for (const key of Object.keys(drafts)) delete drafts[key];
      if (work.value && work.language) drafts[work.language] = work.value;
      const preferred = work.draftLanguage || work.language || "python";
      language.value = spec.starter[preferred] ? preferred : language.options[0].value;
      active = language.value;
      if (work.draft === undefined && !input.value) input.value = spec.starter[active];
      hintIndex = Math.min(work.hints?.[0] || 0, spec.hints.length);
      showHint();
      checkedText = work.value;
      checkedLanguage = work.language;
      result = work.check || "";
      output.textContent = result;
      el("work-status").textContent = "Run tests here. Use this solution to put your work in the report.";
    } else {
      input.placeholder = "One link per line. For example, " + spec.example;
      el("work-status").textContent = "Connect two parts with -> to see the path. Add notes on separate lines.";
    }
    update();
  }

  async function check() {
    const solution = input.value, lang = language.value;
    run.disabled = true;
    output.textContent = "Running tests…";
    try {
      const response = await media.post(room.dataset.workCheck, {plan:room.dataset.plan,
        solution, language:lang, run:true});
      const data = await response.json();
      if (solution !== input.value || lang !== language.value) return;
      if (data.error) { output.textContent = data.error; return; }
      checkedText = solution;
      checkedLanguage = lang;
      result = data.passed + " of " + data.total + " tests passed · " + lang + ". " + data.hint;
      output.textContent = result;
      output.scrollIntoView({block:"nearest"});
      for (const [i, row] of data.examples.entries()) {
        const example = document.createElement("p");
        example.textContent = "Example " + (i+1) + (row.passed ? " passed" :
          " · " + (row.error || "Expected " + JSON.stringify(row.expected) + ", got " + JSON.stringify(row.got)));
        output.append(example);
      }
    } catch { output.textContent = "Tests could not run. Your solution is still here."; }
    finally { run.disabled = false; }
  }

  if (spec) {
    el("work-title").textContent = spec.title;
    tools.className = "task-tools";
    output.className = "task-output";
    output.id = "task-output";
    output.setAttribute("role","status");
    input.before(tools);
    input.after(summary, output, hint);
    input.addEventListener("input", update);
    if (coding) {
      input.wrap = "off";
      language.setAttribute("aria-label", "Code language");
      for (const name of Object.keys(spec.starter))
        language.add(new Option(name === "python" ? "Python" : "JavaScript",name));
      language.value = "python";
      active = language.value;
      language.onchange = () => {
        drafts[active] = input.value;
        active = language.value;
        input.value = drafts[active] ?? spec.starter[active];
        input.dispatchEvent(new Event("input"));
      };
      run.type = "button"; run.id = "run-tests"; run.textContent = "Run tests"; run.onclick = check;
      help.type = "button"; help.className = "light"; help.textContent = "Show hint";
      help.onclick = () => {
        hintIndex++;
        showHint();
        if (current) current.hints = [hintIndex, spec.hints.length];
        room.dispatchEvent(new Event("work-hint"));
      };
      tools.append(language, run, help);
    }
  }
  return {load, saveDraft(work) {
    if (coding) {
      work.draftLanguage = language.value;
      work.hints = [hintIndex, spec.hints.length];
    }
  }, save(work) {
    if (coding) {
      work.language = language.value;
      work.hints = [hintIndex, spec.hints.length];
      work.check = checkedText === work.value && checkedLanguage === work.language ? result : "";
    }
    if (design) work.check = coverage(work.value);
  }};
}
