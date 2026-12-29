"use strict";

// How you speak: speed, long pauses and unsure words. Only numbers are kept, never the sound.
class VoiceMeasure {
  static WINDOW = 320; // 20 ms of 16 kHz sound
  static LONG_PAUSE = 1;

  // One loudness value for each 20 ms.
  static loudness(pcm) {
    const samples = new Int16Array(pcm), levels = [];
    for (let start = 0; start + VoiceMeasure.WINDOW <= samples.length; start += VoiceMeasure.WINDOW) {
      let sum = 0;
      for (let i = start; i < start + VoiceMeasure.WINDOW; i++) sum += samples[i] * samples[i];
      levels.push(Math.sqrt(sum / VoiceMeasure.WINDOW));
    }
    return levels;
  }

  // The time from your first to your last word, without the long pauses, and those pauses.
  static from(levels) {
    const sorted = [...levels].sort((a, b) => a - b);
    const at = share => sorted[Math.floor((sorted.length - 1) * share)] || 0;
    const loud = at(.95), quiet = Math.max(loud * .08, Math.min(at(.1) * 2.5, loud * .4));
    const speech = levels.map(level => level > quiet);
    const first = speech.indexOf(true), last = speech.lastIndexOf(true);
    if (first < 0) return {seconds:0, pauses:0, longest:0};
    let silent = 0, paused = 0, pauses = 0, longest = 0;
    for (let i = first; i <= last; i++) {
      if (!speech[i]) { silent++; continue; }
      const seconds = silent * .02;
      if (seconds >= VoiceMeasure.LONG_PAUSE) {
        pauses++;
        paused += seconds;
        longest = Math.max(longest, seconds);
      }
      silent = 0;
    }
    const round = value => Math.round(value * 10) / 10;
    return {seconds:round((last - first + 1) * .02 - paused), pauses, longest:round(longest)};
  }
}

class DeliveryNotes {
  static UNSURE = /\b(?:maybe|probably|perhaps|i guess|i think|i suppose|kind of|sort of|i(?:['’]m| am) not (?:really )?sure|hopefully)\b/gi;
  static FILLERS = /\b(?:um+|uh+|er+m|you know|basically)\b/gi;

  constructor(rows = []) { this.rows = rows; }

  row(index) {
    return this.rows[index] ??= {seconds:0, words:0, pauses:0, longest:0, unsure:0, fillers:0, pictures:0, away:0, longestAway:0};
  }

  addVoice(index, text, voice) {
    if (!voice?.seconds || !text) return;
    const row = this.row(index);
    row.seconds = Math.round((row.seconds + voice.seconds) * 10) / 10;
    row.pauses += voice.pauses;
    row.longest = Math.max(row.longest, voice.longest);
    row.words += text.split(/\s+/).filter(Boolean).length;
    row.unsure += (text.match(DeliveryNotes.UNSURE) || []).length;
    row.fillers += (text.match(DeliveryNotes.FILLERS) || []).length;
  }

  addLook(index, look) {
    if (!look) return;
    const row = this.row(index);
    row.pictures += look.pictures;
    row.away += look.away;
    row.longestAway = Math.max(row.longestAway, look.longestAway);
  }

  // A short answer gives no fair speed.
  static pace(row) { return row && row.seconds >= 8 && row.words >= 15 ? Math.round(row.words / row.seconds * 60) : null; }

  pace(index) { return DeliveryNotes.pace(this.rows[index]); }

  total() {
    const sum = {seconds:0, words:0, pauses:0, longest:0, unsure:0, fillers:0, pictures:0, away:0, longestAway:0};
    for (const row of this.rows.filter(Boolean)) {
      for (const key of Object.keys(sum)) sum[key] = key.startsWith("longest") ? Math.max(sum[key], row[key]) : sum[key] + row[key];
    }
    return sum;
  }

  static paceTip(pace) {
    if (pace > 175) return " That is fast. Stop for a moment after each main point.";
    if (pace < 100) return " That is slow. Try shorter sentences with one point each.";
    return " That is easy to follow.";
  }

  lines() {
    const all = this.total(), lines = [], pace = DeliveryNotes.pace(all);
    const times = count => count === 1 ? "1 time" : count + " times";
    if (pace) lines.push("Speed: about " + pace + " words per minute." + DeliveryNotes.paceTip(pace));
    if (pace) lines.push(all.pauses ? "Long pauses: " + all.pauses + ". The longest was " + all.longest + " seconds. A pause to think is fine." : "Long pauses: none.");
    if (all.unsure) lines.push("Unsure words, like “maybe” or “I think”: " + times(all.unsure) + ". Say what you know as a fact.");
    if (all.fillers) lines.push("Filling words, like “you know”: " + times(all.fillers) + ".");
    if (all.pictures >= LookWatcher.FEWEST_PICTURES) {
      lines.push("You looked at the screen in " + Math.round(100 * (1 - all.away / all.pictures)) + "% of your speaking time." +
        (all.longestAway ? " Your longest look away was about " + all.longestAway + " seconds." : ""));
    }
    return lines;
  }
}
