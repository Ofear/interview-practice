"use strict";

class RoomMedia {
  constructor(room, notice) {
    this.room = room;
    this.notice = notice;
    this.voiceId = 0;
    this.micId = 0;
    this.cameraId = 0;
    this.moduleFailures = 0;
    this.face = new RobinPortrait(room);
    this.video = room.querySelector(".speaking-robin");
  }

  status(text) { this.room.dispatchEvent(new CustomEvent("media-status", {detail:text})); }

  async post(url, body, binary = false, signal, extraHeaders = {}) {
    const response = await fetch(url, {
      method: "POST", signal,
      headers: {...extraHeaders, "X-Room-Token": this.room.dataset.token,
        "Content-Type": binary ? "application/octet-stream" : "application/json"},
      body: binary ? body : JSON.stringify(body)
    });
    if (!response.ok) throw new Error("Local request failed");
    return response;
  }

  canShowVideo() {
    return this.video && !this.face.motion.matches && this.video.canPlayType('video/webm; codecs="vp9,opus"');
  }

  makeTurn(payload, accept) {
    return new InterviewTurn(JSON.stringify(payload), signal =>
      this.post(this.room.dataset.speak, payload, false, signal, {Accept:accept}));
  }

  prepare(payload) {
    if (this.room.dataset.fastTurns !== "1" || !this.canShowVideo() || !document.getElementById("sound")?.checked) return;
    if (this.prepared?.key === JSON.stringify(payload)) return;
    this.clearPrepared();
    this.prepared = this.makeTurn(payload, "application/vnd.robin.turn");
  }

  clearPrepared() {
    this.prepared?.controller.abort();
    this.prepared = null;
  }

  async unlock() {
    this.audio ??= new AudioContext({latencyHint:0.01});
    if (this.audio.state !== "running") {
      let timer;
      try {
        await Promise.race([this.audio.resume(), new Promise((_, reject) => {
          timer = setTimeout(() => reject(new Error("Audio device did not start")), 5000);
        })]);
      } finally { clearTimeout(timer); }
    }
  }

  stopVoice() {
    this.voiceId++;
    this.speaking = false;
    clearTimeout(this.speechDeadline);
    this.status("Ready");
    this.voiceRequest?.abort();
    this.clearVideo();
    if (this.playing) {
      this.playing.onended = null;
      this.playing.stop();
      this.playing.disconnect();
      this.playing = null;
    }
    this.speechMeter?.disconnect();
    this.speechMeter = null;
    cancelAnimationFrame(this.frame);
    this.face.rest();
    document.getElementById("stop-voice").hidden = true;
  }

  clearVideo() {
    if (!this.videoUrl) return;
    if (this.videoFrame != null) this.video.cancelVideoFrameCallback(this.videoFrame);
    this.videoFrame = null;
    this.video.onended = this.video.onerror = this.video.onplaying = this.video.onloadedmetadata = this.video.onseeked = null;
    this.video.pause();
    this.video.hidden = true;
    this.video.muted = false;
    this.video.removeAttribute("src");
    this.video.load();
    URL.revokeObjectURL(this.videoUrl);
    this.videoUrl = null;
  }

  async playVideo(clip, id, next) {
    const video = this.video;
    this.videoUrl = URL.createObjectURL(clip);
    video.src = this.videoUrl;
    const finish = () => {
      if (id !== this.voiceId || !this.videoUrl) return;
      this.stopVoice();
      this.status("Your turn");
      next();
    };
    video.onended = finish;
    video.onplaying = () => {
      if (id !== this.voiceId) return;
      video.hidden = false;
      this.status("Robin is speaking");
      this.room.dispatchEvent(new Event("interviewer-video-ready"));
      clearTimeout(this.speechDeadline);
      this.speechDeadline = setTimeout(finish, (video.duration - video.currentTime + 2) * 1000);
    };
    await video.play();
    if (id === this.voiceId) {
      video.onerror = () => {
        this.notice("The video stopped. Select Hear again to replay the question.");
        finish();
      };
    }
  }

