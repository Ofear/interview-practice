"use strict";

// Only confirmed turns cross a reload. Recording and answer drafts stay in this tab.
class PracticeSession {
  constructor(room, snapshot, onTime, onError) {
    this.url = room.dataset.save;
    this.token = room.dataset.token;
    this.snapshot = snapshot;
    this.onTime = onTime;
    this.onError = onError;
    this.queue = Promise.resolve();
    this.minutes = 0;
    this.elapsed = 0;
    this.since = null;
    this.saving = false;
    this.revision = null;
    this.createKey = null;
    this.lastWrite = 0;
    this.saveNumber = 0;
  }

  time() {
    return Math.min(86400000, Math.round(this.elapsed + (this.since === null ? 0 : performance.now() - this.since)));
  }

  start(minutes, elapsed = 0) {
    this.minutes = minutes;
    this.elapsed = elapsed;
    this.since = performance.now();
    clearInterval(this.ticker);
    this.lastWrite = this.time();
    this.ticker = setInterval(() => {
      if (this.since === null) return;
      this.draw();
      if (this.minutes && this.time() >= this.minutes * 60000) {
        this.stop();
        this.onTime();
      } else if (this.saving && this.time() - this.lastWrite >= 10000) {
        this.save();
      }
    }, 250);
    this.draw();
  }

  draw() {
    const timer = document.getElementById("room-clock");
    if (!timer) return;
    const seconds = Math.max(0, Math.ceil((this.minutes * 60000 - this.time()) / 1000));
    timer.textContent = this.minutes ? Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0") + " left" : "";
    const focusTimer = document.getElementById("focus-clock");
    if (focusTimer) focusTimer.textContent = timer.textContent;
  }

  stop() {
    this.elapsed = this.time();
    this.since = null;
    clearInterval(this.ticker);
    this.draw();
  }

  async load() {
    const response = await fetch(this.url);
    if (!response.ok) throw new Error("read");
    this.createKey = response.headers.get("X-Create-Key");
    const record = await response.json();
    this.revision = record.revision;
    return record.state;
  }

  async write(action, state) {
    const payload = JSON.stringify({action, revision: this.revision, createKey: this.createKey, writeId: crypto.randomUUID().replaceAll("-", ""), state});
    const options = {method: "POST", headers: {"Content-Type": "application/json", "X-Room-Token": this.token},
      keepalive: new Blob([payload]).size < 48000, body: payload};
    let response;
    try { response = await fetch(this.url, options); }
    catch { response = await fetch(this.url, options); }
    if (!response.ok) throw new Error(response.status === 409 ? "conflict" : "save");
    this.createKey = response.headers.get("X-Create-Key");
    this.revision = (await response.json()).revision;
  }

  save() {
    if (!this.saving) return this.queue;
    const state = this.snapshot();
    const number = ++this.saveNumber;
    this.lastWrite = this.time();
    const status = document.getElementById("save-status");
    if (status) status.textContent = "Saving…";
    this.queue = this.queue.then(async () => {
      if (this.saving) {
        await this.write(this.revision ? "update" : "create", state);
        if (status && number === this.saveNumber) status.textContent = "Saved on this computer";
      }
    }).catch(error => {
      this.saving = false;
      if (status) status.textContent = "Latest changes are in this tab only";
      this.onError(error.message === "conflict" ? "The saved room changed in another tab. This copy now stays in this tab." :
        "Your latest work could not be saved. Keep this tab open. You can try saving again.", error.message !== "conflict");
    });
    return this.queue;
  }
}
