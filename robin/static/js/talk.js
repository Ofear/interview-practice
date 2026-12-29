"use strict";

// A free call with Robin. The microphone, voice and face come from RoomMedia and CallControls, as in the interview.
class Talk {
  static REACTIONS = {
    joke: ["Ha!", "Ha, okay."],
    hard: ["Oh.", "Oh, I hear you."],
    question: ["Hmm, let me think.", "Hmm, good question."],
    plain: ["Mm-hm.", "Right.", "Okay."]
  };
  static REACTION_AFTER_MS = 1100;
  static SOUND = "audio/wav";
  static QUIET_AFTER_MS = 25000;
  static MOST_QUIET_TOPICS = 2;
  static MOST_LETTERS_TO_REMEMBER = 40000;

  static reactionKind(words) {
    if (/\b(?:joke|funny|haha|lol|hilarious|kidding)\b/i.test(words)) return "joke";
    if (/\b(?:nervous|sad|tired|scared|afraid|worried|angry|hard|difficult|sick|lost|died|stress(?:ed)?|alone|fired)\b/i.test(words)) return "hard";
    if (/\?\s*$/.test(words) || /^(?:what|why|how|who|when|where|which|can|could|do|does|is|are|should)\b/i.test(words.trim())) return "question";
    return "plain";
  }

  // The newest turns that fit in one request, also when the page closes.
  static newestTurns(turns) {
    let letters = 0;
    let first = turns.length;
    while (first > 0 && turns.length - first < 200 && letters + turns[first - 1].length <= Talk.MOST_LETTERS_TO_REMEMBER) letters += turns[--first].length;
    return turns.slice(first);
  }

  // Cut old rows in blocks of 8. The local model then reads only the new words of most turns.
  static recentStart(count, start) {
    while (count - start > 16) start += 8;
    return start;
  }

  // A quiet room after your last word is sometimes read as "Mm-hmm." or "Yeah."
  static withoutLastSound(words) { return words.replace(/(?<=[.?!])\s+(?:mm-?hmm|mm-hm|uh-huh|hmm|yeah)[.!]?$/i, ""); }

  // The first sentence is ready sooner than the whole reply. The next part is made while she says the one before.
  static speechParts(text) {
    const parts = [];
    let rest = text.trim();
    while (rest) {
      const shortest = parts.length ? 40 : 2;
      const part = new RegExp(`^.{${shortest},}?[.!?](?=\\s)`).exec(rest)?.[0];
      if (!part || (!parts.length && part.length > 141)) break;
      parts.push(part);
      rest = rest.slice(part.length).trim();
    }
    return rest ? [...parts, rest] : parts;
  }

  constructor(room) {
    this.room = room;
    this.el = id => document.getElementById(id);
    this.media = new RoomMedia(room, text => this.notice(text));
    this.call = new CallControls(room, this.media, {
      mic: () => this.toggleMic(), listen: () => this.listen(), end: () => this.end(),
      cancelMic: keepStream => this.media.cancelMic(false, keepStream), youSpeak: speech => this.youSpeak(speech)
    });
    // A wrong guess is cheap here: when you go on, Robin stops and listens.
    this.media.quickPauses = {sure:.7, unsure:1.8};
    this.call.state(false, true);
    this.reset();
    this.bind();
    this.warm();
  }

  reset() {
    this.rows = [];
    this.start = 0;
    this.lesson = null;
    this.finished = [];
    this.outsideLesson = [];
    this.keepNothing = false;
    this.quietCount = 0;
    this.waiting = false;
    this.goesOn = false;
    this.unanswered = "";
    this.beforeTurn = null;
    this.preview = null;
    this.lastReaction = "";
    this.version = (this.version || 0) + 1;
  }

  notice(text) { this.el("notice").textContent = text; }