  voiceClock(startedAt, firstWord = false) {
    const clockStart = this.face.natural ? performance.now() : 0;
    let lastElapsed = 0;
    return () => {
      let elapsed = (this.audio.currentTime - startedAt) * 1000;
      if (this.face.natural) {
        // The device can render audio in large blocks. Follow the sound at the speaker.
        const stamp = this.audio.getOutputTimestamp?.();
        const now = performance.now();
        const heard = stamp?.performanceTime > 0
          ? (stamp.contextTime - startedAt) * 1000 + now - stamp.performanceTime
          : now - clockStart;
        // Large device buffers give a coarse first timestamp. Ease the first mouth pose in.
        const lead = firstWord && stamp?.performanceTime > 0
          ? Math.min(60, Math.max(0, (this.audio.outputLatency || 0) * 1000 - 200) / 3) : 0;
        const opening = lead * Math.max(0, 1 - Math.max(0, heard) / 300);
        elapsed = Math.max(lastElapsed, heard + opening);
        lastElapsed = elapsed;
      }
      return elapsed / 1000;
    };
  }

  joinVideo(clip, player, startedAt, elapsed = this.voiceClock(startedAt)) {
    if (!clip || this.playing !== player || !this.canShowVideo()) return;
    const video = this.video;
    if (player.buffer.duration - elapsed() < .35) return;
    this.videoUrl = URL.createObjectURL(clip);
    video.muted = true;
    video.onloadedmetadata = () => {
      if (this.playing !== player || elapsed() >= video.duration) return;
      video.currentTime = elapsed();
      video.play().catch(() => { if (this.playing === player) this.clearVideo(); });
    };
    let retriedSeek = false;
    const reveal = (_now, frame) => {
      if (this.playing !== player || !this.videoUrl) return;
      this.videoFrame = null;
      if (!this.canShowVideo()) return this.clearVideo();
      // A slow first seek can land on a past word. Keep the portrait visible during one correction.
      const lag = elapsed() - (frame?.mediaTime ?? video.currentTime);
      if (Math.abs(lag) > .08) {
        if (retriedSeek || !frame || player.buffer.duration - elapsed() < .35) return this.clearVideo();
        retriedSeek = true;
        video.currentTime = elapsed() + Math.max(0, Math.min(lag, .08));
        this.videoFrame = video.requestVideoFrameCallback(reveal);
        return;
      }
      video.hidden = false;
      this.room.dispatchEvent(new Event("interviewer-video-ready"));
    };
    video.onplaying = () => {
      video.onplaying = null;
      if (video.requestVideoFrameCallback) this.videoFrame = video.requestVideoFrameCallback(reveal);
      else reveal();
    };
    video.onerror = () => { if (this.playing === player) this.clearVideo(); };
    video.src = this.videoUrl;
  }

