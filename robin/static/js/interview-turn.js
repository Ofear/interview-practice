"use strict";

// A prepared turn belongs to this tab. Audio and video use the same voice recording.
class InterviewTurn {
  constructor(key, request) {
    this.key = key;
    this.controller = new AbortController();
    this.first = request(this.controller.signal).then(response => this.read(response));
    // A speculative request may finish or fail before the applicant needs this turn.
    this.first.catch(() => {});
  }

  async read(response) {
    const size = Number(response.headers.get("X-Robin-Audio-Bytes"));
    if (!size) {
      const blob = await response.blob();
      if (blob.type.startsWith("video/")) this.clip = blob;
      return blob;
    }
    if (!Number.isSafeInteger(size) || size < 44 || size > 16_000_000) throw new Error("Invalid voice length");
    const reader = response.body.getReader();
    const chunks = [];
    let remaining = size;
    while (remaining) {
      const {value, done} = await reader.read();
      if (done) throw new Error("Incomplete voice");
      const length = Math.min(remaining, value.length);
      chunks.push(value.subarray(0, length));
      remaining -= length;
      if (!remaining) {
        this.videoReady = this.readVideo(reader, value.subarray(length))
          .then(clip => { this.clip = clip; return clip; }, () => null);
      }
    }
    return new Blob(chunks, {type:"audio/wav"});
  }

  async readVideo(reader, first) {
    const chunks = [first];
    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      chunks.push(value);
    }
    const clip = new Blob(chunks, {type:"video/webm"});
    return clip.size ? clip : null;
  }
}