  bind() {
    this.el("start").onclick = () => this.begin();
    this.el("again").onclick = () => { this.reset(); this.opening = this.loadOpening(); this.begin(); };
    this.el("send").onclick = () => this.sendTyped();
    this.el("mic").onclick = () => this.toggleMic();
    this.el("stop-voice").onclick = () => this.interrupt();
    this.el("talk-text").onkeydown = event => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); this.sendTyped(); }
    };
    this.el("talk-job")?.addEventListener("change", event => event.target.form.submit());
    this.el("sound").addEventListener("change", () => {
      if (this.el("sound").checked) return;
      this.media.clearPrepared();
      if (this.active) this.goOnInWriting();
    });
    this.room.addEventListener("interviewer-finished", () => this.prepareReactions());
    this.el("remember").onchange = () => { this.opening = this.loadOpening(); };
    this.el("lesson-list").onclick = event => {
      const name = event.target.dataset?.lesson;
      if (name) this.askForLesson(event.target.textContent);
    };
    this.el("memory-list").onclick = event => { if (event.target.dataset?.forget !== undefined) this.forget(event.target.closest("li")); };
    this.el("forget-all").onclick = () => this.forgetAll();
    this.room.addEventListener("voice-preview", ({detail}) => this.prepareReply(detail.preview, this.wholeTurn(Talk.withoutLastSound(detail.text))));
    this.quietTimer = setInterval(() => this.checkQuiet(), 1000);
    window.addEventListener("pagehide", () => {
      if (this.active) {
        this.keepAskedQuestions(true);
        this.saveMemory(true);
      }
      this.media.cancelMic();
    });
  }

  ask(name, body, signal) {
    return this.media.post(this.room.dataset[name],
      {...body, job:this.room.dataset.job, remember:this.el("remember").checked}, false, signal);
  }

  async post(name, body, signal) {
    const response = await this.ask(name, body, signal);
    return response.status === 204 ? null : response.json();
  }

  // Robin's reply comes in two steps: her first sentence, then the whole turn.
  // You can take a spoken turn back, so a newer turn may stop its reply (preview).
  askRobin(words, spoken, controller = new AbortController()) {
    let tellFirst;
    const first = new Promise(resolve => { tellFirst = resolve; });
    const turn = this.readReply(words, spoken, controller.signal, tellFirst).catch(() => null);
    turn.then(() => tellFirst(""));
    first.then(text => { if (text && !controller.signal.aborted) this.media.prepare({text}, "prepared", Talk.SOUND); });
    return {first, turn, controller};
  }

  async readReply(words, spoken, signal, tellFirst) {
    const response = await this.ask("dialogue", {...this.request(words), spoken, early:true, preview:spoken}, signal);
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let text = "";
    while (true) {
      const {value, done} = await reader.read();
      if (done) throw new Error("No whole reply");
      const lines = (text + value).split("\n");
      text = lines.pop();
      for (const line of lines.map(row => JSON.parse(row))) {
        if (line.first) tellFirst(line.first);
        else return line.turn;
      }
    }
  }

  warm() {
    this.media.post(this.room.dataset.warm, {beforeCall:true}).catch(() => {});
    this.opening = this.post("talkWarm", {}).catch(() => {}).then(() => this.loadOpening());
    this.reactions = new Map();
  }

  loadOpening() { return this.post("opening", {}).catch(() => null); }

  async begin() {
    const version = this.version;
    this.el("start").disabled = true;
    this.notice("Robin is joining…");
    // Without sound the talk still works in writing.
    await this.media.unlock().catch(() => {});
    const turn = this.requested ? null : await this.opening;
    if (version !== this.version) return;
    this.el("start").disabled = false;
    this.active = true;
    this.el("mic").hidden = this.call.handsFree;
    this.el("setup").hidden = this.el("after").hidden = true;
    this.el("talk").hidden = false;
    this.el("talk-log").replaceChildren();
    this.call.state(true);
    this.notice("");
    if (this.requested) {
      const words = this.requested;
      this.requested = null;
      return this.send(words);
    }
    const first = turn || {say:"Hi, it's Robin. What's on your mind?", origin:"", lesson:null};
    if (first.askedAbout) this.post("asked", {id:first.askedAbout}).catch(() => {});
    this.say(first, "");
  }

  askForLesson(title) {
    const words = "Teach me about " + title + ".";
    if (this.active && this.waiting) return this.notice("Robin is still thinking. Pick the lesson again in a moment.");
    if (this.active) return this.send(words);
    this.requested = words;
    const joining = this.el("start").disabled;
    if (joining) return;
    if (!this.el("after").hidden) this.reset();
    this.begin();
  }

  request(words) {
    return {text:words, lesson:this.lesson, history:this.rows.slice(this.start),
      earlier:this.rows.slice(0, this.start).map(row => row.you.slice(0, 300)).filter(Boolean).slice(-80)};
  }

  // Robin can think while you pause. If you go on speaking, this reply is thrown away.
  prepareReply(preview, words) {
    if (!this.active || this.waiting || !this.call.handsFree || words.length > 4000) return;
    const reply = this.askRobin(words, true, preview.controller);
    this.preview = {preview, words, reply};
    reply.turn.then(turn => {
      if (turn?.say && !preview.controller.signal.aborted && this.preview?.preview === preview) this.prepareSpeech(turn.say);
    });
  }

  // One after the other, after her first words, so they do not slow down the real speech.
  async prepareReactions() {
    if (this.reactionsAsked || !this.el("sound").checked) return;
    this.reactionsAsked = true;
    for (const line of Object.values(Talk.REACTIONS).flat()) {
      const sound = this.media.makeTurn({text:line}, Talk.SOUND);
      await sound.first.then(() => this.reactions.set(line, sound), () => {});
    }
  }

  // Two parts can be ready at the same time. Only the last part gets a face video, so the others start fast.
  preparePart(parts, place) {
    if (place >= parts.length) return;
    const isLast = place === parts.length - 1;
    const withVideo = isLast && this.media.canShowVideo();
    this.media.prepare({text:parts[place]}, place % 2 ? "probe" : "prepared", withVideo ? undefined : Talk.SOUND);
  }

  prepareSpeech(text) {
    const parts = Talk.speechParts(text);
    this.preparePart(parts, 0);
    this.preparePart(parts, 1);
  }

  // Ends when Robin said the whole part. After an interruption it never ends, and nothing follows.
  sayPart(part, saidBefore = "") {
    this.saidBefore = saidBefore;
    return new Promise(resolve => {
      this.endPart = resolve;
      this.media.speak(part, {text:part}, false, () => {
        this.saidBefore = saidBefore + part + " ";
        resolve();
      });
    });
  }

  sayFirst(first) {
    this.media.robinHeardAt = 0;
    this.isTalking = true;
    this.call.caption(first);
    return this.sayPart(first);
  }

  async speak(text, alreadySaying) {
    const parts = Talk.speechParts(text);
    const sendId = this.sendId;
    this.isTalking = true;
    if (!alreadySaying) {
      this.prepareSpeech(text);
      this.media.robinHeardAt = 0;
    } else this.preparePart(parts, 1);
    for (let place = 0; place < parts.length; place++) {
      if (place) await this.media.openMic?.untilQuiet();
      if (sendId !== this.sendId || !this.active) return;
      const saidBefore = parts.slice(0, place).map(part => part + " ").join("");
      const saying = place === 0 && alreadySaying ? alreadySaying : this.sayPart(parts[place], saidBefore);
      this.preparePart(parts, place + 1);
      await saying;
      if (sendId !== this.sendId || !this.active) return;
    }
    this.isTalking = false;
    this.room.dispatchEvent(new Event("interviewer-finished"));
  }

  // Words that Robin did not answer yet, because you went on speaking.
  wholeTurn(words) { return [this.unanswered, words].filter(Boolean).join(" ").slice(0, 4000); }

  // You speak while Robin thinks or speaks.
  youSpeak(speech) {
    if (this.media.transcribing) {
      this.goesOn = true;
      return;
    }
    const isSameTurn = this.beforeTurn && OpenMic.isTurnGoingOn(speech, this.media.robinHeardAt);
    if (isSameTurn || (this.waiting && !this.isTalking)) this.takeTurnBack();
    else this.cutLine();
    this.stopTalking();
    this.listen();
  }

  // The next parts of her line must not follow.
  stopTalking() {
    this.isTalking = false;
    this.sendId = (this.sendId || 0) + 1;
    this.media.stopVoice();
    this.endReaction?.();
  }

  // Your turn was not over. Robin forgets her reply and waits for the rest of your words.
  takeTurnBack() {
    const {words, rowsOnPage, ...before} = this.beforeTurn;
    this.replyRequest?.abort();
    Object.assign(this, before);
    this.waiting = false;
    this.beforeTurn = null;
    this.unanswered = words;
    const log = this.el("talk-log");
    while (log.children.length > rowsOnPage) log.lastElementChild.remove();
  }

  // Robin remembers only the part of her line that you heard.
  cutLine() {
    if (!this.isTalking) return;
    const said = (this.saidBefore + this.media.wordsSaid()).trim() + " …";
    // Her first sentence can start before the whole reply is there.
    if (this.waiting) {
      this.waiting = false;
      this.replyRequest?.abort();
      this.rows.push({you:this.beforeTurn.words.slice(0, 1200), robin:said});
      return this.show("Robin", said);
    }
    this.rows[this.rows.length - 1] = {...this.rows.at(-1), robin:said};
    const line = this.el("talk-log").lastElementChild?.querySelector("p");
    if (line) line.textContent = said;
  }

  preparedReply(words, lastVoiceAt) {
    const ready = this.preview;
    this.preview = null;
    return ready && ready.words === words && ready.preview.at === lastVoiceAt && !ready.preview.controller.signal.aborted ? ready.reply : null;
  }

  async listen() {
    if (!this.active || this.waiting || this.media.recording || this.media.transcribing) return;
    this.listeningSince = performance.now();
    this.goesOn = false;
    try {
      await this.media.record(() => this.finishSpeaking(), this.call.handsFree);
    } catch {
      this.notice("The microphone is unavailable. You can type to Robin.");
      if (this.call.handsFree) this.call.setMuted(true);
    }
  }

  toggleMic() {
    if (this.media.recording) return this.finishSpeaking();
    return this.listen();
  }

  async finishSpeaking() {
    const version = this.version;
    const lastVoiceAt = this.media.recording?.lastVoiceAt;
    let words = "";
    try {
      words = Talk.withoutLastSound(await this.media.transcribe());
    } catch {
      if (version === this.version && this.active && !this.waiting) this.notice("I could not read that. Say it again, or type it.");
    }
    if (version !== this.version || !this.active) return;
    words = this.wholeTurn(words);
    this.unanswered = "";
    if (words && !this.goesOn) return this.send(words, true, lastVoiceAt);
    this.goesOn = false;
    this.unanswered = words;
    this.call.listenWhenReady();
  }

  sendTyped() {
    const box = this.el("talk-text");
    const typed = box.value.trim();
    // An empty Send ends a spoken turn, for example when a TV hides the silence.
    if (!typed && this.active && this.media.recording?.started) return this.finishSpeaking();
    if (!typed || this.waiting || !this.active) return;
    box.value = "";
    const words = this.wholeTurn(typed);
    this.unanswered = "";
    this.send(words);
  }

  // Without sound every part of her line ends at once. You can still read all of it.
  goOnInWriting() {
    this.media.stopVoice();
    this.endReaction?.();
    this.endPart?.();
  }

  interrupt() {
    // A short reaction can stop alone. Her reply still comes.
    if (this.waiting && !this.isTalking) {
      this.media.stopVoice();
      return this.endReaction?.();
    }
    this.cutLine();
    this.stopTalking();
    this.call.listenWhenReady();
  }

  async send(words, spoken = false, lastVoiceAt) {
    if (this.waiting) return;
    this.cutLine();
    this.isTalking = false;
    const version = this.version;
    const sendId = this.sendId = (this.sendId || 0) + 1;
    const isOld = () => version !== this.version || sendId !== this.sendId || !this.active;
    this.waiting = true;
    this.quietCount = 0;
    this.media.stopVoice();
    this.media.cancelMic(false, true);
    this.beforeTurn = {words, rowsOnPage:this.el("talk-log").children.length, lesson:this.lesson, start:this.start,
      rows:[...this.rows], finished:[...this.finished], outsideLesson:[...this.outsideLesson]};
    this.show("You", words);
    if (!this.lesson) this.outsideLesson.push(words);
    const reply = this.preparedReply(words, lastVoiceAt) || this.askRobin(words, spoken);
    this.replyRequest = reply.controller;
    await this.reactWhileWaiting(reply.first, words);
    const first = await reply.first;
    await this.media.openMic?.untilQuiet();
    if (isOld()) return;
    const alreadySaying = first && this.el("sound").checked ? this.sayFirst(first) : null;
    let answer = await reply.turn;
    if (isOld()) return;
    answer ||= await this.askRobin(words, spoken).turn;
    if (isOld()) return;
    this.waiting = false;
    if (!answer) {
      this.el("talk-text").value ||= words;
      this.notice("Robin could not answer. Your words are in the box. You can send them again.");
      this.call.listenWhenReady();
      return;
    }
    this.notice("");
    this.say(answer, words, answer.say.startsWith(first) && alreadySaying);
  }

  // A short sound such as "Mm-hm", only when the reply is not ready and the sound is.
  async reactWhileWaiting(reply, words) {
    const slow = Symbol("slow");
    const first = await Promise.race([reply, new Promise(resolve => setTimeout(resolve, Talk.REACTION_AFTER_MS, slow))]);
    if (first !== slow || !this.active || !this.waiting || !this.el("sound").checked) return;
    const lines = Talk.REACTIONS[Talk.reactionKind(words)].filter(line => line !== this.lastReaction && this.reactions.has(line));
    if (!lines.length) return;
    this.lastReaction = lines[Math.floor(Math.random() * lines.length)];
    this.media.reaction = this.reactions.get(this.lastReaction);
    await new Promise(resolve => {
      const limit = setTimeout(resolve, 3000);
      this.endReaction = () => { clearTimeout(limit); resolve(); };
      this.media.speak(this.lastReaction, {text:this.lastReaction}, false, this.endReaction);
    });
  }

  say(turn, words, alreadySaying) {
    if (turn.forget && this.lesson) this.outsideLesson.push(words);
    if (turn.forget === "all") this.keepNothing = true;
    this.lesson = turn.lesson;
    if (turn.finished) this.finished.push(turn.finished);
    this.rows.push({you:words.slice(0, 1200), robin:turn.say});
    this.start = Talk.recentStart(this.rows.length, this.start);
    this.show("Robin", turn.say, turn);
    this.showLessonPlace();
    this.call.caption(turn.say);
    this.speak(turn.say, alreadySaying);
  }

  showLessonPlace() {
    const place = this.el("lesson-place");
    const title = this.lesson && document.querySelector(`[data-lesson="${this.lesson.id}"]`)?.textContent;
    place.hidden = !title;
    place.textContent = title ? `Lesson: ${title} · step ${this.lesson.step + 1} · say “next” or “stop”` : "";
  }

  show(who, text, turn = {}) {
    const row = document.createElement("div");
    row.className = who === "You" ? "talk-you" : "talk-robin";
    const name = document.createElement("strong");
    name.textContent = who;
    const line = document.createElement("p");
    line.textContent = text;
    row.append(name, line);
    if (turn.source) {
      const link = document.createElement("a");
      link.href = turn.source;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = "Checked notes · read source ↗";
      const small = document.createElement("small");
      small.append(link);
      row.append(small);
    }
    const log = this.el("talk-log");
    log.append(row);
    log.scrollTop = log.scrollHeight;
  }

  nobodySpeaks() {
    const recording = this.media.recording;
    return Boolean(recording) && !recording.started && !recording.finishing && !this.media.speaking && !this.media.transcribing && !this.waiting;
  }

  async checkQuiet() {
    // With the microphone button the page cannot tell if you are speaking, so Robin stays quiet too.
    if (!this.active || !this.call.handsFree || this.call.muted || !this.nobodySpeaks()) return;
    if (document.hidden || this.el("talk-text").value || this.quietCount >= Talk.MOST_QUIET_TOPICS) return;
    if (performance.now() - this.listeningSince < Talk.QUIET_AFTER_MS) return;
    const version = this.version;
    const rowsBefore = this.rows.length;
    this.quietCount++;
    this.listeningSince = performance.now();
    const {history, lesson} = this.request("");
    const turn = await this.post("quiet", {history, lesson}).catch(() => null);
    // You started to speak while she was thinking, so she lets you talk.
    if (!turn || version !== this.version || !this.active || this.rows.length !== rowsBefore || !this.nobodySpeaks()) return;
    this.media.cancelMic(false, true);
    this.beforeTurn = null;
    this.say(turn, "");
  }

  // "They asked me how I test my code" becomes a question for your next round.
  async keepAskedQuestions(leaving = false) {
    const url = this.room.dataset.told, said = Talk.newestTurns(this.rows.map(row => row.you).filter(Boolean));
    if (!url || !said.length || this.keepNothing || !this.el("remember").checked) return 0;
    const request = fetch(url, {method:"POST", keepalive:leaving, body:JSON.stringify({said}),
      headers:{"Content-Type":"application/json", "X-Room-Token":this.room.dataset.token}});
    return request.then(response => response.json()).then(result => result.added || 0).catch(() => 0);
  }

  saveMemory(leaving = false) {
    if (this.keepNothing || !this.el("remember").checked || (!this.outsideLesson.length && !this.finished.length)) return Promise.resolve(null);
    const body = JSON.stringify({said:Talk.newestTurns(this.outsideLesson), lessons:[...new Set(this.finished)]});
    this.outsideLesson = [];
    this.finished = [];
    return fetch(this.room.dataset.remember, {method:"POST", keepalive:leaving, body,
      headers:{"Content-Type":"application/json", "X-Room-Token":this.room.dataset.token}})
      .then(response => response.ok ? response.json() : {failed:true}).catch(() => ({failed:true}));
  }

  async end() {
    if (!this.active) return;
    this.active = false;
    this.version++;
    const version = this.version;
    this.stopTalking();
    this.media.clearPrepared();
    this.media.cancelMic();
    this.media.closeCamera();
    this.call.state(false);
    this.el("talk").hidden = true;
    this.el("after").hidden = false;
    this.el("after-text").textContent = "Robin is thinking about what to remember…";
    this.el("after-title").focus();
    const [asked, saved] = await Promise.all([this.keepAskedQuestions(), this.saveMemory()]);
    if (saved?.memory) this.showMemory(saved.memory);
    if (version !== this.version) return;
    const added = saved?.added || 0;
    this.el("after-text").textContent = saved?.failed ? "Robin could not save what to remember from this talk." : added > 0 ? `Robin will remember ${added} new ${added === 1 ? "thing" : "things"}. You can read or delete them below.`
      : "Robin has nothing new to remember from this talk.";
    if (asked) this.el("after-text").textContent += ` ${asked} ${asked === 1 ? "question" : "questions"} from your interview ${asked === 1 ? "is" : "are"} on the job page, under “After your interview”.`;
  }

  showMemory(rows) {
    this.el("memory-list").replaceChildren(...rows.map(row => {
      const item = document.createElement("li");
      item.dataset.id = row.id;
      const said = document.createElement("span");
      said.textContent = (row.kind === "lesson" ? "Lesson: " : "") + row.said;
      const when = document.createElement("small");
      when.textContent = row.when;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "text-action";
      button.dataset.forget = "";
      button.textContent = "Forget";
      item.append(said, " ", when, " ", button);
      return item;
    }));
    this.el("memory-count").textContent = rows.length;
  }

  async forget(item) {
    try {
      await this.post("forget", {id:Number(item.dataset.id)});
      item.remove();
      this.el("memory-count").textContent = this.el("memory-list").children.length;
      if (!this.active) this.opening = this.loadOpening();
    } catch { this.notice("Robin could not forget this. Try again."); }
  }

  async forgetAll() {
    if (!this.el("memory-list").children.length || !confirm("Delete everything Robin remembers? This cannot be undone.")) return;
    try {
      await this.post("forget", {all:true});
      this.showMemory([]);
      if (!this.active) this.opening = this.loadOpening();
    } catch { this.notice("Robin could not forget this. Try again."); }
  }
}

if (typeof document !== "undefined" && document.getElementById("talk-log")) {
  window.talk = new Talk(document.getElementById("room"));
}