  async speak(text, payload = {text}, startTurn = true) {
    this.stopVoice();
    const id = this.voiceId;
    const next = () => {
      if (startTurn && id === this.voiceId) this.room.dispatchEvent(new Event("interviewer-finished"));
    };
    if (!document.getElementById("sound").checked) {
      if (this.room.dataset.handsfree === "1") queueMicrotask(next);
      return;
    }
    this.speaking = true;
    document.getElementById("stop-voice").hidden = false;
    try {
      await this.unlock();
      if (id !== this.voiceId) return;
      const wantsVideo = this.canShowVideo();
      const fast = wantsVideo && this.room.dataset.fastTurns === "1";
      let turn;
      if (fast && this.prepared?.key === JSON.stringify(payload)) {
        turn = this.prepared;
        this.prepared = null;
      } else {
        const accept = fast ? "application/vnd.robin.turn" : wantsVideo ? "video/webm" : "audio/wav";
        turn = this.makeTurn(payload, accept);
      }
      this.voiceRequest = turn.controller;
      this.status(fast ? "Getting Robin’s question" : wantsVideo ? "Preparing Robin’s video" : "Getting sound");
      let first;
      try {
        first = await turn.first;
      } catch (error) {
        if (!fast || id !== this.voiceId) throw error;
        first = await (await this.post(this.room.dataset.speak, payload, false, turn.controller.signal)).blob();
      }
      if (id !== this.voiceId) return;
      if (turn.clip) {
        try {
          await this.playVideo(turn.clip, id, () => {
            if (startTurn) this.room.dispatchEvent(new Event("interviewer-finished"));
          });
          return;
        } catch {
          if (id !== this.voiceId) return;
          this.clearVideo();
          if (first.type.startsWith("video/")) {
            first = await (await this.post(this.room.dataset.speak, payload, false, turn.controller.signal)).blob();
          }
        }
      }
      const wav = await first.arrayBuffer();
      const timings = RobinPortrait.readCues(wav, this.face.natural);
      const cues = this.face.natural ? RobinPortrait.lipContacts(timings) : timings;
      const buffer = await this.audio.decodeAudioData(wav);
      if (id !== this.voiceId) return;
      if (wantsVideo && !turn.videoReady) this.notice("Robin’s video is unavailable. You can still hear the question.");
      const player = this.audio.createBufferSource();
      const meter = this.audio.createAnalyser();
      const firstWordLips = this.video?.dataset.firstWordLips === "1" && this.room.dataset.fastTurns === "1";
      if (firstWordLips) meter.fftSize = 512;
      player.buffer = buffer;
      player.connect(meter).connect(this.audio.destination);
      this.playing = player;
      this.speechMeter = meter;
      const samples = new Uint8Array(firstWordLips ? meter.fftSize : 256);
      const bands = new Uint8Array(meter.frequencyBinCount);
      const startedAt = this.audio.currentTime;
      const voiceClock = this.voiceClock(startedAt);
      const faceClock = firstWordLips ? this.voiceClock(startedAt, true) : voiceClock;
      const pcm = this.face.natural ? buffer.getChannelData(0) : null;
      let cue = 0;
      const animate = () => {
        this.frame = requestAnimationFrame(animate);
        if (this.face.motion?.matches || (this.video && !this.video.hidden)) return;
        meter.getByteTimeDomainData(samples);
        const level = samples.reduce((peak, value) => Math.max(peak, Math.abs(value - 128)), 0);
        const elapsed = faceClock() * 1000;
        while (cue + 1 < cues.length && cues[cue+1].at <= elapsed) cue++;
        meter.getByteFrequencyData(bands);
        let rms = 0;
        if (pcm) {
          const start = Math.floor(elapsed * buffer.sampleRate / 1000);
          const end = Math.min(pcm.length, start + Math.round(.016 * buffer.sampleRate));
          for (let i = start; i < end; i++) rms += pcm[i] * pcm[i];
          rms = 128 * Math.sqrt(rms / Math.max(1, end-start));
        }
        const previous = cues[cue-1], next = cues[cue+1];
        const held = elapsed-(cues[cue]?.at ?? elapsed);
        const touching = (next?.shape === 3 && next.at-elapsed < 12) ||
          (previous?.shape === 3 && cue > 1 && cues[cue].at-previous.at <= 160 && held < 22);
        const shape = this.face.natural && touching ? 3 : cues[cue]?.shape;
        this.face.talk(level, bands, this.audio.sampleRate / meter.fftSize, shape, firstWordLips,
          {rms, elapsed, held, jaw:cues[cue]?.jaw, teeth:cues[cue]?.teeth, covered:cues[cue]?.covered, next});
      };
      const finish = () => {
        if (this.playing !== player) return;
        clearTimeout(this.speechDeadline);
        player.onended = null;
        this.playing = null;
        this.clearVideo();
        player.disconnect();
        meter.disconnect();
        this.speechMeter = null;
        this.status("Your turn");
        cancelAnimationFrame(this.frame);
        this.speaking = false;
        this.face.rest();
        document.getElementById("stop-voice").hidden = true;
        next();
      };
      player.onended = () => {
        // The audio graph can end while its final sound is still in the output device.
        const remaining = this.face.natural ? (buffer.duration - voiceClock()) * 1000 : 0;
        if (remaining <= 0) return finish();
        clearTimeout(this.speechDeadline);
        this.speechDeadline = setTimeout(finish, remaining);
      };
      player.start();
      turn.videoReady?.then(clip => {
        if (this.playing !== player) return;
        if (clip) this.joinVideo(clip, player, startedAt, voiceClock);
        else this.notice("Robin’s video is unavailable. You can still hear the question.");
      });
      // An output device change can leave a source without its ended event.
      this.speechDeadline = setTimeout(() => {
        if (this.playing !== player) return;
        player.stop();
        finish();
      }, buffer.duration * 1000 + 1800);
      this.status("Robin is speaking");
      if (!this.video || firstWordLips) animate();
    } catch {
      if (id === this.voiceId) {
        this.stopVoice();
        this.notice("Sound is unavailable. Read the question or select Hear again.");
        if (startTurn && this.room.dataset.handsfree === "1") this.room.dispatchEvent(new Event("interviewer-finished"));
      }
    }
  }

