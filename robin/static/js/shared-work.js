"use strict";

// You and Robin work on one exercise together. She watches your steps, asks about the last one, and can add a small part.
class SharedWork {
  static PAUSE_MS = 7000;
  static BETWEEN_QUESTIONS_MS = 40000;
  static MOST_QUESTIONS = 6;
  static MOST_STEPS = 12;
  static GO_ON = ["Okay. Go on, I am watching.", "Got it. Please go on.", "Thanks. Go on with your work."];

  // hooks: isFree() - nobody speaks now. say(text) - Robin says it. changed() - save the work. answered(question, reply).
  constructor(room, media, pad, hooks) {
    Object.assign(this, {room, media, pad, hooks, seen:"", open:"", asked:[], lastAsked:-Infinity});
    this.el = id => document.getElementById(id);
    if (!room.dataset.workStep) return;
    this.el("shared-work").hidden = false;
    pad.input.addEventListener("input", () => this.waitForPause());
    this.el("robin-part").onclick = () => this.addPart();
    this.el("step-send").onclick = () => this.sendTyped();
    this.el("step-later").onclick = () => this.close();
    room.addEventListener("work-close", () => this.close());
  }

  load(work) {
    this.work = work;
    this.asked = work?.asked || this.steps.map(step => step.question);
    this.close();
    this.seen = this.pad.input.value;
  }

  get steps() { return this.work?.steps || []; }

  get canAsk() {
    return this.work && this.el("step-questions").checked && !this.open && this.asked.length < SharedWork.MOST_QUESTIONS;
  }

  waitForPause(wait = SharedWork.PAUSE_MS) {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.look(), wait);
  }

  request(more) {
    return this.media.post(this.room.dataset.workStep, {plan:this.room.dataset.plan, after:this.pad.input.value,
      language:this.el("work-panel").querySelector("select")?.value, ...more}).then(response => response.json());
  }

  async look() {
    const work = this.work, text = this.pad.input.value;
    if (!this.canAsk || text === this.seen) return;
    const tooSoon = this.lastAsked + SharedWork.BETWEEN_QUESTIONS_MS - performance.now();
    if (tooSoon > 0) return this.waitForPause(tooSoon);
    if (!this.hooks.isFree()) return this.waitForPause(3000);
    const {question} = await this.request({before:this.seen, asked:this.asked}).catch(() => ({}));
    if (work !== this.work || !this.canAsk || text !== this.pad.input.value) return;
    if (!this.hooks.isFree()) return this.waitForPause(3000);
    this.seen = text;
    if (!question) return;
    this.asked.push(question);
    // Saved with the work, so the limit also counts questions that you did not answer.
    work.asked = this.asked;
    this.hooks.changed();
    this.ask(question, "About your last step. " + question.replace(/^“[^”]*”\s*/, ""));
  }

  ask(question, spoken = question) {
    this.open = question;
    this.lastAsked = performance.now();
    this.el("step-question").textContent = "Robin: " + question;
    this.el("step-reply").value = "";
    this.el("step-box").hidden = false;
    this.el("step-box").scrollIntoView?.({block:"nearest"});
    this.hooks.say(spoken);
  }

  // Your answer to the open question, spoken or typed.
  answer(reply) {
    const question = this.open;
    this.work.steps = [...this.steps, {question, reply:reply.slice(0, 2000)}].slice(-SharedWork.MOST_STEPS);
    this.close();
    this.hooks.changed();
    this.hooks.answered(question, reply, SharedWork.GO_ON[this.steps.length % SharedWork.GO_ON.length]);
  }

  sendTyped() {
    const reply = this.el("step-reply").value.trim();
    if (reply && this.open) this.answer(reply);
  }

  close() {
    this.open = "";
    clearTimeout(this.timer);
    if (this.el("step-box")) this.el("step-box").hidden = true;
  }

  async addPart() {
    const work = this.work, before = this.pad.input.value;
    if (!work || !this.hooks.isFree()) return;
    if (this.open) {
      this.el("work-status").textContent = "First answer Robin's question, or press Not now.";
      return;
    }
    this.el("robin-part").disabled = true;
    try {
      const part = await this.request({add:true});
      if (work !== this.work || before !== this.pad.input.value) return;
      if (!part.text) return this.hooks.say(part.say);
      this.pad.input.value = part.text;
      this.pad.input.dispatchEvent(new Event("input", {bubbles:true}));
      clearTimeout(this.timer);
      this.seen = part.text;
      this.ask(part.say);
    } catch { this.el("work-status").textContent = "Robin could not add a part. Try again."; }
    finally { this.el("robin-part").disabled = false; }
  }
}
