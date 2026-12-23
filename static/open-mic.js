"use strict";

// Finds Robin's own voice in the microphone. On a loud speaker the browser's echo filter lets pieces of it through.
// Her voice always comes back after the same time. When that time is known, also a weak or broken echo is clear.
class EchoFinder {
  static SAMPLES_PER_SECOND = 4000;
  static SHORTEST_DELAY = .05;
  static LONGEST_DELAY = .75;
  static NEAR = .02;
  // Two different real voices are at most about .1 alike at one delay.
  static MATCH = .1;
  static MATCH_WITHOUT_DELAY = .3;
  static ENOUGH_VOTES = .2;
  static ONE_CLEAR_VOTE = .24;
  static MOST_VOTES = 20;
  static FIRST_VOTES = 3;

  constructor(rate) {
    this.step = Math.round(rate / EchoFinder.SAMPLES_PER_SECOND);
    this.near = EchoFinder.NEAR * EchoFinder.SAMPLES_PER_SECOND;
    this.votes = [];
    this.usualScore = 0;
    this.delay = null;
  }

  // Fewer samples, and the change between them: that is enough to compare two sounds, and fast.
  outline(samples) {
    const small = new Float32Array(Math.floor(samples.length / this.step));
    for (let i = 0; i < small.length; i++) {
      for (let j = 0; j < this.step; j++) small[i] += samples[i * this.step + j];
    }
    return small.map((value, i) => i ? value - small[i - 1] : 0);
  }

  // How much the microphone sounds like Robin some time ago, for each delay: 0 (another sound) to 1 (the same sound).
  // Robin's sound starts earlier than the microphone's sound and ends in the same moment.
  // A moment when she is almost silent cannot be the source of a loud sound, so it gets a low score.
  static sameness(mic, robin, from = 0, to = robin.length - mic.length) {
    const longest = robin.length - mic.length, scores = new Float32Array(longest + 1);
    const power = sound => sound.reduce((sum, value) => sum + value * value, 0);
    const micPower = power(mic), usualPower = power(robin) * mic.length / robin.length;
    if (usualPower < 1e-6) return scores;
    for (let delay = Math.max(0, from); delay <= Math.min(longest, to); delay++) {
      const start = longest - delay;
      let together = 0, robinPower = 0;
      for (let i = 0; i < mic.length; i++) {
        together += mic[i] * robin[start + i];
        robinPower += robin[start + i] * robin[start + i];
      }
      scores[delay] = Math.abs(together) / Math.sqrt(micPower * Math.max(robinPower, usualPower) + 1e-12);
    }
    return scores;
  }

  // Each loud piece of her line votes for one delay. Votes from another voice do not agree with each other.
  learn(mic, robin) {
    const scores = EchoFinder.sameness(this.outline(mic), this.outline(robin), EchoFinder.SHORTEST_DELAY * EchoFinder.SAMPLES_PER_SECOND);
    const score = Math.max(...scores);
    if (!score) return;
    this.votes = [...this.votes, {delay:scores.indexOf(score), score}].slice(-EchoFinder.MOST_VOTES);
    const agreeing = this.votes.map(({delay}) => this.votes.filter(vote => Math.abs(vote.delay - delay) < this.near));
    const support = agreeing.map(votes => votes.reduce((sum, vote) => sum + vote.score, 0));
    const winner = support.indexOf(Math.max(...support));
    const enough = agreeing[winner].length > 1 ? EchoFinder.ENOUGH_VOTES : EchoFinder.ONE_CLEAR_VOTE;
    if (support[winner] <= enough) return;
    this.delay = this.votes[winner].delay;
    this.usualScore = support[winner] / agreeing[winner].length;
  }

  // With headphones there is no echo and no known delay. Then some loud pieces are enough.
  get isReady() { return this.delay !== null || this.votes.length >= EchoFinder.FIRST_VOTES; }