  cancelMic(finishing = false, keepStream = false) {
    this.micId++;
    clearTimeout(this.micTimer);
    if (!finishing && this.transcribing) {
      this.transcribing.cancelled = true;
      this.transcribing.controller.abort();
      this.discardLive(this.transcribing);
    }
    const rec = this.recording;
    if (rec && !finishing) {
      rec.cancelled = true;
      rec.controller.abort();
      if (rec.pending) rec.pending.then(() => this.discardLive(rec));
      else this.discardLive(rec);
    }
    const caption = document.getElementById("live-caption");
    caption.hidden = true;
    caption.textContent = "";
    if (this.turnStream && (keepStream || (finishing && rec?.continuous))) {
      this.turnStream.getAudioTracks().forEach(track => { track.enabled = false; });
    } else {
      this.turnStream?.getTracks().forEach(track => track.stop());
      this.turnStream = null;
      if (this.inputAudio) {
        this.inputAudio.close().catch(() => {});
        this.inputAudio = null;
      }
    }
    if (rec && !rec.continuous) rec.stream.getTracks().forEach(track => track.stop());
    this.recording?.node?.disconnect();
    this.recording?.source?.disconnect();
    this.recording = null;
    if (rec) this.status(finishing ? "Checking words" : "Ready");
  }

  lastVoiceSample(data, windowSize, powerLimit = .00022) {
    for (let end = data.length; end > 0; end -= windowSize) {
      const start = Math.max(0, end - windowSize);
      let energy = 0;
      for (let i = start; i < end; i++) energy += data[i] * data[i];
      if (energy > powerLimit * (end - start)) return end;
    }
    return 0;
  }

  speechPowerLimit(rec, data, rate) {
    const power = data.reduce((sum, value) => sum + value * value, 0) / data.length;
    // A fan can start while the mic is open. Learn a quiet, steady level even during a turn.
    if (power > .000004 && power < .00022) {
      if (rec.steadyPower && Math.abs(power - rec.steadyPower) < rec.steadyPower * .18) {
        rec.steadySamples += data.length;
        if (rec.steadySamples >= rate * .32) rec.noisePower = power;
      } else {
        rec.steadyPower = power;
        rec.steadySamples = data.length;
      }
    } else {
      rec.steadyPower = 0;
    }
    return Math.min(.00022, Math.max(.000016, (rec.noisePower ?? .000055) * 4));
  }

