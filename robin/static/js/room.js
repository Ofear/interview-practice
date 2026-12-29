"use strict";

(() => {
  const el = id => document.getElementById(id);
  const room = el("room");
  const questions = JSON.parse(el("question-data").textContent);
  const freshPrompts=JSON.parse(el("fresh-data").textContent);
  const sources = JSON.parse(el("report-data").textContent);
  const notice = text => { el("notice").textContent = text; };
  const media = new RoomMedia(room, notice);
  const call = new CallControls(room, media, {mic: () => mic(), cancelMic: cancelInput,
    listen: listenIfReady, youSpeak: speech => youSpeak(speech), onMute: muted => { controls(); notice(muted ? "Your mic is muted. You can type." : ""); }, end: () => report(), pause: el("pause") ? pauseRoom : undefined});
  let work = null, companyNotes = "", ownsSave = false;
  const replyEditors = new WeakMap();
  const pad = new WorkPanel(text => {
    if (!work) return;
    delete work.draft;
    delete work.draftLanguage;
    const changed = text !== work.value;
    if (changed) {
      if (work.reply) {
        work.earlierReplies ??= [];
        work.earlierReplies.push({question:work.follow, reply:work.reply});
        work.reply = "";
      }
      work.value = text;
      work.follow = "";
    }
    panel.save(work);
    showWorkQuestion();
    saveWorkChange(!changed);
    if (changed || !work.follow) askAboutWork(work, text);
  }, async text => {
    if (!work) return "This question has ended.";
    work.draft=text;
    panel.saveDraft(work);
    if (!session.saving) return "Draft kept in this tab. Saving was off at the start.";
    await session.save();
    return session.saving ? "Private draft saved. Only a confirmed solution enters your report." : "Draft kept in this tab. Check your connection before leaving.";
  });
  const panel = solutionPanel(room, media, pad);
  const people = JSON.parse(el("group-data").textContent || "[]");
  const table = people.length ? new GroupTable(room, media, people) : null;
  const shared = new SharedWork(room, media, pad, {changed: () => session.save(), say: text => saySomething(text), answered: afterStep,
    isFree: () => !paused && !waiting && ["main","follow"].includes(phase) && micState !== "reading" && !media.speaking && !media.recording?.started});
  const coach = new CoachReport(room, media);
  const watcher = new LookWatcher(room, media, () => Boolean(media.recording?.started));
  let run = newRun();
  let delivery = new DeliveryNotes();
  let startLine = room.dataset.startLine || "";
  let isNewPractice = true, cameraWasOn = false;
  function newRun() { return crypto.randomUUID().replaceAll("-", ""); }
  room.addEventListener("work-hint", () => session.save());
  function saveWorkChange(review = true) {
    if (entries[work.index]) delete entries[work.index].note;
    session.save();
    if (phase === "report") {
      reviewing = 0;
      renderReport();
      if (review && room.dataset.dialogue) reviewDiscussion(generation);
    }
  }
  async function askAboutWork(target, solution) {
    try {
      const response = await media.post(room.dataset.workCheck, {plan:room.dataset.plan, solution});
      const data = await response.json();
      if (target !== work || solution !== target.value) return;
      work.follow = data.question;
      const last = work.earlierReplies?.at(-1);
      if (last?.question === work.follow) work.reply = work.earlierReplies.pop().reply;
      showWorkQuestion();
      saveWorkChange();
      notice("Solution added. Robin has a question about your work.");
    } catch {
      if (target === work && target.value === solution)
        notice("Your solution is here. Use it again to retry the question.");
    }
  }
  function saveWorkReply(text) {
    work.reply = text.trim();
    replyEditors.delete(work);
    saveWorkChange();
    notice("Your work-sample answer is in your report.");
  }
  function showWorkQuestion() {
    const visible=work?.follow && ["main","follow"].includes(phase);
    el("work-discussion").hidden=!visible;
    if (visible) {
      el("work-question").textContent=work.follow;
      el("work-reply").value=work.reply || "";
    }
  }
  el("hear-work").onclick=()=>{if(micState==="off" && !waiting) media.speak(work.follow,{text:work.follow},false);};
  el("save-work-reply").onclick=()=>{
    saveWorkReply(el("work-reply").value);
  };
  let clipUrl = null;
  function clearClip() {
    const player = el("clip-player");
    player.pause();
    if (clipUrl) URL.revokeObjectURL(clipUrl);
    clipUrl = null;
    player.removeAttribute("src");
    el("save-clip").removeAttribute("href");
    el("voice-clip").hidden = true;
  }
  room.addEventListener("practice-clip", event => {
    clearClip();
    clipUrl = URL.createObjectURL(event.detail);
    el("clip-player").src = clipUrl;
    el("save-clip").href = clipUrl;
    el("voice-clip").hidden = false;
  });
  el("delete-clip").onclick = clearClip;
  el("keep-clip").onchange = () => { if (!el("keep-clip").checked) clearClip(); };
  let fixing = null;
  const entries = [];
  const phasesOn = room.dataset.phases === "1" && questions.some(q => q.phase);
  const designTopics = JSON.parse(el("technical-data").textContent)?.topics || [];
  let phaseStarts = [];
  let exchanges = [];
  let pendingWords = "";
  let answerParts = [];
  let reviewing = 0;
  let reviewNumber = 0;
  let phase = "setup";
  let index = 0;
  let generation = 0;
  let prompt = "";
  let terms = [];
  let background = "";
  let spokenDraft = false;
  let reopenedDraft = null;
  let micState = "off";
  let micAttempt = 0;
  let waiting = false;
  let retryEntry;
  let savedState = null;
  let baseline = [];
  let paused = false;
  let saveMessage = "";
  const pending = new Map();
  const session = new PracticeSession(room, snapshot, finishTimedPractice,
    (text, canRetry) => {
      saveMessage = text;
      el("save-leave").hidden = true;
      el("retry-save").hidden = !canRetry;
      notice(text);
    });

  let finishingVoice = false;
  // goesOn: you started to speak again while Robin read your words. unanswered: Robin did not answer the words in the box yet.
  // beforeReply: the state from before Robin's last reply, so she can take it back.
  let goesOn = false, unanswered = false, beforeReply = null;
  let finishTimer;
  function finishTimedPractice() {
    // Stop the microphone at the deadline. Finish reading the sound already captured.
    if (call.handsFree && !call.muted && ["main", "follow"].includes(phase) &&
        (micState === "reading" || (micState === "on" && media.recording?.started))) {
      finishingVoice = true;
      room.inert = true;
      notice("Time is up. Checking your last words…");
      finishTimer = setTimeout(() => {
        report();
        notice("Time is up. Robin could not read the last recording in time.");
      }, 10000);
      if (micState === "on") mic();
      return;
    }
    report();
    notice("Your practice time is up.");
  }

  function snapshot() {
    // A confirmed main answer can be saved before the model finishes its follow-up.
    const safePhase = ["retry","transfer"].includes(phase) ? "report" : phase === "main" && entries[index] ? "follow" : phase;
    return structuredClone({plan: room.dataset.plan, run, remembers:Boolean(el("remember-practice")?.checked), delivery:Array.from(delivery.rows, row => row || null), phase: safePhase, index, entries, phaseStarts, baseline, minutes: session.minutes,
      elapsed: session.time(), background, work, companyNotes, exchanges, pendingWords, spokenDraft: Boolean(pendingWords && spokenDraft), answerParts, handsFree:call.handsFree,
      longPauses:Boolean(el("long-pauses")?.checked), style:el("practice-mode").value, termsText: el("terms").value,
      ownWordsText: el("terms").dataset.ownWords || ""});
  }

  function pauseRoom() {
    if (finishingVoice || paused || phase === "report" || phase === "setup" || phase === "retry") return;
    paused = true;
    shared.close();
    cameraWasOn = Boolean(media.cameraStream);
    media.clearPrepared();
    focusOnRobin(false);
    call.state(false); pad.close(); el("clip-player").pause();
    el("company-notes").hidden=true;
    if (phase === "main" && entries[index]) phase = "follow";
    generation++;
    media.stopVoice();
    media.cancelMic();
    media.closeCamera();
    micState = "off";
    waiting = false;
    room.dataset.thinking = "0";
    session.stop();
    session.save();
    el("break").hidden = false;
    el("save-leave").hidden = !session.saving;
    el("turn").hidden = true;
    el("session-bar").hidden = true;
    el("camera").disabled = true;
    el("resume").focus();
  }

  function openTurn() {
    if (phase === "report") return report();
    if (phase === "hello") return greet();
    const last = exchanges.at(-1);
    if (last?.kind === "explain" && last.origin !== "Shared work" && last.index === index && last.phase === phase) {
      const label = phase === "main" ? "Question " + (index + 1) + " of " + questions.length : "Follow-up to question " + (index + 1);
      ask(phase, last.robin, label, {origin:last.origin});
      showOpenQuestion();
      return;
    }
    if (phase === "follow") {
      const entry = entries[index];
      return ask("follow", entry.extra?.prompt || entry.follow, "Follow-up to question " + (index + 1), {origin: entry.followOrigin});
    }
    mainQuestion();
  }

  function reopenWithDraft(words, spoken, quiet = false) {
    reopenedDraft = {words, spoken, quiet};
    try { openTurn(); } finally { reopenedDraft = null; }
  }

  function greet() {
    ask("hello", "Hi, I’m Robin, your AI interviewer. Say hello when you are ready.", "Welcome");
  }

  function jobPronunciations() {
    const defaultSounds = {FDE: "F D E", SQL: "S Q L", LLM: "L L M"};
    return el("terms").value.split(",").map(item => {
      const [word, sound] = item.trim().split("=").map(value => value.trim());
      return {word, spoken: sound || Object.getOwnPropertyDescriptor(defaultSounds, word)?.value || word};
    }).filter(term => term.word).slice(0, 16);
  }

  let preparingVoice;
  function setUpWords() {
    preparingVoice ??= media.post(room.dataset.warm, {beforeCall:true}).catch(() => {});
    el("word-buttons").replaceChildren();
    terms = jobPronunciations();
    const draft = el("room-answer");
    for (const term of terms) {
      const button = element("button", term.word, "light");
      button.addEventListener("click", () => {
        const start = draft.selectionStart;
        const end = draft.selectionEnd;
        const insert = (start === end && start && /\S/.test(draft.value[start-1]) ? " " : "") + term.word;
        if (draft.value.length - (end-start) + insert.length > draft.maxLength) return;
        draft.setRangeText(insert, start, end, "end");
        draft.focus();
      });
      el("word-buttons").append(button);
    }
    background = el("background").value.trim();
  }


  function element(tag, text, className) {
    const node = document.createElement(tag);
    node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function showCredit(target, q) {
    target.append(element("span", q.origin, "origin"));
    const src = sources.find(r => r.url === q.source);
    if (src) {
      const link = element("a", src.title);
      link.href = src.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      target.append(document.createTextNode(" "), link, element("small", src.place + " · Published " + src.published));
    }
  }

  function cancelInput(keepStream = false) {
    if (finishingVoice) {
      report();
      notice("Time is up. The microphone stopped before Robin could read the last words.");
      return;
    }
    micAttempt++;
    media.cancelMic(false, keepStream);
    micState = "off";
    controls();
  }
  function listenIfReady() {
    if (!paused && !waiting && micState === "off" && ["hello","main","follow","retry","transfer"].includes(phase))
      mic();
  }
  // You speak while Robin thinks or speaks. If she did not answer yet, your new words belong to the same answer.
  // Gives false when she must go on, for example while she thinks about a turn that she cannot take back.
  function youSpeak(speech) {
    if (paused || finishingVoice || !["hello","main","follow","retry","transfer"].includes(phase)) return false;
    if (micState === "reading") {
      goesOn = true;
      return true;
    }
    if (waiting) {
      if (!room.dataset.dialogue) return false;
      generation++;
      waiting = false;
      unanswered = true;
    } else if (beforeReply && beforeReply.work === work && OpenMic.isTurnGoingOn(speech, media.robinHeardAt)) takeReplyBack();
    stopPrompt();
    return true;
  }

  function takeReplyBack() {
    const old = beforeReply;
    ({phase, index, exchanges, answerParts, phaseStarts} = old);
    entries.splice(0, entries.length, ...old.entries);
    // The report and the saved practice show these words, also if you never finish the answer.
    pendingWords = old.words;
    reopenWithDraft(old.words, true, true);
    unanswered = true;
  }

  const heard = el("last-spoken");
  const showWords = el("show-words");
  function expandWords(open) {
    heard.classList.toggle("expanded", open);
    showWords.setAttribute("aria-expanded", String(open));
    showWords.textContent = open ? "Show less" : "Show full answer";
  }
  showWords.onclick = () => expandWords(!heard.classList.contains("expanded"));
  function checkHeight() {
    showWords.hidden = heard.hidden || (!heard.classList.contains("expanded") && heard.scrollHeight <= heard.clientHeight);
  }
  new MutationObserver(() => {
    expandWords(false);
    heard.scrollTop = 0;
    checkHeight();
  }).observe(heard, {childList:true, attributes:true, attributeFilter:["hidden"]});
  new ResizeObserver(checkHeight).observe(heard);

  const focusView = el("focus-view");
  function focusOnRobin(active) {
    room.classList.toggle("focus-view", active);
    focusView.setAttribute("aria-pressed", String(active));
    focusView.textContent = active ? "Standard view" : "Focus on Robin";
  }
  focusView.onclick = () => focusOnRobin(!room.classList.contains("focus-view"));
  room.addEventListener("work-open", () => focusOnRobin(false));

  function controls() {
    room.dataset.thinking = waiting || micState === "reading" ? "1" : "0";
    const talking = call.handsFree && !call.muted;
    focusView.hidden = !talking || !call.active;
    if (focusView.hidden) focusOnRobin(false);
    el("room-answer").hidden = el("answer-label").hidden = talking;
    el("word-buttons").hidden = el("send").hidden = talking;
    el("mic").hidden = call.handsFree;
    if (talking) el("word-help").textContent = (media.openMic ? "Speak at any time." : "Speak after Robin.") + " A quiet pause sends your answer.";
    else if (call.handsFree) el("word-help").textContent = "Your mic is muted. Type your answer or select Unmute.";
    if (el("skip")) el("skip").disabled = waiting || (!talking && micState !== "off");
    el("send").disabled = waiting || micState !== "off";
    el("mic").disabled = waiting || micState === "reading";
    el("mic").textContent = micState === "on" ? "Done speaking" : micState === "starting" ? "Cancel microphone" : "Use microphone";
    el("replay").disabled = waiting || (!talking && micState !== "off");
    el("room-answer").readOnly = waiting || micState !== "off";
    for (const button of el("word-buttons").children) button.disabled = el("room-answer").readOnly;
  }

  function spokenPrompt(text, pronunciations) {
    return text.replace(/[\p{L}\p{N}+#./-]+/gu, token => {
      const punctuation = token.endsWith(".") ? "." : "";
      const word = punctuation ? token.slice(0, -1) : token;
      const term = pronunciations.find(t => t.word.toLowerCase() === word.toLowerCase());
      return term && term.spoken !== term.word ? term.spoken + punctuation : token;
    });
  }

  // Lines before the question: a short reaction, a reminder, or a new person who says hello.
  let leads = [];
  let askedBy = "";
  const closingLine = "That was the last question. Thank you for your time. Your report is on the screen.";
  function sayPrompt() {
    const lines = [...leads, {text:spokenPrompt(prompt, terms), caption:prompt, person:askedBy}];
    leads = [];
    sayLines(lines);
  }

  function lineRequest(text, person) { return table ? table.request(text, person) : {text}; }

  function sayLines([line, ...rest]) {
    table?.show(line.person);
    call.caption(line.caption || line.text);
    if (!rest.length) return media.speak(line.text, lineRequest(line.text, line.person));
    media.speak(line.text, lineRequest(line.text, line.person), false, () => sayLines(rest));
  }

  // A line next to the open question, for example about your last step in the exercise.
  function saySomething(text) {
    if (call.handsFree) cancelInput(true);
    beforeReply = null;
    sayLines([{text:spokenPrompt(text, terms), caption:text, person:askedBy}]);
  }

  function afterStep(question, answer, reply) {
    exchanges.push({index, phase, kind:"explain", prompt:question, you:answer, robin:reply, origin:"Shared work"});
    saySomething(reply);
    session.save();
  }

  // The second follow-up in a group interview comes from another person.
  function personNow() {
    const person = questions[index]?.person;
    if (!table || !person || phase === "hello") return "lead";
    return phase === "follow" && entries[index]?.extra ? table.next(person) : person;
  }

  function askNextOrFinish(lead, person = askedBy) {
    if (index < questions.length) {
      leads = lead ? [{text:lead, person}] : [];
      return mainQuestion();
    }
    report();
    table?.show("lead");
    media.speak(closingLine, table ? lineRequest(closingLine, "lead") : undefined, false, () => media.status("Ready"));
  }

  // Once, before the first question: what your earlier answers often missed.
  function firstQuestion() {
    const line = coach.remembers ? startLine : "";
    startLine = "";
    askNextOrFinish(line, "lead");
  }

  function prepareNextQuestion() {
    if (paused || !["setup","hello","main","follow"].includes(phase)) return;
    const next = phase === "main" || phase === "follow" ? index + 1 : index;
    if (questions[next]) {
      const words = phase === "setup" ? jobPronunciations() : terms;
      const request = lineRequest(spokenPrompt(questions[next].text, words), questions[next].person);
      if (request.soundOnly) media.prepare(request, "prepared", "audio/wav"); else media.prepare(request);
    }
  }

  function changePhase(next) {
    generation++;
    media.stopVoice();
    media.cancelMic(false, call.handsFree && !call.muted && !["setup","report"].includes(next));
    micState = "off";
    waiting = goesOn = unanswered = false;
    shared.close();
    phase = next;
    controls();
    notice(saveMessage);
    call.state(!["setup","report"].includes(phase), phase==="setup");
    el("dock-pause").hidden=!el("pause") || !["main","follow","hello"].includes(phase);
    if (room.dataset.tools==="0") el("device-check").hidden=true;
    el("company-notes").hidden = !["main", "follow", "report"].includes(phase);
    if (!work || (work.index !== index && !isWorkPhase(index)) || !["main","follow"].includes(phase)) {
      pad.close();
      el("open-work").hidden=true;
    }
    el("fix-turn").hidden = true;
    el("coach-hint").hidden = true;
    el("setup").hidden = phase !== "setup";
    el("recap").hidden = phase !== "report";
    el("turn").hidden = ["setup", "report"].includes(phase);
    if (el("session-bar")) el("session-bar").hidden = !["hello", "main", "follow"].includes(phase);
    if (el("break")) el("break").hidden = true;
  }

  function ask(next, question, progress, credit) {
    changePhase(next);
    prompt = question;
    askedBy = credit?.person || personNow();
    const hello = table?.hello(askedBy);
    if (hello) leads.push({text:hello, person:askedBy});
    spokenDraft = Boolean(reopenedDraft?.words && reopenedDraft.spoken);
    call.caption(question);
    el("open-work").hidden = !work || !["follow","main"].includes(phase);
    showWorkQuestion();
    el("fix-turn").hidden = phase!=="follow";
    if (phase==="follow" && el("practice-mode").value==="coach") {
      el("coach-hint").textContent=entries[index].tip;
      el("coach-hint").hidden=false;
    }
    el("open-question").hidden = true;
    el("progress").textContent = progress;
    const meter = el("question-progress");
    meter.hidden = !["main", "follow"].includes(phase);
    meter.max = questions.length;
    meter.value = index + 1;
    el("prompt").textContent = question;
    el("credit").replaceChildren();
    if (credit) showCredit(el("credit"), credit);
    el("room-answer").value = reopenedDraft?.words || "";
    el("turn").querySelectorAll(".full-voice-answer").forEach(node => node.remove());
    el("word-help").textContent = terms.length ? "Check what Robin heard. Select a wrong word, then pick its replacement." :
      "Check what Robin heard. You can edit it before you send.";
    controls();
    if (el("skip")) el("skip").hidden = !["main", "follow"].includes(phase);
    el("send").textContent = phase === "hello" ? "Start questions" : "Use these words";
    el("end").textContent = phase === "retry" ? "Back to report" : "Finish early";
    if (el("work-panel").hidden) el("prompt").focus({preventScroll:true});
    if (!reopenedDraft?.quiet) sayPrompt();
    if (call.handsFree && room.dataset.dialogue && ["main","follow"].includes(next)) preloadWords("");
    if (!["retry","transfer"].includes(phase)) session.save();
  }

  const WORK_PHASES = ["code", "high_level"];
  function isWorkPhase(number) {
    return phasesOn && WORK_PHASES.includes(questions[number]?.phase?.key);
  }

  function showPhase(q) {
    drawPhaseClock();
    if (work && isWorkPhase(index)) pad.show();
  }

  let stripIndex = -1;
  function drawPhaseStrip() {
    stripIndex = index;
    el("phase-strip").replaceChildren(...questions.filter(q => q.phase).map((q, i) => {
      const step = element("li", q.phase.name + " · " + q.phase.minutes + " min", i < index ? "done" : i === index ? "current" : "");
      step.style.flexGrow = q.phase.minutes;
      return step;
    }));
  }

  function drawPhaseClock() {
    const q = questions[index];
    const shown = phasesOn && q?.phase && ["main", "follow"].includes(phase) && phaseStarts[index] != null;
    el("phase-timer").hidden = !shown;
    if (!shown) return;
    if (stripIndex !== index) drawPhaseStrip();
    const clock = phaseClock(q.phase, session.time() - phaseStarts[index]);
    el("phase-clock").textContent = clock.text;
    el("phase-timer").classList.toggle("over", clock.over);
  }
  if (phasesOn) setInterval(drawPhaseClock, 1000);

  function phaseAnswers(entry, number) {
    const talk = exchanges.filter(row => row.index === number && row.phase !== "hello").map(row => row.you);
    return [...talk, entry.answer, entry.reply, entry.extra?.answer, entry.retries?.at(-1)?.answer];
  }

  function renderPhaseScores() {
    const area = el("phase-scores");
    const times = phaseTimes(phaseStarts, session.time());
    area.replaceChildren(element("h3", "Phase scores"),
      element("p", "Each phase is scored 1 to 4 on what interviewers look for. The proof comes from your own words, board, code and tests.", "hint"),
      element("p", room.dataset.kind === "coding" ? "Time shares split the 35 coding minutes of a 45-minute round. Companies do not publish this split." :
        "Time shares follow a common 45-minute system design plan.", "hint"));
    for (const [i, question] of questions.entries()) {
      const {phase: step} = question;
      if (!step) continue;
      const entry = entries[i];
      const row = element("section", "", "phase-score");
      const share = clockText(step.minutes * 60000);
      const used = times[i] == null ? "not reached" : clockText(times[i]) + " used of " + share;
      row.append(element("h4", step.number + ". " + step.name + " · " + step.area));
      if (!entry || entry.skipped) {
        row.append(element("p", (entry ? "Skipped" : "Not answered") + " · " + used));
        area.append(row);
        continue;
      }
      const result = phaseScore(step, phaseAnswers(entry, i), work, designTopics);
      row.append(element("p", result.score + " of 4 · " + result.name + " · " + used, "phase-result"));
      const list = element("ul", "");
      for (const signal of result.signals) {
        list.append(element("li", signal.proof ? "✓ " + signal.label + ": “" + signal.proof.quote + "” (" + signal.proof.from + ")" :
          "Not shown: " + signal.label, signal.proof ? "met" : "missing"));
      }
      row.append(list);
      if (result.note) row.append(element("p", result.note, "hint"));
      area.append(row);
    }
    area.hidden = false;
  }

  function mainQuestion() {
    const q = questions[index];
    let progress = "Question " + (index + 1) + " of " + questions.length;
    if (session.minutes && !(phasesOn && q.phase)) {
      const remaining = Math.max(0, session.minutes * 60000 - session.time());
      const share = Math.round(remaining / (questions.length - index) / 60000);
      progress += share > 0 ? " · About " + share + (share === 1 ? " minute" : " minutes") + " for this topic" : " · Less than a minute for this topic";
    }
    if (phasesOn && q.phase) phaseStarts[index] ??= session.time();
    ask("main", q.text, progress, q);
    if (phasesOn && q.phase) showPhase(q);
    if (!work && room.dataset.finalBrief && room.dataset.samples==="1" && ["coding","design"].includes(room.dataset.kind))
      addWork(index, room.dataset.finalBrief, "Round plan");
    if (!work && room.dataset.finalBrief && room.dataset.samples==="1" && room.dataset.kind === "work") {
      if (index === questions.length-1) addWork(index, room.dataset.finalBrief, "Round plan");
      else offerWork(generation,index);
    }
  }

  function workCredit(source) {
    return source==="Robin" ? "Practice task · Robin chose when to open it." : "Practice task · offered by the round plan.";
  }
  function addWork(number, brief, origin) {
    work = {index:number, prompt:brief, value:"", origin};
    pad.offer(brief, "", true, undefined, workCredit(origin));
    panel.load(work);
    shared.load(work);
    session.save();
  }

  async function offerWork(turn, number) {
    try {
      const response=await media.post(room.dataset.work,{plan:room.dataset.plan,index:number,answer:entries[number-1]?.answer || ""});
      const offer=await response.json();
      if (!offer.open || turn!==generation || paused || work || phase!=="main") return;
      addWork(number, offer.prompt, offer.origin);
    } catch {if(turn===generation) notice("The work sample could not open. You can keep answering.");}

  }

  function keepLooks(number) { delivery.addLook(Math.min(number, questions.length - 1), watcher.take()); }

  function clearDeadline() {
    clearTimeout(finishTimer);
    finishingVoice = false;
    room.inert = false;
  }

  function report() {
    clearDeadline();
    media.clearPrepared();
    session.stop();
    if (["hello","main","follow"].includes(phase)) cameraWasOn = Boolean(media.cameraStream);
    if (phasesOn && phaseStarts.length) phaseStarts[questions.length] ??= session.time();
    beforeReply = null;
    changePhase("report");
    recoverComparisons();
    renderReport();
    keepLooks(index);
    coach.show(run, entries, delivery, isNewPractice);
    el("my-questions").value=companyNotes;
    el("question-note").textContent=companyNotes;
    session.save();
    el("report-title").focus();
    if (room.dataset.dialogue) reviewDiscussion(generation);
  }

  async function reviewDiscussion(version) {
    const batch = ++reviewNumber;
    reviewing = batch;
    const status = el("review-status");
    el("download").disabled = true;
    status.textContent = "Robin is checking your answers on this computer.";
    for (const [number, entry] of entries.entries()) {
      if (entry.skipped || entry.note) continue;
      if (version !== generation || phase !== "report" || batch !== reviewing) return;
      try {
        const answers = [entry.answer, entry.reply || "", entry.extra?.answer || ""];
        const sample = (work?.index === number || isWorkPhase(number)) && work?.value ? {solution:work.value, reply:work.reply || ""} : undefined;
        const response = await media.post(room.dataset.dialogue, {plan:room.dataset.plan, index:number, review:true, answers, work:sample});
        if (sample) answers.push(sample.solution, sample.reply);
        const {note} = await response.json();
        if (version !== generation || phase !== "report" || batch !== reviewing) return;
        if (entries[number] === entry && note && answers.some(answer => answer.includes(note.quote))) {
          entry.note = note;
          renderReport();
          session.save();
        }
      } catch { break; }
    }
    if (version !== generation || phase !== "report" || batch !== reviewing) return;
    reviewing = 0;
    renderReport();
    status.textContent = entries.some(e => !e.skipped && !e.note) ?
      "Some answers have no AI note with a checked quote. You can read their answer guides below." : "";
  }

  function nextTip(entry) {
    const latest = entry.retries.findLast(attempt => attempt.comparison)?.comparison ?? entry.comparison;
    const note = entry.note?.note || "";
    const nextStep = note.includes(" Try ") ? note.slice(note.lastIndexOf(" Try ") + 1) : "";
    return latest?.work[0]?.label || nextStep || entry.tip;
  }

  function renderReport() {
    if (phasesOn) renderPhaseScores();
    const answered = entries.filter(entry => !entry.skipped);
    el("answered-count").max = questions.length || 1;
    el("answered-count").value = answered.length;
    el("repeat").hidden = !answered.length;
    media.closeCamera();
    el("coverage").textContent = answered.length + " of " + questions.length + " job questions answered. " +
      (answered.length ? "Your confirmed words are below." : "There are no confirmed answers yet.");
    const area = el("entries");
    area.replaceChildren();
    const priorities = el("priorities");
    const editingReply = work && replyEditors.get(work)?.field === document.activeElement;
    priorities.replaceChildren();
    if (pendingWords || answerParts.length) {
      const pending = element("details", "");
      pending.append(element("summary", "Last words sent · still unchecked"),
        element("p", [...answerParts, pendingWords].filter(Boolean).join(" ")));
      priorities.append(pending);
    }
    if (answered.length) {
      priorities.append(element("h3", "What to practise next"));
      const list = element("ul", "");
      for (const tip of [...new Set(answered.map(nextTip))].slice(0, 2)) list.append(element("li", tip));
      priorities.append(list);
    }
    const unanswered = questions.filter((question, i) => !entries[i] || entries[i].skipped);
    if (unanswered.length) {
      const remaining = element("details", "");
      remaining.append(element("summary", "Questions left to practise (" + unanswered.length + ")"));
      const list = element("ul", "");
      for (const question of unanswered) list.append(element("li", question.text));
      remaining.append(list);
      priorities.append(remaining);
    }
    for (const entry of entries) {
      const card = element("article", "", "review-turn");
      card.append(element("h3", entry.question.text));
      if (entry.question.skill) card.append(element("small", "Skill · " + entry.question.skill));
      if (Number.isInteger(entry.at)) card.append(element("small", "Answered at " + Math.floor(entry.at/60000) + ":" + String(Math.floor(entry.at/1000)%60).padStart(2,"0")));
      if (entry.skipped) {
        card.append(element("p", "Skipped. No answer to review."));
        area.append(card);
        continue;
      }
      const credit = element("div", "");
      showCredit(credit, entry.question);
      card.append(credit, element("small", "Your confirmed answer"), element("blockquote", entry.answer));
      if (entry.note) card.append(element("small", entry.note.source || "Robin’s feedback · local AI"), element("p", entry.note.note),
        element("blockquote", entry.note.quote));
      for (const item of entry.strengths || []) {
        if (item.quote && entry.answer.includes(item.quote)) card.append(element("strong",item.label),element("blockquote",item.quote));
      }
      if (entry.quote) card.append(element("small", "Detail used for the follow-up"), element("blockquote", entry.quote));
      if (entry.tip && entry.tip !== entry.follow && entry.tip !== entry.question.guide) card.append(element("small", "Tip after your first answer"), element("p", entry.tip));
      if (entry.question.guide) {
        card.append(element("small", entry.question.guide_url ? "Answer guide" : "One way to answer"), element("p", entry.question.guide));
        if (entry.question.guide_url) {
          const guide = element("a", "Read the answer source");
          guide.href = entry.question.guide_url;
          guide.target = "_blank";
          guide.rel = "noopener noreferrer";
          card.append(guide);
        }
      }
      if (!entry.question.guide) card.append(element("p","There is no checked answer guide for this reported question."));
      if (entry.priorTurn) {
        const prior=element("details","");
        prior.append(element("summary","Before your correction"),element("blockquote",entry.priorTurn.answer));
        if (entry.priorTurn.reply) prior.append(element("p",entry.priorTurn.follow),element("blockquote",entry.priorTurn.reply));
        card.append(prior);
      }
      if (entry.transfer) card.append(element("h4","Fresh question"),element("p",entry.transfer.question),element("blockquote",entry.transfer.answer));
      if (entry.transfer?.comparison) showComparison(card,entry.transfer.comparison,"Same skill in a new question");
      if (entry.follow) {
        card.append(element("p", entry.follow), element("small", entry.followOrigin));
        card.append(entry.reply ? element("blockquote", entry.reply) : element("p", "Follow-up was not answered."));
      }
      if (entry.extra) {
        card.append(element("p", entry.extra.prompt), element("small", entry.extra.origin),
          element("blockquote", entry.extra.answer || "This follow-up is still open."));
      }
      if (entry.closingTip && entry.closingTip !== entry.question.guide && entry.closingTip !== entry.tip) card.append(element("small","Answer guide"),element("p",entry.closingTip));
      const number = entries.indexOf(entry);
      if (baseline[number]) {
        card.append(element("small", "Last practice"), element("blockquote", baseline[number]));
        pairView(card, entry, number, baseline[number], entry.answer, "Compared with your last practice");
      }
      entry.retries.forEach((attempt, i) => {
        card.append(element("small", "Try " + (i + 2) + " · after feedback"), element("blockquote", attempt.answer));
        const previous = i ? entry.retries[i - 1].answer : entry.answer;
        pairView(card, attempt, number, previous, attempt.answer, "Try " + (i + 1) + " → try " + (i + 2));
      });
      const retry = element("button", "Try this answer again", "light");
      retry.addEventListener("click", () => {
        retryEntry = entry;
        ask("retry", entry.question.text, "Try again after feedback", entry.question);
        notice(nextTip(entry));
      });
      const fix=element("button","Correct these words","light");
      fix.onclick=()=>editAnswer(number);
      const fresh=element("button","Try a fresh question","light");
      fresh.onclick=()=>{
        retryEntry=entry;
        ask("transfer",freshPrompts[number],
          "Fresh question · same skill",{origin:"App wrote this for practice"});
      };
      card.append(fix,retry);
      if (freshPrompts[number]) card.append(fresh);
      area.append(card);
    }
    const discussion = exchanges.filter(row => row.kind === "explain" || row.kind === "extra");
    if (discussion.length) {
      const notes = element("details", "");
      notes.append(element("summary", "Questions and discussion during practice"));
      for (const row of discussion) {
        notes.append(element("p", "Question " + (row.index + 1) + " · You: " + row.you),
          element("p", "Robin: " + row.robin + " · " + row.origin));
      }
      priorities.append(notes);
    }
    if (work) {
      const task=element("article","","review-turn");
      task.append(element("h3","Work sample"),element("small","Question "+(work.index+1)+" · "+work.origin),
        element("p",work.prompt),element("pre",work.value || "No solution submitted."));
      if (work.check) task.append(element("p",work.check));
      if (work.hints) task.append(element("p","Hints used: " + work.hints[0] + " of " + work.hints[1]));
      for (const step of work.steps || []) task.append(element("small","While you worked"),element("p",step.question),element("blockquote",step.reply));
      for (const old of work.earlierReplies || []) {
        task.append(element("small","Earlier question"),element("p",old.question),element("blockquote",old.reply));
      }
      if (work.follow) {
        task.append(element("p",work.follow));
        if (work.reply) task.append(element("blockquote",work.reply));
        if (replyEditors.get(work)?.question !== work.follow) {
          const field = element("textarea","");
          field.setAttribute("aria-label","Work sample reply");
          field.maxLength=2000;
          field.value=work.reply || "";
          replyEditors.set(work,{field,question:work.follow});
        }
        const {field} = replyEditors.get(work);
        const save=element("button","Save work reply","light");
        save.onclick=()=>saveWorkReply(field.value);
        task.append(field,save);
      }
      const reopen=element("button",work.draft!==undefined ? "Open my private draft" : "Open my work sample","light");
      reopen.onclick=()=>pad.show(reopen);
      task.append(reopen);
      priorities.append(task);
      if (editingReply) replyEditors.get(work)?.field.focus({preventScroll:true});
    }
    el("download").disabled = Boolean(reviewing) || entries.some(entry => pending.has(entry) || pending.has(entry.transfer) || entry.retries?.some(attempt => pending.has(attempt)));
  }

  async function compareAnswers(number, before, after, variant) {
    const response = await media.post(room.dataset.compare, {plan: room.dataset.plan, index: number, before, after, variant});
    return response.json();
  }

  function pairView(card, record, number, before, after, title) {
    if (record.comparison) return showComparison(card, record.comparison, title);
    card.append(element("h4", title), element("p", record.compareError ? "The comparison was unavailable. Both answers are here." : "Checking the two answers…"));
    if (record.compareError) {
      const button = element("button", "Check these answers again", "light");
      button.addEventListener("click", () => { checkPair(record, number, before, after); renderReport(); });
      card.append(button);
    }
  }

  let compareQueue = Promise.resolve();
  function checkPair(record, number, before, after) {
    if (!before || record.comparison || pending.has(record)) return;
    const entry = entries[number];
    record.compareError = false;
    const variant = record===entry.transfer ? "fresh" : "same";
    // One comparison at a time. They share the local model with Robin's replies.
    // In live AI practice a comparison waits for the report, so it never holds the model during the interview.
    const allowed = () => phase === "report" || !room.dataset.dialogue;
    const work = compareQueue.then(() => allowed() ? compareAnswers(number, before, after, variant) : null).then(result => {
      if (result) record.comparison = result;
    }).catch(() => { record.compareError = true; }).finally(() => {
      pending.delete(record);
      if (entries[number] !== entry) return;
      session.save();
      if (phase === "report") renderReport();
    });
    pending.set(record, work);
    compareQueue = work;
  }

  function recoverComparisons() {
    entries.forEach((entry, number) => {
      if (entry.skipped) return;
      if (entry.transfer && !entry.transfer.compareError) checkPair(entry.transfer,number,entry.answer,entry.transfer.answer);
      if (!entry.compareError) checkPair(entry, number, baseline[number], entry.answer);
      entry.retries.forEach((attempt, i) => {
        if (!attempt.compareError) checkPair(attempt, number, i ? entry.retries[i - 1].answer : entry.answer, attempt.answer);
      });
    });
  }

  function shortHistory(text, lookup) {
    if (lookup && text.length > 370) {
      let best = "", bestScore = 0;
      for (const sentence of text.match(/[^.!?]+[.!?]?/g) || []) {
        if (sentence.length > 370) continue;
        const words = new Set(sentence.toLowerCase().match(/[a-z]{3,}/g) || []);
        const score = lookup.filter(word => words.has(word)).length;
        if (score > bestScore) { best = sentence.trim(); bestScore = score; }
      }
      if (best) return best;
    }
    return text.length <= 370 ? text : text.slice(0, 175) + " … " + text.slice(-190);
  }

  function interviewHistory(answer) {
    const recent = exchanges.slice(-4);
    const common = new Set(["what","which","would","could","should","that","earlier","before","about","with","have","said","say","mention","mentioned","did","the","how","was","for","and","give","final","you","remember","please"]);
    const recall = /\b(?:did i (?:say|mention|call)|what i (?:said|mentioned)|remember (?:my|what i))\b/i.exec(answer);
    const topicWords = text => (text.toLowerCase().match(/[a-z]{3,}/g) || []).filter(word => !common.has(word));
    let first = answer, second = "";
    if (recall) {
      first = answer.slice(recall.index + recall[0].length);
      second = answer.slice(0, recall.index);
      const topicMarker = /\b(?:about|regarding|as for|on the subject of)\s+/gi;
      const occasion = /\b(?:in|during) (?:the|this|our) (?:interview|call|conversation)\b/gi;
      const part = [first, second].find(text => text.search(topicMarker) >= 0);
      if (part) {
        const marker = [...part.matchAll(topicMarker)].at(-1);
        first = part.slice(marker.index + marker[0].length).split(/[,?!;]/, 1)[0];
        second = "";
      } else if (/^(?:before|after|when|while) (?:i|we)\b/i.test(second.trim())) {
        second = "";
      }
      first = first.replace(occasion, "");
      second = second.replace(occasion, "");
    }
    const terms = topicWords(first), fallback = topicWords(second);
    const older = exchanges.slice(0, -4).filter(row => row.kind !== "explain").map((row, order) => {
      const words = new Set((row.you + (recall ? "" : " " + (row.prompt || ""))).toLowerCase().match(/[a-z]{3,}/g));
      return {row, order, score:terms.filter(word => words.has(word)).length, backup:fallback.filter(word => words.has(word)).length};
    });
    const relevant = older.filter(x => x.score || x.backup).sort((a,b) => b.score - a.score || b.backup - a.backup || b.order - a.order)
      .slice(0,2).sort((a,b) => a.order - b.order).map(x => x.row);
    return [...relevant, ...recent].map(row => {
      const words = new Set(row.you.toLowerCase().match(/[a-z]{3,}/g) || []);
      const lookup = terms.some(term => words.has(term)) ? terms : fallback;
      return {you:shortHistory(row.you, recall ? lookup : null), robin:shortHistory(row.prompt || row.robin)};
    });
  }

  function currentQuestion() {
    return phase === "follow" ? (entries[index].extra?.prompt || entries[index].follow) : questions[index].text;
  }

  function showOpenQuestion() {
    const anchor = el("open-question");
    anchor.textContent = "Still on this question: " + currentQuestion();
    anchor.hidden = false;
  }

  let lastPrefixAt = 0;
  function preloadWords(words) {
    if (!room.dataset.dialogue || !call.handsFree || waiting || paused || !["main","follow"].includes(phase)) return;
    if (words && (words.length > 4000 || performance.now() - lastPrefixAt < 9000)) return;
    lastPrefixAt = performance.now();
    media.post(room.dataset.dialogue, {index, phase, plan:room.dataset.plan, background, answer:words, prompt:currentQuestion(),
      history:interviewHistory(words), preload:true}).catch(() => {});
  }
  room.addEventListener("practice-word-prefix", event => preloadWords(event.detail));

  function timeForProbe() {
    if (room.dataset.paced !== "1" || !session.minutes || index + 1 >= questions.length) return true;
    const ends = questionEnds(questions, session.minutes * 60000, phasesOn);
    const share = ends[index] - (ends[index - 1] || 0);
    return session.time() + Math.min(45000, share / 3) < ends[index];
  }

  function submittedWork() {
    if (work?.value) return {solution:work.value, reply:work.reply || "", check:work.check || ""};
  }

  let previewTurn;
  room.addEventListener("voice-preview", ({detail:{preview, text}}) => {
    if (!["hello","main","follow"].includes(phase) || paused || waiting || !call.handsFree || text.length > 4000) return;
    text = [el("room-answer").value.trim(), text].filter(Boolean).join(" ");
    const request = dialogueRequest(text, preview.at);
    request.spoken = true;
    request.preview = true;
    const reply = media.post(room.dataset.dialogue, request, false, preview.controller.signal)
      .then(response => response.json()).catch(() => null);
    previewTurn = {preview, text, reply, version:generation, work:JSON.stringify(request.work)};
    reply.then(turn => {
      if (!turn?.say || turn.move === "advance" || (turn.move === "probe" && !timeForProbe()) || preview.controller.signal.aborted ||
          previewTurn?.preview !== preview || paused || media.recording?.preview !== preview) return;
      const request = lineRequest(spokenPrompt(turn.say, terms), turn.person);
      if (request.soundOnly) media.prepare(request, "probe", "audio/wav"); else media.prepare(request, "probe");
    });
  });

  function dialogueRequest(answer, lastVoiceAt) {
    const askedPrompt = phase === "hello" ? prompt : currentQuestion();
    const request = {index, phase, plan:room.dataset.plan, background, answer, prompt:askedPrompt,
      history:interviewHistory(answer), spoken:spokenDraft};
    if (phase !== "hello" && prompt !== askedPrompt) request.lastLine = prompt;
    if (entries[index]?.extra) request.extra = true;
    request.work = submittedWork();
    if (Number.isFinite(lastVoiceAt) && room.dataset.fastTurns === "1") {
      request.waitMs = RoomMedia.writerTimeLeft(lastVoiceAt, performance.now());
    }
    return request;
  }

  async function converse(answer, lastVoiceAt) {
    const version = generation;
    const askedPrompt = phase === "hello" ? prompt : currentQuestion();
    const stage = el("progress").textContent;
    const cached = previewTurn;
    previewTurn = null;
    waiting = true;
    pendingWords = answer;
    media.stopVoice();
    controls();
    session.save();
    notice("Robin is listening to what you said…");
    let turn;
    try {
      if (cached && cached.version === version && cached.text === answer && cached.work === JSON.stringify(submittedWork()) &&
          cached.preview.at === lastVoiceAt && !cached.preview.controller.signal.aborted) {
        turn = await cached.reply;
      }
      if (!turn) {
        const response = await media.post(room.dataset.dialogue, dialogueRequest(answer, lastVoiceAt));
        turn = await response.json();
      }
      if (!turn.origin || !["advance","probe","explain"].includes(turn.move)) throw new Error("No reply");
    } catch {
      if (version === generation) {
        waiting = false;
        if (call.handsFree && !call.muted) call.setMuted(true);
        controls();
        notice("Robin could not answer. Your words are still here. You can send them again.");
      }
      return;
    }
    await media.openMic?.untilQuiet();
    if (version !== generation) return;
    pendingWords = "";
    beforeReply = {phase, index, work, words:answer, exchanges:[...exchanges], answerParts:[...answerParts],
      phaseStarts:[...phaseStarts], entries:entries.map(entry => ({...entry, extra:entry.extra && {...entry.extra}}))};
    media.robinHeardAt = 0;
    if (phase === "hello") {
      if (turn.move === "advance") return firstQuestion();
      exchanges.push({index, phase, kind:"explain", prompt:askedPrompt, you:answer, robin:turn.say, origin:turn.origin});
      ask("hello", turn.say, stage, {origin:turn.origin});
      return;
    }
    // Keep the remaining time for unanswered questions. Still answer requests for help.
    if (turn.move === "probe" && !timeForProbe()) {
      turn = {...turn, move:"advance", say:"", origin:"Interview plan"};
    }
    const entry = entries[index];
    const extra = phase === "follow" && turn.move === "probe" && !entry.extra;
    const row = {index, phase, kind:turn.move, prompt:askedPrompt, you:answer, robin:turn.say, origin:turn.origin};
    exchanges.push(row);
    if (turn.move === "explain") {
      for (const part of turn.answerParts || []) if (part && answer.includes(part)) answerParts.push(part);
      ask(phase, turn.say, stage, {origin:turn.origin, person:turn.person});
      showOpenQuestion();
      return;
    }
    if (turn.move === "advance" && typeof turn.answerBeforeRequest === "string" && answer.startsWith(turn.answerBeforeRequest)) {
      answer = turn.answerBeforeRequest;
      if (!answer && !answerParts.length) {
        if (phase === "main") entries.push({question:questions[index], skipped:true});
        index++;
        row.robin = questions[index]?.text || "";
        row.origin = questions[index]?.origin || "";
        return askNextOrFinish(turn.say);
      }
    }
    const combined = [...answerParts, answer].join(" ");
    // Longer, separate utterances stay verbatim in the discussion and the answer box keeps its normal limit.
    if (combined.length <= el("room-answer").maxLength) answer = combined;
    answerParts = [];
    if (phase === "main") {
      const main = {question:questions[index], answer, at:session.time(), retries:[], follow:turn.say,
        followOrigin:turn.origin, tip:turn.tip || turn.say};
      entries.push(main);
      if (turn.move === "advance") {
        main.follow = "";
        main.tip = questions[index].guide || "Review your answer and the evidence you gave.";
        index++;
        row.robin = questions[index]?.text || "";
        row.origin = questions[index]?.origin || "";
        askNextOrFinish(turn.say);
      } else {
        ask("follow", main.follow, "Follow-up to question " + (index + 1), {origin:turn.origin});
      }
      return;
    }
    if (extra) {
      row.kind = "extra";
      entry.extra = {prompt:turn.say, answer:"", origin:turn.origin};
      entry.reply = answer;
      ask("follow", turn.say, stage, {origin:turn.origin});
      return;
    }
    if (entry.extra && turn.move === "probe" && turn.origin.startsWith("Answer guide")) entry.closingTip = turn.say;
    if (entry.extra) entry.extra.answer = answer;
    else entry.reply = answer;
    index++;
    row.kind = "advance";
    row.robin = questions[index]?.text || "";
    row.origin = questions[index]?.origin || "";
    // A second correction from the answer guide stays in the report. Robin does not ask it and walk on.
    askNextOrFinish(turn.move === "advance" ? turn.say : "");
  }

  async function submit(lastVoiceAt) {
    if (waiting || micState !== "off") return;
    const answer = el("room-answer").value.trim();
    // Typed words in this box belong to the interview question. The work panel has its own box.
    const isSpoken = call.handsFree ? !call.muted : spokenDraft;
    if (answer && shared.open && isSpoken && ["main","follow"].includes(phase)) {
      el("room-answer").value = "";
      spokenDraft = false;
      return shared.answer(answer);
    }
    if (!answer) {
      notice("Type a few words or use the microphone first.");
      el("room-answer").focus();
      return;
    }
    if (phase === "hello" && !room.dataset.dialogue) return firstQuestion();
    if (phase === "transfer") {
      const entry=retryEntry;
      entry.transfer={question:prompt,answer};
      checkPair(entry.transfer,entries.indexOf(entry),entry.answer,answer);
      return report();
    }
    if (phase === "retry") {
      const entry = retryEntry;
      const number = entries.indexOf(entry);
      const previous = entry.retries.at(-1)?.answer || entry.answer;
      const attempt = {answer};
      entry.retries.push(attempt);
      checkPair(attempt, number, previous, answer);
      report();
      el("entries").children[number]?.scrollIntoView({block: "center"});
      return;
    }
    if (room.dataset.dialogue && ["hello","main","follow"].includes(phase)) return converse(answer, lastVoiceAt);
    if (phase === "follow") {
      entries[entries.length - 1].reply = answer;
      index++;
      return index < questions.length ? mainQuestion() : report();
    }
    if (phase !== "main") return;
    media.stopVoice();
    const entry = {question: questions[index], answer, at:session.time(), retries: [],
      follow: "Which part of that example would you like to explain?", followOrigin: "App wrote this · prepared follow-up",
      tip: "Pick one detail from your answer and explain why it mattered."};
    entries.push(entry);
    session.save();
    const id = generation;
    waiting = true;
    el("fix-turn").hidden=false;
    controls();
    notice("Robin is reading your answer on this computer…");
    checkPair(entry, index, baseline[index], answer);
    let coaching;
    try {
      const request = {plan:room.dataset.plan, index, answer, background};
      if (room.dataset.fastTurns === "1" && Number.isFinite(lastVoiceAt)) {
        // Leave time to fetch the voice and play the first word once the question is chosen.
        request.coachWaitMs = Math.max(0, Math.min(750, Math.floor(lastVoiceAt + 2150 - performance.now())));
      }
      const response = await media.post(room.dataset.feedback, request);
      coaching = await response.json();
    } catch {
      coaching = {mode: "Prepared coaching prompt", follow: "Which part of that example would you like to explain?",
        tip: entry.tip};
    }
    if (id !== generation) return;
    Object.assign(entry, coaching);
    entry.followOrigin = entry.mode === "Local AI" ? "App wrote this · Local AI chose it" : "App wrote this · prepared follow-up";
    ask("follow", entry.follow, "Follow-up to question " + (index + 1), {origin: entry.followOrigin});
    if (entry.quote) el("credit").append(element("small", "From your answer: “" + entry.quote + "”"));
  }

  function editAnswer(number) {
    const entry=entries[number];
    if (!entry || entry.skipped) return;
    if (call.handsFree) cancelInput();
    fixing={number,entry};
    el("correction").value=entry.answer;
    el("correct-dialog").showModal();
    el("correction").focus();
  }
  el("fix-turn").onclick=()=>editAnswer(index);
  el("cancel-fix").onclick=()=>el("correct-dialog").close();
  el("apply-fix").onclick=async () => {
    const answer=el("correction").value.trim();
    if (!answer || !fixing) return;
    const {number,entry}=fixing;
    el("correct-dialog").close();
    if(entries[number]!==entry || entry.answer===answer) return;
    const replacement={...entry,answer,quote:"",strengths:[],reply:"",note:undefined,extra:entry.extra,tip:"Give one detail you can check.",
      follow:"What detail would you like to explain?",followOrigin:"App wrote this · prepared follow-up",
      transfer:entry.transfer ? {question:entry.transfer.question,answer:entry.transfer.answer} : undefined,
      retries:entry.retries.map(a=>({answer:a.answer})),comparison:undefined,compareError:false,
      priorTurn:{answer:entry.answer,follow:entry.follow,reply:entry.reply || ""}};
    entries[number]=replacement;
    if (room.dataset.dialogue && entry.reply) {
      replacement.reply = entry.reply;
      replacement.follow = entry.follow;
      replacement.followOrigin = entry.followOrigin;
    }
    if (room.dataset.dialogue) {
      exchanges = exchanges.filter(row => row.index !== number || row.kind === "explain" || row.phase === "follow");
      exchanges.push({index:number, phase:"main", kind:"probe", prompt:entry.question.text, you:answer,
        robin:replacement.follow, origin:replacement.followOrigin});
    }
    if (phase!=="report") {ask("follow",replacement.extra?.prompt || replacement.follow,"Follow-up to question "+(number+1),{origin:replacement.extra?.origin || replacement.followOrigin});}
    else { renderReport(); if (room.dataset.dialogue) reviewDiscussion(generation); }
    recoverComparisons();session.save();
    const version=generation;
    try {
      const request = {plan:room.dataset.plan, index:number, answer, background};
      let data;
      if (room.dataset.dialogue) {
        const turn = await (await media.post(room.dataset.dialogue, {...request, phase:"main", prompt:entry.question.text})).json();
        data = {follow:turn.say, tip:turn.tip || turn.say, origin:turn.origin};
      } else {
        data = await (await media.post(room.dataset.feedback, request)).json();
      }
      if(entries[number]!==replacement) return;
      // A visible follow-up stays fixed once the candidate can begin answering it.
      Object.assign(replacement,{tip:data.tip, quote:data.quote || "", strengths:data.strengths || []});
      if (phase==="report" && !replacement.reply) {
        replacement.follow=data.follow;
        if (data.origin) replacement.followOrigin=data.origin;
      }
      session.save();
      if(phase==="report") renderReport();
      else if(version===generation) notice("Correction saved. Robin used your new words.");
    } catch {if(entries[number]===replacement) notice("Your new words are kept. Detailed feedback is unavailable.");}
  };

  async function mic() {
    if (micState === "starting") {
      micAttempt++;
      media.cancelMic();
      micState = "off";
      controls();
      notice("Microphone stopped. You can type your answer.");
      return;
    }
    if (waiting || !["off", "on"].includes(micState)) return;
    const id = generation;
    if (micState === "on") {
      const attempt = micAttempt;
      const recording = media.recording;
      let continueListening = false;
      let sendAnswer = false;
      micState = "reading";
      controls();
      notice("Listening to the recording on this computer…");
      try {
        const heard = await media.transcribe();
        if (id !== generation || attempt !== micAttempt) return;
        if (heard?.trim()) spokenDraft = true;
        if (heard?.trim() && ["main","follow"].includes(phase)) {
          delivery.addVoice(index, heard, media.spoke);
          keepLooks(index);
        }
        if (finishingVoice) {
          const limit = el("room-answer").maxLength;
          pendingWords = [unanswered ? el("room-answer").value.trim() : "", heard?.trim()].filter(Boolean).join(" ");
          while (pendingWords.length > limit) {
            const space = pendingWords.lastIndexOf(" ", limit);
            const end = space > 0 ? space : limit;
            answerParts.push(pendingWords.slice(0, end));
            pendingWords = pendingWords.slice(end).trimStart();
          }
          return;
        }
        const lengthNotice = media.putSpokenAnswer(el("room-answer"), heard);
        if (call.handsFree && !call.muted) {
          if (lengthNotice) {
            call.setMuted(true);
            notice(lengthNotice);
            return;
          }
          unanswered ||= Boolean(heard?.trim());
          sendAnswer = unanswered && !goesOn;
          continueListening = !sendAnswer;
          if (sendAnswer) unanswered = false;
          goesOn = false;
        }
        notice(lengthNotice || (heard ? "Check the words. You can also record more before you send." : "No words came through. Try again or type."));
      } catch {
        if (!finishingVoice && id === generation && attempt === micAttempt) {
          if (call.handsFree) call.setMuted(true);
          notice("Speech input is unavailable. You can type your answer.");
        }
      } finally {
        if (id === generation && attempt === micAttempt) {
          micState = "off";
          controls();
          if (finishingVoice) {
            report();
            notice(pendingWords ? "Time is up. Your last words are in the report for you to check." :
              "Time is up. Robin could not hear the last words.");
            return;
          }
          if (sendAnswer) {
            el("last-spoken").textContent = "Robin heard “" + el("room-answer").value + "”";
            el("last-spoken").hidden = false;
            submit(recording?.lastVoiceAt);
          } else if (continueListening) call.listenWhenReady();
          else el("room-answer").focus();
        }
      }
      return;
    }
    micState = "starting";
    goesOn = false;
    const attempt = ++micAttempt;
    controls();
    notice("Allow microphone access in your browser, or cancel to type.");
    // The last answer ends the interview, so Robin cannot take her reply back there.
    media.quickPauses = index + 1 < questions.length ? {sure:1.2, unsure:2.36} : media.pauses;
    try {
      const started = await media.record(() => { if (id === generation && attempt === micAttempt && micState === "on") mic(); },
        call.handsFree, phase !== "hello" || room.dataset.fastTurns !== "1");
      if (!started || id !== generation || attempt !== micAttempt) return;
      micState = "on";
      if (call.handsFree) notice("Listening. Take a quiet pause when you finish.");
      else notice("Listening. Select Done speaking when you finish. Each recording can last 90 seconds.");
    } catch {
      if (id === generation && attempt === micAttempt) {
        micState = "off";
        if (call.handsFree) call.setMuted(true);
        notice("The microphone is unavailable. You can type your answer.");
      }
    } finally {
      if (id === generation && attempt === micAttempt) controls();
    }
  }

  el("start").addEventListener("click", async () => {
    if (el("keep")?.checked && savedState) {
      notice("Open your saved practice, or delete it before saving a new one.");
      return;
    }
    setUpWords();
    if (el("auto-turn")?.checked && room.dataset.fastTurns === "1") {
      el("start").disabled = true;
      notice("Getting Robin’s voice ready…");
      room.dataset.thinking = "1";
      try { await preparingVoice; } finally { room.dataset.thinking = "0"; }
      el("start").disabled = false;
      if (phase !== "setup") return;
    }
    session.saving = Boolean(el("keep")?.checked);
    ownsSave=session.saving;
    session.start(Number(el("duration")?.value || 0));
    room.dispatchEvent(new Event("practice-started"));
    watcher.start();
    el("last-spoken").hidden = true;
    greet();
    room.scrollIntoView({block:"start"});
  });
  function repeatList() {
    exchanges = [];
    answerParts = [];
    pendingWords = "";
    baseline = entries.map(entry => entry.skipped ? "" : entry.retries.at(-1)?.answer || entry.answer);
    entries.length = 0;
    phaseStarts = [];
    run = newRun();
    isNewPractice = true;
    delivery = new DeliveryNotes();
    shared.load(null);
    if (cameraWasOn) watcher.start();
    clearClip();work=null;pad.offer("");companyNotes="";el("my-questions").value="";el("question-note").textContent="";
    index = 0;
    session.start(session.minutes);
    mainQuestion();
  }
  el("repeat").addEventListener("click", repeatList);

  if (room.dataset.save) {
    const changedInLobby = new Set();
    for (const id of ["auto-turn", "long-pauses", "remember-practice"]) {
      el(id)?.addEventListener("change", () => {
        if (phase === "setup") changedInLobby.add(id);
      });
    }
    session.load().then(state => {
      savedState = state;
      el("saved-room").hidden = !state;
      el("repeat-saved").hidden = state?.phase !== "report" || !state.entries.some(row => !row.skipped);
      el("saved-info").textContent = state?.phase === "report" ? "Your last report is saved here." : "Your interview is saved. Your mic stays off when you return.";
    }).catch(() => {
      el("keep").disabled = true;
      notice("Saved practice is unavailable. You can still use this room.");
    }).finally(() => { el("start").disabled = false; });

    function restore(repeat = false) {
      if (!savedState || phase !== "setup") return;
      if (room.dataset.handsfree === "1" && typeof savedState.handsFree === "boolean" && !changedInLobby.has("auto-turn")) {
        el("auto-turn").checked = savedState.handsFree;
      }
      if (el("long-pauses") && typeof savedState.longPauses === "boolean" && !changedInLobby.has("long-pauses")) {
        el("long-pauses").checked = savedState.longPauses;
      }
      call.muted = call.handsFree;
      el("background").value = savedState.background;
      el("terms").value = RoomMedia.withOwnWords(savedState.termsText, el("terms").dataset.ownWords || "",
        el("terms").defaultValue, savedState.ownWordsText ?? null);
      setUpWords();
      baseline = savedState.baseline;
      work=savedState.work || null;
      if(work) {
        pad.offer(work.prompt,work.value,false,work.draft,workCredit(work.origin));
        panel.load(work);
        shared.load(work);
      }
      run = savedState.run || newRun();
      delivery = new DeliveryNotes(savedState.delivery || []);
      startLine = "";
      isNewPractice = savedState.phase !== "report";
      if (el("remember-practice") && typeof savedState.remembers === "boolean" && !changedInLobby.has("remember-practice")) el("remember-practice").checked = savedState.remembers;
      if (isNewPractice) watcher.start();
      companyNotes=savedState.companyNotes || "";el("my-questions").value=companyNotes;el("question-note").textContent=companyNotes;
      el("practice-mode").value=savedState.style || "mock";
      ownsSave=true;
      index = savedState.index;
      savedState.entries.forEach((entry, i) => entries.push({...entry, question: questions[i]}));
      phaseStarts = savedState.phaseStarts || [];
      exchanges = savedState.exchanges || [];
      pendingWords = savedState.pendingWords || "";
      answerParts = savedState.answerParts || [];
      phase = savedState.phase;
      session.saving = true;
      session.start(savedState.minutes, savedState.elapsed);
      if (repeat) repeatList(); else {
        recoverComparisons();
        reopenWithDraft(pendingWords, savedState.spokenDraft);
      }
    }
    el("restore").addEventListener("click", () => restore());
    el("repeat-saved").addEventListener("click", () => restore(true));
    el("forget").addEventListener("click", async () => {
      try {
        await session.write("delete");
        savedState = null;
        el("saved-room").hidden = true;
        notice("Saved practice deleted.");
      } catch { notice("Could not delete. Open the room again and check the saved practice."); }
    });
    el("retry-save").addEventListener("click", async () => {
      el("retry-save").hidden = true;
      saveMessage = "";
      notice("");
      session.saving = true;
      await session.save();
      if (paused && session.saving) el("save-leave").hidden = false;
    });
    el("pause").addEventListener("click", pauseRoom);
    el("resume").addEventListener("click", () => {
      const draft = el("room-answer").value;
      const wasSpoken = spokenDraft;
      const fullAnswers = el("turn").querySelectorAll(".full-voice-answer");
      const keepDraft = phase !== "follow" || el("progress").textContent.startsWith("Follow-up");
      paused = false;
      el("camera").disabled = false;
      session.start(session.minutes, session.elapsed);
      if (cameraWasOn) watcher.start();
      if (keepDraft) {
        reopenWithDraft(draft, wasSpoken);
        el("room-answer").after(...fullAnswers);
      } else openTurn();
    });
  }
  el("skip")?.addEventListener("click", () => {
    if (call.handsFree && !waiting) cancelInput();
    if (waiting || micState !== "off") return;
    answerParts = [];
    pendingWords = "";
    beforeReply = null;
    if (phase === "main") entries.push({question: questions[index], skipped: true});
    if (!["main", "follow"].includes(phase)) return;
    index++;
    askNextOrFinish("Okay. Let's go to the next question.");
  });
  room.addEventListener("interviewer-finished",()=>{
    if (!call.handsFree && el("auto-turn").checked && !paused && !waiting && micState==="off" && ["hello","main","follow","retry","transfer"].includes(phase)
        && !el("correct-dialog").open && el("work-panel").hidden) mic();
  });
  el("correct-dialog").addEventListener("close", () => call.listenWhenReady());
  el("mic").addEventListener("click", () => mic());
  el("room-answer").addEventListener("input", () => { if (!el("room-answer").value.trim()) spokenDraft = false; });
  el("send").addEventListener("click", () => submit());
  el("end").addEventListener("click", report);
  el("download").addEventListener("click", () => {
    const lines = [document.querySelector("main > .company").textContent, el("coverage").textContent,
      [...el("priorities").querySelectorAll(":scope > h3, li, summary, details p")].map(node => node.textContent).join("\n")];
    if (work) {
      lines.push("Work sample",work.prompt,work.value || "No solution submitted.",work.check || "",
        work.hints ? "Hints used: " + work.hints[0] + " of " + work.hints[1] : "");
      for (const step of work.steps || []) lines.push("While you worked",step.question,step.reply);
      for (const old of work.earlierReplies || []) lines.push("Earlier question",old.question,old.reply);
      lines.push(work.follow || "",work.reply || "");
    }
    if (phasesOn) lines.push([...el("phase-scores").querySelectorAll("h3, h4, p, li")].map(node => node.textContent).join("\n"));
    if (!el("coach-report").hidden) lines.push([...el("coach-report").querySelectorAll("h3, li")].map(node => node.textContent).join("\n"));
    if(companyNotes) lines.push("Questions to ask the employer",companyNotes);
    for (const [i, card] of [...el("entries").children].entries()) {
      const copy = card.cloneNode(true);
      copy.querySelectorAll("button").forEach(button => button.remove());
      for (const link of copy.querySelectorAll("a")) link.append(" (" + link.href + ")");
      lines.push(...[...copy.children].map(node => node.textContent));
      if (i + 1 < entries.length) lines.push("");
    }
    const url = URL.createObjectURL(new Blob([lines.join("\n\n")], {type: "text/plain;charset=utf-8"}));
    const link = element("a", "");
    link.href = url;
    link.download = "interview-practice.txt";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  for (const link of document.querySelectorAll(".back, #recap a.button, #save-leave")) {
    link.addEventListener("click", async event => {
      if (link.id === "save-leave") {
        event.preventDefault();
        if (!session.saving) return;
      }
      if (!session.saving || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (!paused && ["hello", "main", "follow"].includes(phase)) pauseRoom();
      await session.save();
      if (session.saving) location.assign(link.href || link.dataset.destination);
    });
  }
  el("replay").addEventListener("click", () => {
    if (call.handsFree) cancelInput(true);
    sayPrompt();
  });
  function stopPrompt() {
    media.stopVoice();
    call.caption(prompt);
    call.listenWhenReady();
  }
  el("stop-voice").addEventListener("click", stopPrompt);
  el("sound").addEventListener("change", () => {
    if (el("sound").checked) prepareNextQuestion(); else media.clearPrepared();
    if (!el("sound").checked) stopPrompt();
  });
  el("my-questions").oninput=()=>{el("posting-answer").textContent="";};
  el("lookup-question").onclick=async () => {
    const question=el("my-questions").value.trim();
    const answer=el("posting-answer");
    if (!question) { el("my-questions").focus();return; }
    try {
      const response=await media.post(room.dataset.posting,{question});
      const result=await response.json();
      if (question!==el("my-questions").value.trim()) return;
      answer.textContent=result.excerpt ? "From your job post: “"+result.excerpt+"”" :
        "I could not find a clear answer in this job post. Keep this question for the employer.";
    } catch { answer.textContent="The lookup failed. You can still read the job details."; }
  };
  el("save-questions").onclick=()=>{
    companyNotes=el("my-questions").value.trim();
    el("question-note").textContent=companyNotes;
    session.save(); notice("Questions added to your report.");
  };
  el("erase-room").onclick=async ()=>{
    if (!confirm("Delete this practice and its saved answers? Your downloaded files stay with you.")) return;
    session.stop();session.saving=false;
    await session.queue;
    await coach.forget(run);
    if (ownsSave && session.revision) {
      try {await session.write("delete");} catch {notice("The saved copy changed. Reopen it before deleting.");return;}
    }
    clearRoom();location.replace(document.querySelector(".back").href);
  };
  call.state(false,true);
  if (room.dataset.dialogue) preparingVoice = media.post(room.dataset.warm, {beforeCall:true}).catch(() => {});
  prepareNextQuestion();
  room.addEventListener("interviewer-video-ready", prepareNextQuestion);
  room.addEventListener("interviewer-finished", prepareNextQuestion);
  el("terms").addEventListener("change", () => { if (phase === "setup") prepareNextQuestion(); });
  if(room.dataset.tools==="0") el("device-check").hidden=true;
  function clearRoom() {
    clearDeadline();
    media.clearPrepared();
    clearClip();el("keep-clip").checked=false;
    session.stop();
    session.saving = false;
    baseline = [];
    exchanges = [];
    answerParts = [];
    pendingWords = "";
    paused = false;
    saveMessage = "";
    el("camera").disabled = false;
    if (el("keep")) el("keep").checked = false;
    changePhase("setup");
    media.closeCamera();
    entries.length = 0;
    index = 0;
    retryEntry = null;
    shared.load(null);
    work=null;companyNotes="";fixing=null;ownsSave=false;pad.offer("");
    terms = [];
    prompt = "";
    background = "";
    el("background").value = "";
    el("terms").value = el("terms").defaultValue;
    el("room-answer").value = reopenedDraft?.words || "";
    el("turn").querySelectorAll(".full-voice-answer").forEach(node => node.remove());
    el("last-spoken").textContent = "";
    el("last-spoken").hidden = true;
    for (const id of ["entries", "priorities", "coverage", "credit", "prompt", "word-buttons"]) el(id).replaceChildren();
  }
  window.addEventListener("pagehide", clearRoom);
  window.addEventListener("pageshow", event => {
    if (event.persisted) location.reload();
  });
})();
