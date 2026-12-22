"use strict";

// Hears you while Robin thinks or speaks. The browser takes Robin's own sound out of this microphone.
class OpenMic {
  static LISTENING_WORDS = new Set(("uh huh um ah oh aha yeah yes yep yup okay ok right sure cool nice wow great good true " +
    "exactly interesting i see got it").split(" "));
  static ASKS_TO_STOP = new Set("stop wait no hey robin sorry pause hold but actually what why how".split(" "));
  static TO_ROBIN = new Set("stop wait hey robin sorry pause hold what".split(" "));
  static SECONDS_BEFORE_SPEECH = .7;
  static QUIET_AT_THE_END = .6;
  static LOWEST_LIMIT = .00002;
  // The browser needs a moment to learn the echo of a new line.
  static ECHO_MS = 2000;
  static ECHO_MATCH = .3;
  // When you go on speaking in Robin's first moment, your turn was not over.
  static JUST_STARTED_MS = 1200;
  static LONGEST_WAIT_MS = 2500;
  static FIRST_WORDS_MS = 2000;
  static BUFFERS_TO_LEARN_THE_ROOM = 20;

  static wordsIn(text) { return text.toLowerCase().replace(/[’']/g, "").split(/[^\p{L}\p{N}]+/u).filter(Boolean); }

  // Most words are also in Robin's line, in the same order: it is her own voice from the speaker.
  static isEcho(text, robinLine) {
    const words = OpenMic.wordsIn(text), robin = OpenMic.wordsIn(robinLine);
    let place = 0, same = 0;
    for (const word of words) {
      const found = robin.indexOf(word, place);
      if (found < 0 || (same && found > place + 2)) continue;
      place = found + 1;
      same++;
    }
    return words.length >= 2 && same >= words.length * .7;
  }

  static joined(chunks) {
    const sound = new Float32Array(chunks.reduce((sum, chunk) => sum + chunk.length, 0));
    chunks.forEach((chunk, place) => sound.set(chunk, place * chunks[0].length));
    return sound;
  }

  // Fewer samples, and the change between them: that is enough to compare two sounds, and fast.
  static outline(samples, step) {
    const small = new Float32Array(Math.floor(samples.length / step));
    for (let i = 0; i < small.length; i++) {
      for (let j = 0; j < step; j++) small[i] += samples[i * step + j];
    }
    return small.map((value, i) => i ? value - small[i - 1] : 0);
  }

  // An echo is a copy of Robin's sound that comes a little later. Gives 0 (another sound) to 1 (the same sound).
  static sameSound(mic, robin) {
    let best = 0, micPower = 0, robinPower = 0;
    for (const value of mic) micPower += value * value;
    for (let i = 0; i < mic.length - 1; i++) robinPower += robin[i] * robin[i];
    for (let start = 0; start + mic.length <= robin.length; start++) {
      robinPower += robin[start + mic.length - 1] ** 2;
      let together = 0;
      for (let i = 0; i < mic.length; i++) together += mic[i] * robin[start + i];
      if (robinPower > 1e-6) best = Math.max(best, Math.abs(together) / Math.sqrt(micPower * robinPower + 1e-12));
      robinPower -= robin[start] ** 2;
    }
    return best;
  }

  static isListeningSound(text) { return OpenMic.wordsIn(text).every(word => OpenMic.LISTENING_WORDS.has(word) || /^[mh]+$/.test(word)); }

  // "Mm-hm" and "okay" show that you listen. Other words mean that you want to speak.
  static wantsToSpeak(text, isWhole) {
    const words = OpenMic.wordsIn(text);
    if (!words.length || OpenMic.isListeningSound(text)) return false;
    return isWhole || words.length >= 2 || OpenMic.ASKS_TO_STOP.has(words[0]);
  }

  // "Sorry, what?" is for Robin. It is not the rest of your answer.
  static isTurnGoingOn(speech, robinHeardAt) {
    const isForRobin = OpenMic.TO_ROBIN.has(OpenMic.wordsIn(speech.text)[0]);
    return !isForRobin && (!robinHeardAt || speech.startedAt - robinHeardAt < OpenMic.JUST_STARTED_MS);
  }

  constructor(media, isOpen, onSpeech) {
    this.media = media;
    this.isOpen = isOpen;
    this.onSpeech = onSpeech;
    this.on = false;
    this.powers = [];
    this.forget();
  }

  // The call has one microphone. It stays on between your turns.
  async open() {
    this.on = true;
    if (this.opening || !this.media.room.dataset.worklet) return;
    if (this.stream && this.stream === this.media.turnStream) {
      this.stream.getAudioTracks().forEach(track => { track.enabled = true; });
      return;
    }
    this.opening = true;
    try {
      await this.media.unlock();
      const stream = await this.media.handsFreeStream();
      this.rate = this.media.audio.sampleRate;
      this.audio ??= new AudioContext({sinkId:{type:"none"}, sampleRate:this.rate});
      await this.audio.audioWorklet.addModule(this.media.room.dataset.worklet);
      this.source?.disconnect();
      this.node = new AudioWorkletNode(this.audio, "mic-input");
      this.node.port.onmessage = ({data}) => { if (this.on && typeof data !== "string") this.hear(data); };
      this.source = this.audio.createMediaStreamSource(stream);
      this.source.connect(this.node).connect(this.audio.destination);
      this.stream = stream;
    } catch {
      // Without it the call still works. You then wait for Robin, or use the Interrupt button.
    }
    this.opening = false;
  }

  close() {
    this.on = false;
    this.media.turnStream?.getAudioTracks().forEach(track => { track.enabled = false; });
    this.letGo();
    this.forget();
  }

  forget() {
    this.recent = [];
    this.loud = [];
    this.speech = null;
  }

  hear(data) {
    if (this.handedOver) return this.handedOver.chunks.push(data);
    const power = data.reduce((sum, value) => sum + value * value, 0) / data.length;
    this.powers = [...this.powers, power].slice(-60);
    if (!this.isOpen()) return this.speech ? this.letGo() : this.forget();
    const isLoud = power > this.limit();
    this.loud = [...this.loud, isLoud].slice(-6);
    if (this.speech) return this.goOn(data, isLoud);
    this.recent.push(data);
    if (this.recent.length > OpenMic.SECONDS_BEFORE_SPEECH * this.rate / data.length) this.recent.shift();
    if (this.powers.length < OpenMic.BUFFERS_TO_LEARN_THE_ROOM) return;
    if (this.loud.filter(Boolean).length >= 4 && !this.isEchoStart()) this.startSpeech();
  }

  isEchoStart() { return this.lineAge() < OpenMic.ECHO_MS && this.isEchoOfRobin({sound:OpenMic.joined(this.recent.slice(-8)), secondsAgo:0}); }

  lineAge() { return this.media.playing || this.media.videoUrl ? performance.now() - this.media.lineStartedAt : Infinity; }

  // The quiet moments of the last seconds are the room, for example a fan. Your voice is much louder than that.
  limit() {
    const powers = [...this.powers].sort((a, b) => a - b);
    return Math.max(OpenMic.LOWEST_LIMIT, (powers[Math.floor(powers.length * .2)] || 0) * 8);
  }

  startSpeech() {
    this.speech = {chunks:this.recent, sent:0, nextPart:0, recordingId:crypto.randomUUID(), controller:new AbortController(),
      startedAt:performance.now(), quiet:0, mayBeEcho:this.lineAge() < OpenMic.ECHO_MS, robinLines:this.media.lastLines(), roomPowers:this.powers.slice(0, -6), wordHeaders:this.media.lastWordHeaders || {}};
    this.recent = [];
    this.media.setVolume(.3);
    this.readWords();
  }

  goOn(data, isLoud) {
    const speech = this.speech;
    speech.chunks.push(data);
    speech.quiet = isLoud ? 0 : speech.quiet + data.length;
    if (!speech.wanted && !speech.ending && speech.quiet > OpenMic.QUIET_AT_THE_END * this.rate) return this.readWholeSpeech();
    this.readWords();
  }

  async readWords() {
    const speech = this.speech;
    if (!this.media.room.dataset.live || speech.reading || speech.ending || speech.wanted) return;
    speech.reading = this.media.livePart(speech, "more").catch(() => "");
    const text = await speech.reading;
    speech.reading = null;
    if (speech === this.speech && !speech.ending) this.decide(text, false);
  }

  async readWholeSpeech() {
    const speech = this.speech;
    speech.ending = true;
    await speech.reading;
    const read = this.media.room.dataset.live ? this.media.livePart(speech, "end") : this.media.readClip(speech, this.media.pcm(speech.chunks));
    const text = await read.catch(() => "");
    speech.nextPart = 0;
    if (speech === this.speech) this.decide(text, true);
  }

  decide(text, isWhole) {
    if (this.speech.wanted) return;
    this.speech.text = text;
    // After her line, "yeah" is an answer too.
    // Over her voice "yeah, right" can sound like any single word, so one unknown word does not stop her.
    const isMeant = this.speech.lineEnded ? OpenMic.wordsIn(text).length > 0
      : OpenMic.wantsToSpeak(text, isWhole && this.lineAge() === Infinity);
    if (isMeant && !this.isRobin(text)) {
      this.speech.wanted = true;
      this.media.discardLive(this.speech);
      if (this.onSpeech({text, startedAt:this.speech.startedAt}) === false) this.letGo();
    } else if (isWhole) this.letGo();
  }

  isRobin(text) {
    const {mayBeEcho, robinLines, chunks} = this.speech;
    return (mayBeEcho && OpenMic.isEcho(text, robinLines)) || this.loudPartsAreEcho(chunks, OpenMic.wordsIn(text).some(word => OpenMic.TO_ROBIN.has(word)));
  }

  // Half a second at a time, the newest first. If the newest loud part is Robin, you do not speak now.
  // After "stop" or "wait" one loud part that is not Robin is enough.
  loudPartsAreEcho(chunks, asksToStop) {
    const size = Math.ceil(this.rate / 2 / chunks[0].length);
    const parts = [];
    for (let end = chunks.length; end > 0; end -= size) {
      const sound = OpenMic.joined(chunks.slice(Math.max(0, end - size), end));
      parts.push({sound, power:sound.reduce((sum, value) => sum + value * value, 0) / sound.length,
        secondsAgo:(chunks.length - end) * chunks[0].length / this.rate});
    }
    const loudest = Math.max(...parts.map(part => part.power));
    if (asksToStop) return parts.filter(part => part.power > loudest / 4).every(part => this.isEchoOfRobin(part));
    return this.isEchoOfRobin(parts.find(part => part.power > OpenMic.LOWEST_LIMIT) || parts[0]);
  }

  isEchoOfRobin({sound, secondsAgo}) {
    const step = Math.round(this.rate / 4000);
    const robin = this.media.robinSound(secondsAgo + sound.length / this.rate + .7, secondsAgo);
    return OpenMic.sameSound(OpenMic.outline(sound, step), OpenMic.outline(robin, step)) > OpenMic.ECHO_MATCH;
  }

  // It was not for Robin, for example "mm-hm" or a cough. She goes on.
  letGo() {
    if (this.speech) {
      this.speech.controller.abort();
      this.media.discardLive(this.speech);
    }
    this.speech = null;
    this.loud = [];
    this.media.setVolume(1);
  }

  // Robin does not start to speak while you speak. A sound that has no words after a moment is not you.
  async untilQuiet() {
    const until = performance.now() + OpenMic.LONGEST_WAIT_MS;
    const mayBeYou = () => this.speech && (this.speech.text || performance.now() - this.speech.startedAt < OpenMic.FIRST_WORDS_MS);
    while (mayBeYou() && performance.now() < until) await new Promise(resolve => setTimeout(resolve, 40));
  }

  // Your turn starts. It gets the words that you already said, and new sound until its own microphone runs.
  handOver() {
    const speech = this.speech;
    this.forget();
    if (!speech) return null;
    if (!speech.wanted) this.media.discardLive(speech);
    this.handedOver = speech;
    return speech;
  }

  endHandOver() { this.handedOver = null; }
}
