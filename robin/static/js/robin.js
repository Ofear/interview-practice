"use strict";

class RobinPortrait {
  constructor(room) {
    this.canvas = room.querySelector(".human-robin canvas");
    this.robotMouth = room.querySelector("#mouth");
    if (!this.canvas) return;
    this.context = this.canvas.getContext("2d", {alpha:false});
    this.film = document.createElement("video");
    this.film.muted = this.film.loop = this.film.playsInline = true;
    this.film.src = this.canvas.dataset.film;
    this.natural = this.canvas.dataset.naturalMotion === "1";
    this.still = new Image();
    this.still.src = new URL(this.natural ? "speech.webp" : "still.webp", this.film.src).href;
    this.motion = matchMedia("(prefers-reduced-motion: reduce)");
    this.visible = false;
    this.rest();
    this.draw = () => {
      if (!this.film.paused) {
        this.paint(this.film);
        this.schedule();
      }
    };
    const sync = () => {
      if (this.visible && !document.hidden && !this.motion.matches) {
        this.film.play().catch(() => this.paintStill());
      } else {
        this.film.pause();
        if (this.motion.matches) this.strength = 0;
        this.paintStill();
      }
    };
    this.sync = sync;
    this.film.onplaying = () => this.schedule();
    this.film.onerror = () => this.paintStill();
    this.still.onload = () => { if (this.film.paused) this.paintStill(); };
    this.motion.addEventListener("change", sync);
    document.addEventListener("visibilitychange", sync);
    new IntersectionObserver(entries => { this.visible = entries[0].isIntersecting; sync(); }).observe(this.canvas.parentElement);
    window.addEventListener("pagehide", () => this.film.pause());
  }
  // Another person speaks in a group interview.
  changeFilm(film) {
    if (!this.canvas || this.canvas.dataset.film === film) return;
    this.canvas.dataset.film = film;
    this.film.src = film;
    this.still.src = new URL(this.natural ? "speech.webp" : "still.webp", this.film.src).href;
    this.rest();
    this.sync();
  }
  schedule() {
    if (this.film.requestVideoFrameCallback) {
      this.film.cancelVideoFrameCallback(this.frame || 0);
      this.frame = this.film.requestVideoFrameCallback(this.draw);
    } else {
      cancelAnimationFrame(this.frame);
      this.frame = requestAnimationFrame(this.draw);
    }
  }
  paintStill() {
    if (this.still?.naturalWidth) this.paint(this.still);
  }
  paintCurrent() {
    if (this.film && !this.film.paused && this.film.readyState >= 2) this.paint(this.film);
    else this.paintStill();
  }
  paint(source) {
    const ctx = this.context;
    if (!ctx) return;
    ctx.globalAlpha = 1;
    ctx.drawImage(source, 0, 0, 960, 576, 0, 0, 960, 576);
    if (this.natural && this.strength > .005) {
      this.paintSpeech(source);
    } else if (!this.natural && this.strength > .01) {
      ctx.globalAlpha = this.strength;
      if ((source.videoHeight || source.naturalHeight) === 704)
        ctx.drawImage(source, this.pose * 192, 576, 192, 128, 384, 240, 192, 128);
      else
        ctx.drawImage(source, this.pose * 256, 576, 256, 208, 368, 240, 256, 208);
      ctx.globalAlpha = 1;
    }
    this.canvas.hidden = false;
  }
  paintSpeech(source) {
    const ctx = this.context;
    const opening = Math.min(4, this.strength * 4);
    const lower = Math.floor(opening);
    const fraction = opening - lower;
    let painted = lower === 0 ? 1 - fraction : 0;
    for (let level = Math.max(1, lower); level <= Math.min(4, lower + 1); level++) {
      const part = level === lower ? 1 - fraction : fraction;
      for (let pose = 0; pose < this.weights.length; pose++) {
        const weight = this.weights[pose] * part;
        if (weight < .001) continue;
        painted += weight;
        // Normalize each layer so the final image has these exact weights.
        ctx.globalAlpha = weight / painted;
        const y = 576 + (level - 1) * 208;
        if (pose === 3) {
          ctx.drawImage(source, 0, y, 32, 208, 368, 240, 32, 208);
          ctx.drawImage(source, 768, y, 192, 208, 400, 240, 192, 208);
          ctx.drawImage(source, 224, y, 32, 208, 592, 240, 32, 208);
        } else {
          ctx.drawImage(source, pose * 256, y, 256, 208, 368, 240, 256, 208);
        }
      }
    }
    ctx.globalAlpha = 1;
  }
  rest() {
    this.weights = [1, 0, 0, 0];
    this.quietSince = null;
    this.lastSoundTime = null;
    this.wasClosed = false;
    this.strength = 0;
    this.pose = 0;
    if (this.robotMouth) this.robotMouth.style.transform = "";
    this.paintCurrent();
  }
  static readCues(buffer, natural = false) {
    const data = new DataView(buffer);
    let cues = [];
    let hasJaw = false;
    let vowelStart = false;
    let closedEnd = false;
    for (let p = 12; p+8 <= data.byteLength;) {
      const size = data.getUint32(p+4, true);
      if (p+8+size > data.byteLength) break;
      const tag = data.getUint32(p);
      if (tag === 0x7262636c && size === 1) closedEnd = data.getUint8(p+8) === 1; // rbcl
      if (tag === 0x72626f70 && size === 1) vowelStart = data.getUint8(p+8) === 1; // rbop
      if (tag === 0x72627673 && !hasJaw && size % 5 === 0) { // rbvs
        cues = [];
        for (let i=p+8; i<p+8+size; i+=5) cues.push({at:data.getUint32(i,true), shape:data.getUint8(i+4)});
        if (!natural) break;
      }
      if (natural && tag === 0x72626d33 && size && size % 7 === 0) { // rbm3
        cues = [];
        for (let i=p+8; i<p+8+size; i+=7)
          cues.push({at:data.getUint32(i,true), shape:data.getUint8(i+4), jaw:data.getUint8(i+5)/100, teeth:data.getUint8(i+6)/100});
        break;
      }
      if (natural && tag === 0x72626d32 && size % 6 === 0) { // rbm2
        cues = [];
        for (let i=p+8; i<p+8+size; i+=6)
          cues.push({at:data.getUint32(i,true), shape:data.getUint8(i+4), jaw:data.getUint8(i+5) / 100});
        hasJaw = true;
      }
      p += 8 + size + size%2;
    }
    if (closedEnd && cues.at(-1)?.shape === 3) cues.at(-1).closedEnd = true;
    if (vowelStart) {
      const first = cues.find(cue => cue.shape !== 3);
      if (first) first.opensOnVowel = true;
    }
    return cues;
  }
  static lipContacts(cues) {
    const adjusted = [];
    let openStart = 0;
    let release = 0;
    for (let i = 0; i < cues.length; i++) {
      const cue = cues[i], next = cues[i+1];
      let at = cue.at;
      if (cue.shape === 3 && i && cues[i-1].shape !== 3 && next && next.shape !== 3) {
        const duration = next.at - at;
        if (duration > 0 && duration <= 120) {
          at = Math.max(openStart + Math.min(25, (at - openStart) / 2), at - 26);
          while (adjusted.length && adjusted[adjusted.length-1].at >= at) adjusted.pop();
          const nextEnd = cues[i+2]?.at ?? next.at + 100;
          release = next.at + Math.min(22, (nextEnd - next.at) / 3);
        }
      } else if (cue.shape !== 3) {
        at = Math.max(at, release);
        if (cue.opensOnVowel && i && at - cues[i-1].at >= 180 && cue.jaw !== undefined) {
          adjusted.push({...cue, at:at-80, jaw:cue.jaw*.55});
          at -= 35;
        }
        if (!i || cues[i-1].shape === 3) openStart = at;
      }
      adjusted.push({...cue, at, contact: cue.shape === 3 && at < cue.at, covered: cue.shape === 0 && release > 0 && at === release});
    }
    return adjusted;
  }
  talk(peak, spectrum, hz, timedShape, paintNow = false, sound = {}) {
    if (this.robotMouth) {
      this.robotMouth.style.transform = "scaleY(" + (1 + Math.min(3, peak / 10)) + ")";
      return;
    }
    if (!this.canvas) return;
    if (timedShape === undefined) {
      // Earlier voice files have only audio. Two frequency bands approximate their vowel shape.
      const loudest = (from, to) => {
        let best = Math.ceil(from / hz);
        for (let i = best + 1; i <= Math.floor(to / hz); i++) {
          if (spectrum[i] > spectrum[best]) best = i;
        }
        return best * hz;
      };
      const low = loudest(280, 900), high = loudest(950, 2700);
      this.pose = high > 1650 && low < 650 ? 2 : low < 530 && high < 1500 ? 1 : 0;
    } else {
      this.pose = timedShape === 3 ? 0 : timedShape;
    }
    if (this.natural) {
      this.moveJaw(timedShape, sound);
    } else {
      const opening = timedShape === 3 ? 0 : Math.min(1, Math.max(0, (peak-2)/42));
      this.strength += (opening - this.strength) * .65;
    }
    if (paintNow) this.paintCurrent();
    else if (this.film.paused) this.paintStill();
  }
  moveJaw(timedShape, sound) {
    const elapsed = sound.elapsed;
    const dt = this.lastSoundTime === null ? 16 : Math.max(0, elapsed - this.lastSoundTime);
    this.lastSoundTime = elapsed;
    const energy = Math.min(1, Math.max(0, (sound.rms - .7) / 9));
    // The wide pose uncovers the upper teeth. Quiet s/f sounds still need this pose.
    let target = sound.jaw ?? .66;
    if (timedShape === 2) target = Math.min(1, .12 + .40 * (sound.teeth ?? .96) + .50 * target);
    if (timedShape === 0 && sound.jaw !== undefined) target = .04 + .91 * target;
    if (sound.covered && sound.next?.jaw < target && sound.held >= 0) {
      const duration = sound.held + sound.next.at - elapsed;
      const progress = duration > 0 ? sound.held / duration : 0;
      const t = Math.min(1, Math.max(0, (progress - .24) / .55));
      target += (sound.next.jaw - target) * t * t * (3 - 2*t);
    }
    const drive = sound.jaw === undefined ? Math.sqrt(energy) : .65 + .35 * Math.sqrt(energy);
    if (sound.rms < .35) this.quietSince ??= elapsed;
    else this.quietSince = null;
    if (this.quietSince !== null) {
      const quiet = Math.max(0, elapsed - this.quietSince - 95);
      target *= Math.exp(-quiet / 48);
    }
    const resting = timedShape === 3 && !sound.next && !sound.closedEnd;
    if (sound.next?.contact && timedShape !== 3) {
      const remaining = Math.max(0, Math.min(1, (sound.next.at - elapsed) / 62));
      target *= remaining * remaining * (3 - 2 * remaining);
    }
    const opening = timedShape === 3 ? 0 : target * drive;
    let time = 38;
    if (opening > this.strength) time = 23;
    else if (timedShape === 3) time = resting ? 105 : 13;
    this.strength += (opening - this.strength) * (1 - Math.exp(-dt / time));
    if (timedShape === 3 && !resting && sound.held >= 22) this.strength = 0;
    if (timedShape !== 3) {
      const blend = this.wasClosed ? 1 : 1 - Math.exp(-dt / 29);
      const pose = sound.covered && this.pose === 0 ? 3 : this.pose;
      const next = sound.next;
      const lead = !sound.covered && next && next.shape !== 3 ? .35 * Math.max(0, 1 - (next.at - elapsed) / 44) : 0;
      for (let i = 0; i < this.weights.length; i++)
        this.weights[i] += ((i === pose ? 1-lead : 0) + (i === next?.shape ? lead : 0) - this.weights[i]) * blend;
    }
    this.wasClosed = timedShape === 3 && this.strength === 0;
  }
}
