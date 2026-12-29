"use strict";

// Where you look while you answer. It works only when you switch it on. Each small picture goes to this computer's own
// reader, comes back as a direction, and is thrown away.
class LookWatcher {
  static EVERY_MS = 600;
  static FEWEST_PICTURES = 12;
  static MOST_TURN = 12; // degrees from your usual direction
  static WIDTH = 320;

  constructor(room, media, isAnswering) {
    Object.assign(this, {room, media, isAnswering, looks:[], usual:[]});
    this.box = document.getElementById("watch-look");
    setInterval(() => this.look(), LookWatcher.EVERY_MS);
  }

  get isOn() { return Boolean(this.room.dataset.look && this.box?.checked); }

  // You agreed in the lobby, so the call opens the camera.
  start() {
    if (this.isOn && !this.media.cameraStream) this.media.toggleCamera();
  }

  picture() {
    const video = document.getElementById("camera-view");
    if (!this.media.cameraStream || !video.videoWidth) return null;
    this.canvas ??= document.createElement("canvas");
    this.canvas.width = LookWatcher.WIDTH;
    this.canvas.height = Math.round(LookWatcher.WIDTH * video.videoHeight / video.videoWidth);
    this.canvas.getContext("2d").drawImage(video, 0, 0, this.canvas.width, this.canvas.height);
    return new Promise(resolve => this.canvas.toBlob(resolve, "image/jpeg", .8));
  }

  async look() {
    if (this.busy || !this.isOn || !this.isAnswering()) return;
    this.busy = true;
    try {
      const picture = await this.picture();
      if (!picture) return;
      const response = await this.media.post(this.room.dataset.look, picture, true);
      this.looks.push(await response.json());
    } catch {
      // Without the reader the interview goes on. The report then has no line about your eyes.
    } finally { this.busy = false; }
  }

  // The looks since the last call, as numbers.
  take() {
    const looks = this.looks;
    this.looks = [];
    this.usual.push(...looks.filter(look => look.side !== undefined));
    return LookWatcher.judge(looks, this.usual);
  }

  static middle(values) { return [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)]; }

  // Your usual direction is the screen. A camera can stand above it or next to it.
  static judge(looks, usual = looks) {
    const known = usual.filter(look => look.side !== undefined);
    if (!looks.length || !known.length) return null;
    const side = LookWatcher.middle(known.map(look => look.side)), down = LookWatcher.middle(known.map(look => look.down));
    let away = 0, inARow = 0, longest = 0;
    for (const look of looks) {
      if (look.closed) continue;
      const isAway = !look.face || Math.abs(look.side - side) > LookWatcher.MOST_TURN || Math.abs(look.down - down) > LookWatcher.MOST_TURN;
      inARow = isAway ? inARow + 1 : 0;
      away += isAway;
      longest = Math.max(longest, inARow);
    }
    return {pictures:looks.length, away, longestAway:Math.round(longest * LookWatcher.EVERY_MS / 100) / 10};
  }
}