  isEcho(mic, robin) {
    const scores = this.delay === null ? EchoFinder.sameness(this.outline(mic), this.outline(robin))
      : EchoFinder.sameness(this.outline(mic), this.outline(robin), this.delay - this.near, this.delay + this.near);
    const best = Math.max(...scores);
    // Your voice together with her echo is less alike than her echo alone.
    const limit = this.delay === null ? EchoFinder.MATCH_WITHOUT_DELAY : Math.max(EchoFinder.MATCH, this.usualScore / 2);
    return {surely:best > Math.max(EchoFinder.MATCH_WITHOUT_DELAY, this.usualScore * .65), maybe:best > limit};
  }
}

// Hears you while Robin thinks or speaks. The browser takes Robin's own sound out of this microphone.
class OpenMic {
  static LISTENING_WORDS = new Set(("uh huh um ah oh aha yeah yes yep yup okay ok right sure cool nice wow great good true " +
    "exactly interesting i see got it").split(" "));
  static ASKS_TO_STOP = new Set("stop wait no hey robin sorry pause hold but actually what why how".split(" "));
  static TO_ROBIN = new Set("stop wait hey robin sorry pause hold what".split(" "));
  static ALWAYS_YOU = new Set("stop wait robin sorry pause hold".split(" "));
  static SECONDS_BEFORE_SPEECH = .7;
  static SECONDS_BETWEEN_CHECKS = .3;
  static QUIET_AT_THE_END = .6;
  static LOWEST_LIMIT = .00002;
  // The browser needs a moment to learn the echo of a new line.
  static ECHO_MS = 2000;
  // When you go on speaking in Robin's first moment, your turn was not over.
  static JUST_STARTED_MS = 1200;
  static LONGEST_WAIT_MS = 2500;
  static FIRST_WORDS_MS = 2000;
  static BUFFERS_TO_LEARN_THE_ROOM = 20;
  static BUFFERS_TO_REMEMBER_THE_ROOM = 240;
  static BUFFERS_AFTER_A_LINE = 10;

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
    this.roomPowers = [];
    this.quietBuffers = 0;
    this.buffers = 0;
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
      this.audio ??= new AudioContext({sinkId:{type:"none"}, sampleRate:this.rate, latencyHint:"playback"});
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
    this.heardAt = performance.now();
    if (this.handedOver) return this.handedOver.chunks.push(data);
    const power = data.reduce((sum, value) => sum + value * value, 0) / data.length;
    this.powers = [...this.powers, power].slice(-60);
    this.noteRoom(power);
    if (!this.isOpen()) return this.speech ? this.letGo() : this.forget();
    const isLoud = power > this.limit();
    this.loud = [...this.loud, isLoud].slice(-6);
    if (this.speech) return this.goOn(data, isLoud);
    this.recent.push(data);
    if (this.recent.length > OpenMic.SECONDS_BEFORE_SPEECH * this.rate / data.length) this.recent.shift();
    this.learnEcho(this.recent);
    if (this.powers.length < OpenMic.BUFFERS_TO_LEARN_THE_ROOM) return;
    if (this.loud.filter(Boolean).length < 4) return;
    const isYou = this.isBeforeEcho(data);
    const echo = isYou || this.lineAge() === Infinity ? {} : this.compareWithRobin({sound:OpenMic.joined(this.recent.slice(-8)), secondsAgo:0});
    if (!echo.surely) this.startSpeech(isYou, echo.maybe);
  }

  // Counts the quiet since her last line. The echo filter needs a moment after her line, before it shows the room again.
  noteRoom(power) {
    const line = this.lineAge() === Infinity ? null : this.media.lineStartedAt;
    if (this.line && line !== this.line) this.quietBuffers = 0;
    this.line = line;
    if (line !== null) return;
    this.quietBuffers++;
    if (this.quietBuffers > OpenMic.BUFFERS_AFTER_A_LINE) this.roomPowers = [...this.roomPowers, power].slice(-OpenMic.BUFFERS_TO_REMEMBER_THE_ROOM);
  }

  // Her sound needs a moment to come back from the speaker. A sound that is loud before that moment is you.
  isBeforeEcho(data) {
    const wasQuiet = this.quietBuffers * data.length / this.rate > EchoFinder.LONGEST_DELAY;
    const bufferMs = data.length / this.rate * 1000, echoMs = this.echo?.delay ? this.echo.delay / 4 : 50;
    const loudSinceMs = this.lineAge() - 4 * bufferMs;
    return wasQuiet && (this.lineAge() === Infinity || loudSinceMs < echoMs - 2 * bufferMs);
  }

  get knowsYou() { return Boolean(this.media.yourVoice?.isKnown); }

  lineAge() { return this.media.playing || this.media.videoUrl ? performance.now() - this.media.lineStartedAt : Infinity; }

  // The quiet moments of the last seconds are the room, for example a fan. Your voice is much louder than that.
  limit() {
    const powers = [...this.powers].sort((a, b) => a - b);
    const limit = Math.max(OpenMic.LOWEST_LIMIT, (powers[Math.floor(powers.length * .2)] || 0) * 8, this.roomPower() * 4);
    // When people talk around you, the room is loud. Then your own usual volume is enough.
    return this.knowsYou ? Math.min(limit, Math.max(OpenMic.LOWEST_LIMIT, this.media.yourVoice.power / 6)) : limit;
  }

  // The echo filter also makes a fan quieter, but only while Robin speaks. So measure the room while she is quiet.
  roomPower() {
    const powers = [...this.roomPowers].sort((a, b) => a - b);
    return powers[Math.floor(powers.length * .1)] || 0;
  }

  // Your turn starts with this room level. While she speaks, the microphone shows a room that is too quiet.
  roomBefore() {
    return this.roomPowers.length >= OpenMic.BUFFERS_TO_LEARN_THE_ROOM ? this.roomPowers.slice(-60) : this.powers.slice(0, -6);
  }

  // Half a second of loud sound at a time, while she speaks.
  learnEcho(chunks) {
    const buffers = Math.ceil(this.rate / 2 / chunks[0].length);
    if (++this.buffers < buffers || this.lineAge() === Infinity || chunks.length < buffers || this.loud.filter(Boolean).length < 4) return;
    this.buffers = 0;
    const sound = OpenMic.joined(chunks.slice(-buffers));
    this.echo ??= new EchoFinder(this.rate);
    this.echo.learn(sound, this.robinBefore(sound, 0));
  }

  startSpeech(isYou, mayBeRobin) {
    this.speech = {isYou, chunks:this.recent, sent:0, nextPart:0, recordingId:crypto.randomUUID(), controller:new AbortController(),
      startedAt:performance.now(), quiet:0, mayBeEcho:this.lineAge() < OpenMic.ECHO_MS, robinLines:this.media.lastLines(), roomPowers:this.roomBefore(), wordHeaders:this.media.lastWordHeaders || {}};
    this.recent = [];
    // The echo filter damages your voice while Robin is loud. So she waits for the voice check only when other people are here.
    const isAlone = !this.media.yourVoice?.otherPowers.length;
    if (!mayBeRobin && isAlone) this.media.setVolume(.3);
    this.readWords();
  }

  // Is this you or another person? Robin gets quieter only for you.
  // While she speaks, the echo filter changes your voice. So "no" from the voice check is no proof, and the volume helps.
  async checkVoice() {
    const speech = this.speech, newest = this.newestLoudChunks(), voice = this.media.yourVoice;
    const seconds = newest.length * newest[0]?.length / this.rate;
    if (!this.isTimeToCheck(newest, seconds)) return;
    speech.checkedAt = speech.chunks.length;
    speech.lastChecked = newest.at(-1);
    speech.isYourVolume = voice.isYourVolume(newest);
    if (speech.isYourVolume) this.media.setVolume(.3);
    speech.checking = voice.read(newest);
    const piece = await speech.checking;
    speech.checking = null;
    if (speech !== this.speech) return;
    speech.checkFailed = !piece;
    if (!piece) return;
    speech.isYourVoice = this.isSureVoice(piece);
    speech.voiceSeconds = seconds;
    if (speech.isYourVoice) this.media.setVolume(.3);
    if (speech.isYourVoice || speech.isYourVolume) {
      if (speech.text && !speech.ending) this.decide(speech.text, false);
    } else if (speech.isYourVoice === false) this.refuseVoice(newest, seconds);
  }

  newestLoudChunks() {
    const {chunks} = this.speech, limit = this.limit() / 4;
    return chunks.slice(-Math.ceil(YourVoice.LONGEST_CHECK * this.rate / chunks[0].length)).filter(chunk => YourVoice.power(chunk) > limit);
  }

  isTimeToCheck(newest, seconds) {
    const speech = this.speech, isDone = speech.isYourVoice && speech.voiceSeconds >= YourVoice.ONE_PIECE;
    if (isDone || speech.checking || !(seconds >= YourVoice.SHORT_PIECE) || newest.at(-1) === speech.lastChecked) return false;
    return speech.ending || (speech.chunks.length - (speech.checkedAt || 0)) * newest[0].length >= OpenMic.SECONDS_BETWEEN_CHECKS * this.rate;
  }

  // Many checks in a row can give one wrong yes. So a weak yes must come again with half a second of new sound.
  // Gives true, false, or undefined when it is still open.
  isSureVoice(piece) {
    const speech = this.speech, voice = this.media.yourVoice;
    if (!voice.isYou(piece)) {
      speech.weakYesAt = undefined;
      return false;
    }
    if (voice.isYou(piece, .1)) return true;
    speech.weakYesAt ??= speech.chunks.length;
    const isNewSound = (speech.chunks.length - speech.weakYesAt) * speech.chunks[0].length >= YourVoice.SHORT_PIECE * this.rate;
    return isNewSound || undefined;
  }

  refuseVoice(newest, seconds) {
    if (this.speech.ending || seconds < YourVoice.ONE_PIECE) return;
    // You can start to speak while the other person talks. Keep the last sound, so your first words are not lost.
    const newestChunks = this.speech.chunks.slice(-Math.ceil(YourVoice.LONGEST_CHECK * this.rate / newest[0].length));
    this.letGo();
    this.recent = newestChunks;
    if (this.media.yourVoice.isNear(newest)) this.media.room.dispatchEvent(new Event("other-voice"));
  }

  goOn(data, isLoud) {
    const speech = this.speech;
    speech.chunks.push(data);
    this.learnEcho(speech.chunks);
    speech.quiet = isLoud ? 0 : speech.quiet + data.length;
    if (speech.quiet >= 2 * data.length) speech.isYou = false;
    if (this.knowsYou && !speech.wanted && !speech.ending) this.checkVoice();
    if (speech !== this.speech) return;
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
    if (this.knowsYou && speech === this.speech && text) {
      await speech.checking;
      if (speech === this.speech) await this.checkVoice();
    }
    if (speech === this.speech) this.decide(text, true);
  }

  decide(text, isWhole) {
    if (this.speech.wanted) return;
    this.speech.text = text;
    // After her line, "yeah" is an answer too.
    // Over her voice "yeah, right" can sound like any single word, so one unknown word does not stop her.
    const isMeant = this.speech.lineEnded ? OpenMic.wordsIn(text).length > 0
      : OpenMic.wantsToSpeak(text, isWhole && this.lineAge() === Infinity);
    if (isMeant && this.isYourWord(text, isWhole)) {
      this.speech.wanted = true;
      this.speech.isYours = this.knowsYou;
      this.media.discardLive(this.speech);
      if (this.onSpeech({text, startedAt:this.speech.startedAt}) === false) this.letGo();
    } else if (isWhole) this.letGo();
  }

  // Before Robin knows your voice, every voice that is not hers is you.
  isYourWord(text, isWhole) {
    const {isYourVoice, isYourVolume, voiceSeconds, checkFailed, mayBeEcho, robinLines, chunks} = this.speech;
    if (!this.knowsYou || checkFailed) return !this.isRobin(text);
    if (mayBeEcho && OpenMic.isEcho(text, robinLines)) return false;
    if (isYourVoice && voiceSeconds >= YourVoice.ONE_PIECE) return true;
    // "Stop" is too short for the voice check.
    const isShortStop = isWhole && isYourVolume === undefined && this.asksToStop(text) && this.media.yourVoice.isYourVolume(chunks);
    return Boolean(isYourVoice || isYourVolume || isShortStop) && !this.isRobin(text);
  }

  asksToStop(text) {
    const herWords = OpenMic.wordsIn(this.speech.robinLines);
    return OpenMic.wordsIn(text).slice(0, 3).some(word => OpenMic.ALWAYS_YOU.has(word) && !herWords.includes(word));
  }

  isRobin(text) {
    const {isYou, mayBeEcho, robinLines, lineEnded, chunks} = this.speech;
    if (mayBeEcho && OpenMic.isEcho(text, robinLines)) return true;
    if (isYou || this.asksToStop(text)) return false;
    // Before she knows your voice, pieces of her greeting can sound like words. So she must know her echo for sure.
    const knowsEcho = this.media.yourVoice && !this.knowsYou ? this.echo?.delay != null : this.echo?.isReady;
    const knowsHerSound = knowsEcho && this.roomPowers.length >= OpenMic.BUFFERS_TO_LEARN_THE_ROOM;
    return (this.lineAge() !== Infinity && !knowsHerSound) || this.loudPartsAreEcho(chunks, lineEnded ? 1 : 3);
  }

  // Half a second at a time, the newest first. Only the loud parts count: the others can be a fan.
  // If one of the newest loud parts is Robin, you do not speak now. After her line only the newest part counts.
  loudPartsAreEcho(chunks, partsToCheck = 3) {
    const size = Math.ceil(this.rate / 2 / chunks[0].length);
    const parts = [];
    for (let end = chunks.length; end > 0; end -= size) {
      const sound = OpenMic.joined(chunks.slice(Math.max(0, end - size), end));
      parts.push({sound, power:sound.reduce((sum, value) => sum + value * value, 0) / sound.length,
        secondsAgo:(chunks.length - end) * chunks[0].length / this.rate});
    }
    const loudest = Math.max(...parts.map(part => part.power));
    const loud = parts.filter(part => part.power > Math.min(loudest / 4, Math.max(OpenMic.LOWEST_LIMIT, this.roomPower() * 3)));
    return loud.slice(0, partsToCheck).some(part => this.compareWithRobin(part).maybe);
  }

  compareWithRobin({sound, secondsAgo}) {
    this.echo ??= new EchoFinder(this.rate);
    return this.echo.isEcho(sound, this.robinBefore(sound, secondsAgo));
  }

  // The words can come a moment after the last sound of the microphone. Robin's sound moved on in that moment.
  robinBefore(sound, secondsSinceHeard) {
    const secondsAgo = secondsSinceHeard + (performance.now() - this.heardAt) / 1000;
    return this.media.robinSound(secondsAgo + sound.length / this.rate + EchoFinder.LONGEST_DELAY, secondsAgo);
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

  // Robin does not start to speak while you speak. Her own echo and a sound without words are not you.
  async untilQuiet() {
    if (this.speech && !this.speech.isYou && this.loudPartsAreEcho(this.speech.chunks, this.speech.lineEnded ? 1 : 3)) return;
    const now = performance.now(), until = now + OpenMic.LONGEST_WAIT_MS;
    // An echo can start a speech early in her line. So after the line, the time for your first words starts now.
    const speechStart = () => this.speech.lineEnded ? now : this.speech.startedAt;
    const mayBeYou = () => this.speech && (this.speech.isYourVoice !== false || this.speech.isYourVolume) && (this.speech.text || performance.now() - speechStart() < OpenMic.FIRST_WORDS_MS);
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