  async record(autoStop, continuous = false, useJobWords = true) {
    this.stopVoice();
    this.cancelMic(false, continuous);
    const id = this.micId;
    await this.unlock();
    if (id !== this.micId) return false;
    const liveTrack = this.turnStream?.getAudioTracks().find(track => track.readyState === "live");
    // Hands-free turns start after Robin stops. Echo filtering can cut a short answer in half.
    const audio = continuous && this.room.dataset.fastTurns === "1"
      ? {channelCount:1, sampleRate:48000, echoCancellation:false, noiseSuppression:false, autoGainControl:false}
      : {echoCancellation:true, noiseSuppression:true};
    const stream = continuous && liveTrack ? this.turnStream :
      await navigator.mediaDevices.getUserMedia({audio, video:false});
    if (id !== this.micId) {
      stream.getTracks().forEach(track => track.stop());
      return false;
    }
    if (continuous) this.turnStream = stream;
    for (const track of stream.getAudioTracks()) {
      track.enabled = true;
      track.onended = () => {
        if (this.turnStream === stream || this.recording?.stream === stream) {
          this.room.dispatchEvent(new Event("mic-disconnected"));
        }
      };
    }
    const rec = {stream, continuous, keepClip:Boolean(document.getElementById("keep-clip")?.checked), chunks: [], count: 0, sent: 0, nextPart: 0,
      segments: [], replayParts: [], recordingId: crypto.randomUUID(), controller: new AbortController(), live: Boolean(this.room.dataset.live)};
    const words = (useJobWords ? document.getElementById("terms")?.value || "" : "").split(",")
      .map(entry => entry.split("=")[0].trim()).filter(word => /^[\p{L}\p{N}_.+#/ -]{1,40}$/u.test(word)).slice(0, 16);
    rec.wordHeaders = {"X-Job-Words": encodeURIComponent(JSON.stringify(words))};
    this.recording = rec;
    try {
      // A slow speaker clock can repeat or drop microphone samples. Give capture its own clock.
      let input = this.audio;
      if (continuous && this.room.dataset.fastTurns === "1" && "setSinkId" in AudioContext.prototype) {
        try {
          this.inputAudio ??= new AudioContext({sinkId:{type:"none"}, sampleRate:this.audio.sampleRate});
          if (this.inputAudio.state !== "running") await this.inputAudio.resume();
          input = this.inputAudio;
        } catch { input = this.audio; }
      }
      const moduleURL = new URL(this.room.dataset.worklet, location.href);
      if (this.moduleFailures) moduleURL.searchParams.set("retry", this.moduleFailures);
      this.worklets ??= new WeakMap();
      if (!this.worklets.has(input)) this.worklets.set(input, input.audioWorklet.addModule(moduleURL.href).catch(error => {
        this.moduleFailures++;
        this.worklets.delete(input);
        throw error;
      }));
      await this.worklets.get(input);
      if (id !== this.micId) return false;
      rec.node = new AudioWorkletNode(input, "mic-input");
      rec.source = input.createMediaStreamSource(stream);
      rec.source.connect(rec.node).connect(input.destination);
      rec.flushed = new Promise(resolve => {
        rec.node.port.onmessage = ({data}) => {
          if (data === "done") return resolve();
          if (rec.count < this.audio.sampleRate * 90) {
            rec.chunks.push(data);
            rec.count += data.length;
            if (document.getElementById("auto-turn")?.checked && !rec.finishing && !rec.autoStopped) {
              const rate = this.audio.sampleRate;
              // A soft syllable can last less than one microphone buffer.
              const followVoice = rec.started && continuous && this.room.dataset.fastTurns === "1";
              const windowSize = followVoice ? Math.round(rate * .01) : data.length;
              const powerLimit = followVoice ? this.speechPowerLimit(rec, data, rate) : .00022;
              const voicedUntil = this.lastVoiceSample(data, windowSize, powerLimit);
              if (!voicedUntil && continuous) {
                const power = data.reduce((sum, sample) => sum + sample * sample, 0) / data.length;
                rec.noisePower = rec.noisePower === undefined ? power : .9 * rec.noisePower + .1 * power;
              }
              if (voicedUntil) {
                rec.voiced = (rec.voiced || 0) + data.length;
                rec.lastSound = rec.count - data.length + voicedUntil;
                rec.lastVoiceAt = performance.now() - 1000 * (data.length - voicedUntil) / rate;
                if (rec.voiced > rate * (continuous ? .12 : .22)) rec.started = true;
              } else if (continuous && !rec.started && rec.count - rec.lastSound > rate * .12) {
                rec.voiced = 0;
              }
              if (continuous && !rec.started && rec.chunks.length > 9) {
                const removed = rec.chunks.shift().length;
                rec.count -= removed;
                rec.lastSound = Math.max(0,(rec.lastSound || 0)-removed);
              }
              const quick = continuous && this.room.dataset.fastTurns === "1" && !document.getElementById("long-pauses")?.checked;
              const quietSeconds = quick ? .8 : continuous ? 2.2 : 1.8;
              if (rec.started && rec.count-rec.lastSound > rate * quietSeconds) {
                rec.autoStopped = true;
                queueMicrotask(autoStop);
              }
            }
            const rate = this.audio.sampleRate;
            if (continuous && !rec.finishing && !rec.autoStopped && this.shouldSplit(rec, data, rate)) {
              this.saveSegment(rec);
            }
            if (rec.live && (!continuous || rec.started) && !rec.finishing && !rec.pending && rec.chunks.length - rec.sent >= Math.ceil(this.audio.sampleRate / 2048)) {
              this.sendLiveWords(rec);
            }
          }
        };
      });
      this.status("Listening");
      if (!continuous) this.micTimer = setTimeout(autoStop, 90000);
      return true;
    } catch (error) {
      if (this.recording === rec) this.cancelMic();
      throw error;
    }
  }

  shouldSplit(rec, data, rate) {
    if (!this.room.dataset.live || this.room.dataset.fastTurns !== "1") {
      return rec.count >= rate * 60 && (rec.count - rec.lastSound >= rate * .25 || rec.count >= rate * 80);
    }
    const quiet = data.every(sample => Math.abs(sample) < .002);
    rec.quietSamples = quiet ? (rec.quietSamples || 0) + data.length : 0;
    // Measure the sound between words. A quiet speaker and a noisy lecture need different thresholds.
    const windowSize = Math.round(rate * .01);
    rec.recentPowers ??= [];
    for (let start = 0; start < data.length; start += windowSize) {
      const end = Math.min(data.length, start + windowSize);
      let sum = 0;
      for (let i = start; i < end; i++) sum += data[i] * data[i];
      rec.recentPowers.push(sum / (end - start));
    }
    if (rec.recentPowers.length > 150) rec.recentPowers.splice(0, rec.recentPowers.length - 150);
    const sorted = [...rec.recentPowers].sort((a, b) => a - b);
    const floor = sorted[Math.floor(sorted.length * .1)];
    const strong = this.lastVoiceSample(data, windowSize, Math.min(.00022, Math.max(.000016, floor * 3)));
    if (strong) rec.lastStrong = rec.count - data.length + strong;
    if (rec.started && rec.count >= rate * 2.5 && rec.quietSamples >= rate * .18) return true;
    const gap = rec.count >= rate * 12 ? .08 : .25;
    const boundary = rec.lastStrong ?? rec.lastSound;
    const quietFor = rec.count - boundary;
    const newBreak = quietFor >= rate * gap && quietFor - data.length < rate * gap;
    return rec.count >= rate * 8 && (newBreak || rec.count >= rate * 80);
  }

  sendLiveWords(rec) {
    const recordingId = rec.recordingId;
    rec.pending = this.livePart(rec, "more").then(text => {
      if (this.recording !== rec || rec.recordingId !== recordingId || rec.finishing || !text) return;
      const caption = document.getElementById("live-caption");
      caption.textContent = "Live words: " + text;
      caption.hidden = false;
    }).catch(() => {
      if (rec.recordingId === recordingId) {
        rec.live = false;
        this.discardLive(rec);
      }
    }).finally(() => {
      if (rec.recordingId === recordingId) rec.pending = null;
    });
  }

  saveSegment(rec) {
    const segment = {...rec};
    const restartLive = Boolean(this.room.dataset.live) && this.room.dataset.fastTurns === "1";
    const finishLive = rec.live && restartLive;
    if (rec.live && !finishLive) Promise.resolve(rec.pending).then(() => this.discardLive(segment));
    rec.live = restartLive;
    if (restartLive) rec.recordingId = crypto.randomUUID();
    rec.pending = null;
    rec.nextPart = 0;
    rec.sent = 0;
    const pcm = this.pcm(rec.chunks);
    if (rec.keepClip) rec.replayParts.push(pcm);
    rec.chunks = [];
    rec.lastSound -= rec.count;
    if (rec.lastStrong !== undefined) rec.lastStrong -= rec.count;
    rec.count = 0;
    rec.quietSamples = 0;
    const reading = this.finishSegment(rec, finishLive ? segment : null, pcm).catch(() => { rec.segmentError = true; return ""; });
    rec.segments.push(reading);
    if (this.room.dataset.dialogue && rec.continuous) {
      const count = rec.segments.length;
      Promise.all(rec.segments).then(parts => {
        if (this.recording === rec && !rec.finishing && count === rec.segments.length) {
          this.room.dispatchEvent(new CustomEvent("practice-word-prefix", {detail:parts.join(" ").trim()}));
        }
      });
    }
  }

  async finishSegment(rec, segment, pcm) {
    if (segment) {
      await segment.pending;
      if (rec.cancelled) {
        this.discardLive(segment);
        return "";
      }
      try {
        const words = await this.livePart(segment, "end");
        if (words) return words;
      } catch { this.discardLive(segment); }
    }
    if (rec.cancelled) return "";
    return this.readClip(rec, pcm);
  }

  async readClip(rec, pcm) {
    if (!pcm.byteLength) return "";
    const input = this.room.dataset.fastTurns === "1" ? this.levelQuietPhrase(pcm) : pcm;
    const response = await this.post(this.room.dataset.hear, input, true, rec.controller.signal, rec.wordHeaders);
    return (await response.json()).text;
  }

  levelQuietPhrase(pcm) {
    const samples = new Int16Array(pcm);
    if (samples.length < 960 || samples.length > 8 * 16000) return pcm;
    let peak = 0, quietest = Infinity, loudest = 0;
    for (let start = 0; start < samples.length; start += 160) {
      const end = Math.min(start + 160, samples.length);
      let power = 0;
      for (let i = start; i < end; i++) {
        peak = Math.max(peak, Math.abs(samples[i]));
        power += samples[i] * samples[i];
      }
      power /= end - start;
      quietest = Math.min(quietest, power);
      loudest = Math.max(loudest, power);
    }
    // Amplify a quiet phrase for the second reading. Keep the original for replay.
    if (peak < 150 || peak > 2400 || loudest < 8 * quietest) return pcm;
    const gain = Math.min(8, 8192 / peak);
    return Int16Array.from(samples, value => Math.max(-32768, Math.min(32767, Math.round(value * gain)))).buffer;
  }

  async transcribe() {
    const rec = this.recording;
    if (!rec?.node) return "";
    clearTimeout(this.micTimer);
    rec.finishing = true;
    rec.node.port.postMessage("finish");
    let flushTimer;
    const timeout = new Promise(resolve => { flushTimer = setTimeout(() => resolve(false), 1500); });
    const complete = await Promise.race([rec.flushed.then(() => true), timeout]);
    clearTimeout(flushTimer);
    if (this.recording !== rec) return "";
    if (!complete) {
      this.cancelMic();
      throw new Error("The microphone did not send the end of the answer.");
    }
    this.cancelMic(true);
    this.transcribing = rec;
    if (rec.keepClip) {
      const pcm=this.pcm(rec.chunks);
      if (pcm.byteLength || rec.replayParts.length) this.room.dispatchEvent(new CustomEvent("practice-clip",{detail:this.wave([...rec.replayParts, pcm])}));
    }
    try {
      const pcm = this.pcm(rec.chunks);
      // Quiet speech and the final worklet buffer still belong to the answer.
      const silenceOnly = rec.segments.length && !new Int16Array(pcm).some(sample => sample !== 0);
      let tail = "";
      if (silenceOnly) {
        await rec.pending;
        this.discardLive(rec);
      } else {
        tail = this.finishSegment(rec, rec.live ? rec : null, pcm);
      }
      const words = await Promise.all([...rec.segments, tail]);
      if (rec.cancelled) return "";
      if (rec.segmentError) throw new Error("Could not read the full answer");
      return words.filter(Boolean).join(" ");
    } finally {
      if (this.transcribing === rec) {this.transcribing = null;this.status(rec.continuous ? "Your turn" : "Check your words");}
    }
  }

  putSpokenAnswer(field, words) {
    const combined = [field.value.trim(), words].filter(Boolean).join(" ");
    field.value = combined.slice(0, field.maxLength);
    if (combined.length <= field.maxLength) return "";
    const full = document.createElement("details");
    full.className = "full-voice-answer";
    const label = document.createElement("summary");
    label.textContent = "Read the full voice answer";
    const text = document.createElement("p");
    text.className = "answer-text";
    text.textContent = combined;
    full.append(label, text);
    field.after(full);
    return "The box holds " + field.maxLength + " characters. Open the full voice answer to choose the words you want to send.";
  }

  discardLive(rec) {
    if (!rec.nextPart || !this.room.dataset.live) return;
    this.livePart(rec, "cancel").catch(() => {});
  }

  async livePart(rec, mode) {
    const chunks = mode === "cancel" ? [] : rec.chunks.slice(rec.sent);
    rec.sent = rec.chunks.length;
    const response = await fetch(this.room.dataset.live, {method: "POST",
      headers: {...rec.wordHeaders, "Content-Type": "application/octet-stream", "X-Room-Token": this.room.dataset.token,
        "X-Recording": rec.recordingId, "X-Part": String(rec.nextPart++), "X-Mode": mode},
      signal: mode === "cancel" ? undefined : rec.controller.signal, body: this.pcm(chunks)});
    if (!response.ok) throw new Error("Live words unavailable");
    return (await response.json()).text;
  }

  wave(parts) {
    const size = parts.reduce((total, part) => total + part.byteLength, 0);
    const header=new DataView(new ArrayBuffer(44));
    for (const [offset,word] of [[0,"RIFF"],[8,"WAVE"],[12,"fmt "],[36,"data"]]) {
      for (let i=0;i<word.length;i++) header.setUint8(offset+i,word.charCodeAt(i));
    }
    header.setUint32(4,36+size,true);
    header.setUint32(16,16,true);
    header.setUint16(20,1,true);
    header.setUint16(22,1,true);
    header.setUint32(24,16000,true);
    header.setUint32(28,32000,true);
    header.setUint16(32,2,true);
    header.setUint16(34,16,true);
    header.setUint32(40,size,true);
    return new Blob([header,...parts],{type:"audio/wav"});
  }

  pcm(chunks) {
    const samples = new Float32Array(chunks.reduce((total, chunk) => total + chunk.length, 0));
    let offset = 0;
    for (const chunk of chunks) {
      samples.set(chunk, offset);
      offset += chunk.length;
    }
    const ratio = this.audio.sampleRate / 16000;
    const count = Math.min(90 * 16000, Math.floor(samples.length / ratio));
    if (!count) return new ArrayBuffer(0);
    const pcm = new DataView(new ArrayBuffer(count * 2));
    for (let i = 0; i < count; i++) {
      const start = Math.floor(i * ratio);
      const end = Math.max(start + 1, Math.floor((i + 1) * ratio));
      let sum = 0;
      for (let j = start; j < end; j++) sum += samples[j];
      const mean = Math.max(-1, Math.min(1, sum / (end - start)));
      pcm.setInt16(i * 2, Math.round(mean * 32767), true);
    }
    return pcm.buffer;
  }

  closeCamera() {
    this.cameraId++;
    this.cameraStream?.getTracks().forEach(track => track.stop());
    this.cameraStream = null;
    const view = document.getElementById("camera-view");
    view.srcObject = null;
    view.hidden = true;
    this.cameraLabel(false);
  }

  cameraLabel(on) {
    const button = document.getElementById("camera");
    (button.querySelector("span") || button).textContent = on ? "Hide my camera" : "Show my camera";
    button.setAttribute("aria-pressed", String(on));
    const label = document.getElementById("self-label");
    if (label) label.textContent = on ? "· Private" : "· Camera off";
  }

  async toggleCamera() {
    if (this.cameraStream) return this.closeCamera();
    const id = ++this.cameraId;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({video: true, audio: false});
      if (id !== this.cameraId) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      this.cameraStream = stream;
      const view = document.getElementById("camera-view");
      view.srcObject = stream;
      view.hidden = false;
      await view.play();
      this.cameraLabel(true);
      stream.getVideoTracks()[0].onended = () => {if (this.cameraStream === stream) this.closeCamera();};
    } catch {
      if (id === this.cameraId) {
        this.closeCamera();
        this.notice("The camera is unavailable. You can still practise.");
      }
    }
  }
}
