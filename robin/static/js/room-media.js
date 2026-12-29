"use strict";

class RoomMedia {
  static writerTimeLeft(lastVoiceAt, now) {
    // Leave 1.15 s of the 3.5 s target for making and starting the voice.
    return Math.max(0, Math.floor(lastVoiceAt + 2350 - now));
  }

  static ownWordsFirst(text, jobText, ownText = "") {
    // The job page's own words first, then words added in the room, then the job's words: the 16-word limit keeps them.
    const words = list => list.split(",").map(entry => entry.split("=")[0].trim())
      .filter(word => /^[\p{L}\p{N}_.+#/ -]{1,40}$/u.test(word));
    const own = new Set(words(ownText).map(word => word.toLowerCase()));
    const jobWords = new Set(words(jobText).map(word => word.toLowerCase()));
    const typed = words(text).filter((word, n, all) => all.findIndex(other => other.toLowerCase() === word.toLowerCase()) === n);
    const isOwn = word => own.has(word.toLowerCase());
    const isJob = word => jobWords.has(word.toLowerCase());
    return [...typed.filter(isOwn), ...typed.filter(word => !isOwn(word) && !isJob(word)),
      ...typed.filter(word => !isOwn(word) && isJob(word))];
  }

  static withOwnWords(savedText, ownText, jobText = "", savedOwnText = null) {
    // Words saved on the job page after this practice was saved still reach the name check.
    // Own words the practice already had stay as the user left them. An older save has no savedOwnText.
    // A saved practice keeps at most 300 letters (checkpoints.py), so words at the end drop first.
    // The room picks its 16 words later, own words first (ownWordsFirst).
    const list = text => text.split(",").map(word => word.trim()).filter(Boolean);
    const saved = list(savedText);
    const own = list(ownText);
    const hadOwn = list(savedOwnText ?? "").map(word => word.toLowerCase());
    const jobOnly = list(jobText).filter(word => !own.includes(word));
    // An empty box that had words was cleared on purpose (job and own words off), so it stays empty.
    if (!saved.length && (jobOnly.length || hadOwn.length)) return "";
    const names = saved.map(entry => entry.split("=")[0].trim().toLowerCase());
    const missing = own.filter(word => !names.includes(word.toLowerCase()) && !hadOwn.includes(word.toLowerCase()));
    const kept = [];
    for (const entry of [...missing, ...saved]) {
      if ([...kept, entry].join(", ").length > 300) break;
      kept.push(entry);
    }
    return kept.join(", ");
  }

  constructor(room, notice) {
    this.room = room;
    this.notice = notice;
    this.voiceId = 0;
    this.micId = 0;
    this.cameraId = 0;
    this.moduleFailures = 0;
    this.renderPace = 0;
    // Seconds of silence before a turn ends. With the open microphone a page can wait less, because you can still go on.
    this.pauses = {sure:1.85, unsure:2.36};
    this.quickPauses = this.pauses;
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

  prepare(payload, slot = "prepared", accept = "application/vnd.robin.turn") {
    if (this.room.dataset.fastTurns !== "1" || (accept !== "audio/wav" && !this.canShowVideo()) || !document.getElementById("sound")?.checked) return;
    if (this[slot]?.key === JSON.stringify(payload)) return;
    this[slot]?.controller.abort();
    this[slot] = this.makeTurn(payload, accept);
  }

  clearPrepared() {
    this.prepared?.controller.abort();
    this.prepared = null;
    this.probe?.controller.abort();
    this.probe = null;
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

  // Robin gets quieter when you start to speak.
  setVolume(volume) {
    this.volume?.gain.setTargetAtTime(volume, this.audio.currentTime, .04);
    if (this.video) this.video.volume = volume;
  }

  // The sound that Robin made between these two moments, from the voice files of her last two parts.
  robinSound(fromSecondsAgo, toSecondsAgo) {
    const rate = this.audio.sampleRate, now = this.audio.currentTime;
    const sound = new Float32Array(Math.round((fromSecondsAgo - toSecondsAgo) * rate));
    for (const {samples, startedAt} of this.played || []) {
      const offset = Math.round((now - fromSecondsAgo - startedAt) * rate);
      for (let i = Math.max(0, -offset); i < sound.length && i + offset < samples.length; i++) sound[i] = samples[i + offset];
    }
    return sound;
  }

  // A reaction such as "Mm-hm" can come right before the line.
  lastLines() { return [this.lineBefore, this.line].filter(Boolean).join(" "); }

  // The part of the line that Robin already said.
  wordsSaid() {
    const share = this.playing ? this.lineClock() / this.playing.buffer.duration : this.videoUrl ? this.video.currentTime / this.video.duration : 0;
    const words = (this.line || "").split(" ");
    return words.slice(0, Math.round(words.length * Math.min(1, share || 0))).join(" ");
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
      this.noteVoiceStart();
      this.keepVideoSound(clip, id);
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

  noteVoiceStart() {
    this.lineStartedAt = performance.now();
    this.robinHeardAt ||= this.lineStartedAt;
  }

  // The open microphone compares its sound with Robin's voice, also when that voice is inside a video.
  async keepVideoSound(clip, id) {
    if (!this.openMic) return;
    const sound = await clip.arrayBuffer().then(data => this.audio.decodeAudioData(data)).catch(() => null);
    if (sound && id === this.voiceId) this.keepSound(sound, this.audio.currentTime - this.video.currentTime);
  }

  keepSound(buffer, startedAt) {
    this.yourVoice?.learnRobin(buffer.getChannelData(0));
    this.played = [...(this.played || []), {samples:buffer.getChannelData(0), startedAt}].slice(-2);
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
      if (this.face.natural && player.buffer.duration - elapsed() < .55) return this.clearVideo();
      video.hidden = false;
      if (this.face.natural) video.animate?.([{opacity:0}, {opacity:1}], {duration:90});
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

  async speak(text, payload = {text}, startTurn = true, after) {
    this.stopVoice();
    const id = this.voiceId;
    const done = () => {
      if (after) after();
      else if (startTurn) this.room.dispatchEvent(new Event("interviewer-finished"));
    };
    const next = () => { if (id === this.voiceId) done(); };
    if (!document.getElementById("sound").checked) {
      if (after || this.room.dataset.handsfree === "1") queueMicrotask(next);
      return;
    }
    this.speaking = true;
    this.lineBefore = this.line;
    this.line = text;
    if (this.video) this.video.volume = 1;
    document.getElementById("stop-voice").hidden = false;
    try {
      await this.unlock();
      if (id !== this.voiceId) return;
      const key = JSON.stringify(payload);
      const prepared = [this.prepared, this.probe, this.reaction].find(turn => turn?.key === key);
      // A face video made slower than half the line's length would only show near its end.
      // After one such video, new lines use sound only until the page loads again.
      const tooSlow = !prepared && this.renderPace > .5;
      const wantsVideo = this.canShowVideo() && !after && !tooSlow && !payload.soundOnly;
      const asked = performance.now();
      const fast = wantsVideo && this.room.dataset.fastTurns === "1";
      let turn;
      if ((fast || after || payload.soundOnly) && prepared) {
        turn = prepared;
        if (turn === this.prepared) this.prepared = null;
        if (turn === this.probe) this.probe = null;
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
        if ((!fast && !prepared) || id !== this.voiceId) throw error;
        first = await (await this.post(this.room.dataset.speak, payload, false, turn.controller.signal)).blob();
      }
      if (id !== this.voiceId) return;
      if (turn.clip) {
        try {
          await this.playVideo(turn.clip, id, done);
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
      this.volume = this.audio.createGain();
      player.connect(meter).connect(this.volume).connect(this.audio.destination);
      this.playing = player;
      this.speechMeter = meter;
      const samples = new Uint8Array(firstWordLips ? meter.fftSize : 256);
      const bands = new Uint8Array(meter.frequencyBinCount);
      const startedAt = this.audio.currentTime;
      this.keepSound(buffer, startedAt);
      const voiceClock = this.lineClock = this.voiceClock(startedAt);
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
        const touching = (next?.shape === 3 && cues[cue+2] && next.at-elapsed < 12) ||
          (previous?.shape === 3 && cue > 1 && cues[cue].at-previous.at <= 160 && held < 22);
        const shape = this.face.natural && touching ? 3 : cues[cue]?.shape;
        this.face.talk(level, bands, this.audio.sampleRate / meter.fftSize, shape, firstWordLips,
          {rms, elapsed, held, jaw:cues[cue]?.jaw, teeth:cues[cue]?.teeth, covered:cues[cue]?.covered, closedEnd:cues[cue]?.closedEnd, next});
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
        this.status(after ? "Robin is speaking" : "Your turn");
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
      this.noteVoiceStart();
      turn.videoReady?.then(clip => {
        // A very short line always looks slow, because the start cost is the same for every line.
        if (clip && !prepared && buffer.duration >= 3) this.renderPace = (performance.now() - asked) / 1000 / buffer.duration;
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
        if (after) after();
        else if (startTurn && this.room.dataset.handsfree === "1") this.room.dispatchEvent(new Event("interviewer-finished"));
      }
    }
  }

  cancelMic(finishing = false, keepStream = false) {
    this.micId++;
    this.openMic?.endHandOver();
    clearTimeout(this.micTimer);
    if (!finishing && this.transcribing) {
      this.transcribing.cancelled = true;
      this.transcribing.controller.abort();
      this.discardLive(this.transcribing);
    }
    const rec = this.recording;
    if (rec && !finishing) {
      rec.preview?.controller.abort();
      rec.cancelled = true;
      rec.controller.abort();
      if (rec.pending) rec.pending.then(() => this.discardLive(rec));
      else this.discardLive(rec);
    }
    const caption = document.getElementById("live-caption");
    caption.hidden = true;
    caption.textContent = "";
    if (this.turnStream && (keepStream || (finishing && rec?.continuous))) {
      this.turnStream.getAudioTracks().forEach(track => { track.enabled = Boolean(this.openMic?.on); });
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

  // A key click fills one or two of the 10 ms windows. A spoken sound, also a soft one, fills at least 4 of 10.
  lastSpokenSample(rec, data, windowSize, powerLimit) {
    let spokenUntil = 0;
    for (let start = 0; start < data.length; start += windowSize) {
      const end = Math.min(data.length, start + windowSize);
      let energy = 0;
      for (let i = start; i < end; i++) energy += data[i] * data[i];
      const isLoud = energy > powerLimit * (end - start);
      rec.loudWindows = [...(rec.loudWindows || []), isLoud].slice(-10);
      rec.afterSpeech = (rec.afterSpeech ?? 100) + 1;
      if (isLoud && rec.loudWindows.filter(Boolean).length >= 4) rec.afterSpeech = 0;
      // A word can end softly, so one loud window in the .3 s after it still belongs to it.
      if (isLoud && rec.afterSpeech <= 30) spokenUntil = end;
    }
    return spokenUntil;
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
    const quietRoom = Math.min(.00022, Math.max(.000016, (rec.noisePower ?? .000055) * 4));
    return Math.max(quietRoom, this.loudRoomLimit(rec, power, rate / data.length));
  }

  // In a loud room the sound never gets below the fixed level. Then "quiet" depends on your voice and on the room.
  loudRoomLimit(rec, power, buffersPerSecond) {
    this.learnVoice(rec, power, buffersPerSecond);
    this.learnSteadyNoise(rec, power, buffersPerSecond);
    const steadyLimit = (rec.steadyNoise || 0) * 1.6;
    if (!(rec.before?.length >= 8)) return steadyLimit;
    // The sound from before you spoke is background, for example a fan that goes up and down.
    return Math.max(steadyLimit, Math.min(rec.voice * .1, this.middle(rec.before) * 6));
  }

  // Your voice level is what you reach for a quarter of a second, so a short "yes" counts and a clap does not.
  learnVoice(rec, power, buffersPerSecond) {
    rec.lastSecond = [...(rec.lastSecond || []), power].slice(-Math.floor(buffersPerSecond));
    const enough = rec.lastSecond.length > buffersPerSecond / 2;
    rec.voice = Math.max(rec.voice || 0, enough ? this.sorted(rec.lastSecond)[Math.floor(rec.lastSecond.length * .75)] : 0);
  }

  // A sound that stays at one level for half a second is noise, for example a hum.
  learnSteadyNoise(rec, power, buffersPerSecond) {
    const recent = rec.lastSecond.slice(-Math.ceil(buffersPerSecond * .6));
    const isSteady = recent.length > buffersPerSecond * .5 && Math.max(...recent) < Math.min(...recent) * 1.4;
    if (isSteady && power > .00022) rec.steadyNoise = power;
    if (power < rec.steadyNoise / 3) {
      // It stopped. It can be a long "mmm", so the quiet time starts now.
      rec.steadyNoise = 0;
      rec.lastSound = rec.count;
    }
  }

  // A voice goes up and down. Steady noise does not, so it must not start a turn.
  soundsLikeVoice(rec) {
    const recent = rec.before.slice(-8);
    return rec.before.length >= 5 && Math.max(...recent) > Math.min(...recent) * 1.4;
  }

  sorted(values) {
    return [...values].sort((a, b) => a - b);
  }

  middle(values) {
    return values.length ? this.sorted(values)[Math.floor(values.length / 2)] : 0;
  }

  async handsFreeStream() {
    if (this.turnStream?.getAudioTracks().some(track => track.readyState === "live")) return this.turnStream;
    // Echo filtering takes Robin's voice out, so you can speak at the same time.
    const audio = this.room.dataset.fastTurns === "1"
      ? {channelCount:1, sampleRate:48000, echoCancellation:Boolean(this.openMic), noiseSuppression:false, autoGainControl:false}
      : {echoCancellation:true, noiseSuppression:true};
    if (!this.openMic) return navigator.mediaDevices.getUserMedia({audio, video:false});
    this.streamRequest ??= navigator.mediaDevices.getUserMedia({audio, video:false}).finally(() => { this.streamRequest = null; });
    const stream = await this.streamRequest;
    if (!this.openMic.on) {
      stream.getTracks().forEach(track => track.stop());
      throw new Error("The call ended before the microphone was ready");
    }
    this.turnStream = stream;
    return stream;
  }

  async record(autoStop, continuous = false, useJobWords = true) {
    this.stopVoice();
    this.cancelMic(false, continuous);
    const id = this.micId;
    await this.unlock();
    if (id !== this.micId) return false;
    const stream = continuous ? await this.handsFreeStream() :
      await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true, noiseSuppression:true}, video:false});
    if (id !== this.micId) {
      if (!this.openMic?.on) stream.getTracks().forEach(track => track.stop());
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
    const box = document.getElementById("terms");
    const words = RoomMedia.ownWordsFirst(useJobWords ? box?.value || "" : "", box?.defaultValue || "",
      box?.dataset.ownWords || "").slice(0, 16);
    rec.wordHeaders = {"X-Job-Words": encodeURIComponent(JSON.stringify(words))};
    this.lastWordHeaders = {...rec.wordHeaders};
    if (!useJobWords) rec.wordHeaders["X-Interview-Phase"] = "welcome";
    rec.early = continuous ? this.openMic?.handOver() : null;
    if (continuous && this.yourVoice) rec.voices = new TurnVoices(this.yourVoice, piece => this.hearOther(rec, piece));
    this.recording = rec;
    try {
      // A slow speaker clock can repeat or drop microphone samples. Give capture its own clock.
      let input = this.audio;
      if (continuous && this.room.dataset.fastTurns === "1" && "setSinkId" in AudioContext.prototype) {
        try {
          // The echo filter gives 10 ms at a time. With a smaller buffer a third of the sound is lost.
          this.inputAudio ??= new AudioContext({sinkId:{type:"none"}, sampleRate:this.audio.sampleRate, latencyHint:"playback"});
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
          if (data === "checked") {
            if (rec.checkEnd === rec.lastVoiceAt && !rec.finishing && !rec.cancelled) {
              rec.autoStopped = true;
              queueMicrotask(autoStop);
            }
            rec.checkEnd = null;
            return;
          }
          if (rec.early) this.startWithEarlyWords(rec);
          if (rec.count < this.audio.sampleRate * 90) {
            rec.chunks.push(data);
            rec.count += data.length;
            this.keepRecent(rec, data);
            if (rec.finishing || rec.autoStopped) {
              this.checkFinalSamples(rec, data);
              return;
            }
            if (document.getElementById("auto-turn")?.checked && !rec.finishing && !rec.autoStopped) {
              const rate = this.audio.sampleRate;
              // A soft syllable can last less than one microphone buffer.
              const followVoice = rec.started && continuous && this.room.dataset.fastTurns === "1";
              const windowSize = followVoice ? Math.round(rate * .01) : data.length;
              const powerLimit = followVoice ? this.speechPowerLimit(rec, data, rate) : .00022;
              const voicedUntil = followVoice ? this.lastSpokenSample(rec, data, windowSize, powerLimit)
                : this.lastVoiceSample(data, windowSize, powerLimit);
              const power = data.reduce((sum, sample) => sum + sample * sample, 0) / data.length;
              if (!rec.started) rec.before = [...(rec.before || []), power].slice(-50);
              if (!voicedUntil && continuous) {
                rec.noisePower = rec.noisePower === undefined ? power : .9 * rec.noisePower + .1 * power;
              }
              rec.voices?.hear(data, Boolean(voicedUntil), rate);
              if (voicedUntil && !rec.voices?.isIgnoring) {
                rec.preview?.controller.abort();
                rec.preview = null;
                rec.voiced = (rec.voiced || 0) + data.length;
                rec.lastSound = rec.count - data.length + voicedUntil;
                rec.lastVoiceAt = performance.now() - 1000 * (data.length - voicedUntil) / rate;
                if (rec.voiced > rate * (continuous ? .12 : .22) && (!continuous || this.soundsLikeVoice(rec))) rec.started = true;
              } else if (continuous && !rec.started && rec.count - rec.lastSound > rate * .12) {
                rec.voiced = 0;
              }
              // Keep about one second before the start, so a short first word ("So", "I") stays in the answer.
              if (continuous && !rec.started && rec.chunks.length > Math.ceil((rec.voices?.timesOther ? YourVoice.SECONDS_BEFORE_TURN : 1) * this.audio.sampleRate / 2048)) {
                const removed = rec.chunks.shift().length;
                rec.count -= removed;
                rec.lastSound = Math.max(0,(rec.lastSound || 0)-removed);
              }
              const quick = continuous && this.room.dataset.fastTurns === "1" && !document.getElementById("long-pauses")?.checked;
              const quietSeconds = quick ? (this.room.dataset.turnEnd ? .4 : 1.5) : continuous ? 3 : 1.8;
              const quietFor = rec.count - rec.lastSound;
              if (continuous && this.room.dataset.fastTurns === "1" && rec.started && !rec.preview &&
                  quietFor > rate * .2 && this.room.dataset.dialogue)
                this.prepareAnswer(rec);
              if (rec.started && rec.checkEnd == null && !rec.voices?.mayBeYouAgain() && quietFor > rate * quietSeconds &&
                  this.turnIsOver(rec, quietFor / rate, quietSeconds)) {
                rec.checkEnd = rec.lastVoiceAt;
                rec.node.port.postMessage("check");
              }
              if (continuous && this.noNewWords(rec, quick)) {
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

  // You spoke before Robin was quiet. Those words are the start of this turn.
  startWithEarlyWords(rec) {
    const early = rec.early;
    rec.early = null;
    // When Robin knows you, the talk of other people is not the start of your turn.
    if (this.yourVoice?.isKnown && !early.isYours) early.chunks = early.chunks.slice(-Math.ceil(this.audio.sampleRate / 2048));
    rec.robinLines = early.mayBeEcho ? early.robinLines : "";
    this.openMic.endHandOver();
    // A sound without words can be a fan. Then the turn starts later, with your voice.
    rec.started = Boolean(early.wanted);
    if (rec.voices && early.isYours) Object.assign(rec.voices, {wasYou:true, yoursEndedAt:performance.now(), yours:new Set(early.chunks)});
    rec.before = early.roomPowers;
    rec.lastSound = 0;
    const rate = this.audio.sampleRate, windowSize = Math.round(rate * .01);
    for (const chunk of early.chunks) {
      const voicedUntil = this.lastSpokenSample(rec, chunk, windowSize, this.speechPowerLimit(rec, chunk, rate));
      if (voicedUntil) rec.lastSound = rec.count + voicedUntil;
      rec.chunks.push(chunk);
      rec.count += chunk.length;
      this.keepRecent(rec, chunk);
    }
    rec.lastVoiceAt = performance.now() - 1000 * (rec.count - rec.lastSound) / rate;
  }

  keepRecent(rec, data) {
    rec.recent ??= [];
    rec.recentCount = (rec.recentCount || 0) + data.length;
    rec.recent.push(data);
    while (rec.recentCount - rec.recent[0].length >= this.audio.sampleRate * 8) rec.recentCount -= rec.recent.shift().length;
  }

  checkFinalSamples(rec, data) {
    if (!rec.preview) return;
    const rate = this.audio.sampleRate;
    if (!rec.voices?.isIgnoring && this.lastVoiceSample(data, Math.round(rate * .01), this.speechPowerLimit(rec, data, rate))) {
      rec.preview.controller.abort();
      rec.preview = null;
    }
  }

  // Prepare a possible answer during a pause. Audio still goes to the mic until we commit.
  prepareAnswer(rec) {
    const preview = {at:rec.lastVoiceAt, controller:new AbortController(), timesOther:rec.voices?.timesOther};
    rec.preview = preview;
    const pcm = this.pcm(this.onlyYou(rec, rec.chunks));
    const tail = this.readClip({...rec, controller:preview.controller}, pcm);
    preview.text = Promise.all([...rec.segments, tail]).then(parts => {
      const text = parts.filter(Boolean).join(" ");
      if (text && !rec.cancelled && rec.preview === preview && !rec.finishing) {
        this.room.dispatchEvent(new CustomEvent("voice-preview", {detail:{preview, text}}));
      }
      return text;
    }).catch(() => "");
  }

  // Typing or a changing fan can hide the silence after an answer. Then the live words show the end.
  noteLiveWords(rec, text, sentAt) {
    if (text && text !== rec.liveText) {
      rec.lastNewWords = sentAt;
      rec.liveText = text;
    }
    rec.lastLiveReply = sentAt;
  }

  noNewWords(rec, quick) {
    if (!rec.lastNewWords) return false;
    if (this.isStillLoud(rec)) rec.lastNewWords = performance.now();
    return rec.lastLiveReply - rec.lastNewWords >= (quick ? 5000 : 8000);
  }

  // The live reader can miss words. A sound as loud as your voice means that you still speak.
  isStillLoud(rec) {
    return this.middle(rec.lastSecond || []) > (rec.voice || 0) * .3;
  }

  turnIsOver(rec, quietSeconds, normalPause) {
    const url = this.room.dataset.turnEnd;
    if (!rec.continuous) return true;
    if (!url) return quietSeconds >= Math.max(2, normalPause);
    const quick = normalPause < 3;
    if (rec.turnCheck?.at !== rec.lastVoiceAt || !rec.turnCheck) {
      const check = {at:rec.lastVoiceAt, chance:0};
      rec.turnCheck = check;
      fetch(url, {method:"POST", body:this.pcm(this.onlyYou(rec, rec.recent)), signal:rec.controller.signal,
        headers:{"Content-Type":"application/octet-stream","X-Room-Token":this.room.dataset.token}})
        .then(response => response.ok ? response.json() : {complete:0})
        .then(result => { check.chance = result.complete; })
        .catch(() => {});
    }
    const confident = rec.turnCheck.chance >= .85;
    const pauses = this.openMic?.stream ? this.quickPauses : this.pauses;
    const hold = quick ? (confident ? pauses.sure : pauses.unsure) : (confident ? 3 : 5);
    return quietSeconds >= hold;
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
    if (rec.started && rec.count >= rate * 5 && rec.quietSamples >= rate * .22) return true;
    const gap = rec.count >= rate * 12 ? .08 : .25;
    const boundary = rec.lastStrong ?? rec.lastSound;
    const quietFor = rec.count - boundary;
    const newBreak = quietFor >= rate * gap && quietFor - data.length < rate * gap;
    return rec.count >= rate * 8 && (newBreak || rec.count >= rate * 80);
  }

  sendLiveWords(rec) {
    const recordingId = rec.recordingId;
    const sentAt = performance.now();
    rec.pending = this.livePart(rec, "more").then(text => {
      if (this.recording !== rec || rec.recordingId !== recordingId || rec.finishing) return;
      this.noteLiveWords(rec, text, sentAt);
      if (!text) return;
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
    const chunks = rec.chunks;
    rec.chunks = [];
    rec.lastSound -= rec.count;
    if (rec.lastStrong !== undefined) rec.lastStrong -= rec.count;
    rec.count = 0;
    rec.quietSamples = 0;
    const read = () => {
      const pcm = this.pcm(this.onlyYou(rec, chunks));
      rec.voices?.forgetChunks(chunks);
      this.keepLoudness(rec, pcm);
      if (rec.keepClip) rec.replayParts.push(pcm);
      return this.finishSegment(rec, finishLive ? segment : null, pcm);
    };
    // Other people talk: first find out which part is you.
    const reading = (rec.voices?.isBusyRoom ? rec.voices.checks.then(read) : read()).catch(() => { rec.segmentError = true; return ""; });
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
      // The live reader also heard the other people. Then read only your part again.
      if (rec.voices?.isBusyRoom) this.discardLive(segment);
      else try {
        const words = await this.livePart(segment, "end");
        if (words) return words;
      } catch { this.discardLive(segment); }
    }
    if (rec.cancelled || (rec.voices?.isBusyRoom && new Int16Array(pcm).every(sample => sample === 0))) return "";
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
    await rec.voices?.checks;
    if (rec.keepClip) {
      const pcm=this.pcm(this.onlyYou(rec, rec.chunks));
      if (pcm.byteLength || rec.replayParts.length) this.room.dispatchEvent(new CustomEvent("practice-clip",{detail:this.wave([...rec.replayParts, pcm])}));
    }
    try {
      if (rec.voices?.isBusyRoom && !rec.voices.wasYou && !rec.voices.doubtful) return "";
      const pcm = this.pcm(this.onlyYou(rec, rec.chunks));
      this.keepLoudness(rec, pcm);
      this.spoke = rec.loudness?.length && !rec.voices?.isBusyRoom ? VoiceMeasure.from(rec.loudness) : null;
      if (rec.autoStopped && rec.preview && rec.preview.at === rec.lastVoiceAt && !rec.segmentError && rec.preview.timesOther === rec.voices?.timesOther) {
        const ready = await rec.preview.text;
        if (ready && !rec.cancelled && !rec.segmentError) {
          Promise.resolve(rec.pending).then(() => this.discardLive(rec));
          return this.withoutRobin(rec, ready);
        }
      }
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
      return this.withoutRobin(rec, words.filter(Boolean).join(" "));
    } finally {
      if (this.transcribing === rec) {this.transcribing = null;this.status(rec.continuous ? "Your turn" : "Check your words");}
    }
  }

  // For the speed and the pauses in your report. The other pages do not load that script.
  keepLoudness(rec, pcm) {
    if (typeof VoiceMeasure !== "undefined" && this.room.dataset.howYouSpeak) rec.loudness = [...(rec.loudness || []), ...VoiceMeasure.loudness(pcm)];
  }

  onlyYou(rec, chunks) { return rec.voices?.onlyYou(chunks, this.audio.sampleRate) || chunks; }

  // Another person speaks. The turn goes on as if that sound was not there.
  hearOther(rec, piece) {
    if (this.recording !== rec || rec.finishing || rec.autoStopped) return;
    rec.preview?.controller.abort();
    rec.preview = null;
    if (!rec.voices.wasYou) return this.waitForYou(rec);
    rec.lastVoiceAt = Math.min(rec.lastVoiceAt, rec.voices.yoursEndedAt);
    rec.lastSound = rec.count - (performance.now() - rec.lastVoiceAt) / 1000 * this.audio.sampleRate;
  }

  // Only other people spoke until now, so your turn did not start.
  waitForYou(rec) {
    this.discardLive(rec);
    rec.voices.startAgain();
    Object.assign(rec, {started:false, voiced:0, chunks:rec.chunks.slice(-Math.ceil(YourVoice.SECONDS_BEFORE_TURN * this.audio.sampleRate / 2048)), segments:[], sent:0, nextPart:0,
      recordingId:crypto.randomUUID(), pending:null, lastNewWords:0, liveText:""});
    rec.count = rec.chunks.reduce((sum, chunk) => sum + chunk.length, 0);
    rec.lastSound = 0;
    document.getElementById("live-caption").hidden = true;
    this.room.dispatchEvent(new Event("other-voice"));
  }

  // The first sentences can be Robin's own voice from the speaker.
  withoutRobin(rec, words) {
    if (!rec.robinLines) return words;
    const sentences = words.split(/(?<=[.?!])\s+/);
    while (sentences.length && OpenMic.isEcho(sentences[0], rec.robinLines)) sentences.shift();
    return sentences.join(" ");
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
