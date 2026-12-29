"use strict";

// The part of the report about you: how you spoke, and what changed since your earlier practice.
class CoachReport {
  constructor(room, media) {
    Object.assign(this, {room, media});
    this.area = document.getElementById("coach-report");
  }

  get remembers() { return Boolean(this.room.dataset.practised && document.getElementById("remember-practice")?.checked); }

  static answersOf(entry) {
    return [entry.answer, entry.reply, entry.extra?.answer, entry.retries?.at(-1)?.answer].filter(Boolean);
  }

  static rows(entries, delivery) {
    return entries.map((entry, index) => ({index, answers:CoachReport.answersOf(entry), pace:delivery.pace(index)}))
      .filter((row, index) => !entries[index].skipped && row.answers.length);
  }

  list(title, lines) {
    if (!lines.length) return;
    const heading = document.createElement("h3"), list = document.createElement("ul");
    heading.textContent = title;
    list.append(...lines.map(line => {
      const item = document.createElement("li");
      item.textContent = line;
      return item;
    }));
    this.area.append(heading, list);
  }

  draw(delivery, memory) {
    this.area.replaceChildren();
    this.list("How you spoke", delivery.lines());
    this.list("Better than before", memory.better);
    this.list("Still to work on", memory.work);
    this.area.hidden = !this.area.children.length;
  }

  // An old report sends no answers. It only asks what changed, so a forgotten practice stays forgotten.
  async show(run, entries, delivery, isNew) {
    const rows = CoachReport.rows(entries, delivery);
    const shown = this.shown = {};
    this.draw(delivery, this.memory?.run === run ? this.memory : {better:[], work:[]});
    if (!rows.length || !this.remembers) return;
    try {
      const response = await this.media.post(this.room.dataset.practised, {plan:this.room.dataset.plan, run, answers:isNew ? rows : []});
      const memory = {run, ...await response.json()};
      if (shown !== this.shown) return;
      this.memory = memory;
      this.draw(delivery, memory);
    } catch { this.list("Still to work on", ["Robin could not save this practice in the memory."]); }
  }

  async forget(run) {
    if (this.room.dataset.forgetPractice) await this.media.post(this.room.dataset.forgetPractice, {run}).catch(() => {});
  }
}
