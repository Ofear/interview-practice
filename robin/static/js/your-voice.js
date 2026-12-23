"use strict";

// Robin learns your voice in your first turn. After that, other people in the room cannot stop her or answer for you.
class YourVoice {
  static ONE_PIECE = 1;
  static SHORT_PIECE = .5;
  static BREAK = .25;
  static AROUND = .3;
  static BUSY_MS = 20000;
  static LONGEST_PIECE = 3;
  // While other people talk, the page keeps this much sound from before your turn.
  static SECONDS_BEFORE_TURN = 3;
  static LONGEST_CHECK = 1.5;
  static ENOUGH_TO_LEARN = 1.4;
  static SAME_VOICE = .28;
  static SAME_QUIET_VOICE = .36;
  static SURE = .45;
  static SLOWEST_CHECK_MS = 1500;
  static WAIT_FOR_YOU_MS = 3500;
  // A sound as loud as you (up to 6 dB less), and 6 dB louder than the others, is probably you.
  static NEAR = .25;
  static ALONE = .03;
  static LOUDER = 4;
  static CLEARLY_MORE = .05;
  static MOST_TO_REMEMBER = 20;
  // A far voice is quieter than you. This is the share of your usual power (10 dB lower).
  static FAR = .1;

  static alike(one, two) { return one.reduce((sum, value, place) => sum + value * two[place], 0); }

  static power(sound) { return sound.reduce((sum, value) => sum + value * value, 0) / sound.length; }

  // The power of the loud part. A pause or one loud click does not change it.
  static loudness(chunks) {
    const powers = chunks.map(YourVoice.power).sort((a, b) => a - b);
    return powers[Math.floor(powers.length * .75)];
  }

  // A short piece says less about a voice, so the limit is lower.
  static limitFor(seconds) { return seconds < .8 ? .22 : seconds < 1.3 ? .3 : .33; }

  static middle(pieces) {
    const sum = pieces[0].numbers.map((_, place) => pieces.reduce((total, piece) => total + piece.numbers[place], 0));
    const size = Math.sqrt(YourVoice.alike(sum, sum));
    return sum.map(value => value / size);
  }

  constructor(media) {
    this.media = media;
    this.pieces = [];
    this.otherPowers = [];
    const saved = JSON.parse(media.room.dataset.yourVoice || "null");
    this.isSaved = Boolean(saved);
    if (saved) this.use([saved]);
  }

  get isKnown() { return this.pieces.length > 0; }

  use(pieces) {
    this.pieces = pieces.slice(-YourVoice.MOST_TO_REMEMBER);
    this.numbers = YourVoice.middle(this.pieces);
    this.power = pieces.map(piece => piece.power).sort((a, b) => a - b)[Math.floor(pieces.length / 2)];
    this.media.room.dispatchEvent(new Event("your-voice"));
  }

  forget() {
    this.pieces = [];
    this.otherPowers = [];
    this.numbers = null;
    this.isSaved = false;
    this.media.room.dispatchEvent(new Event("your-voice"));
  }

  // The numbers of one piece of sound, or null when the check does not work. Then the call goes on without it.
  async read(chunks) {
    const rate = this.media.audio.sampleRate, power = YourVoice.loudness(chunks);
    const seconds = chunks.filter(chunk => YourVoice.power(chunk) > power / 30).length * chunks[0].length / rate;
    try {
      const response = await this.media.post(this.media.room.dataset.voiceNumbers, this.media.pcm(chunks), true, AbortSignal.timeout(YourVoice.SLOWEST_CHECK_MS));
      return {numbers:(await response.json()).numbers, power, seconds};
    } catch { return null; }
  }

  isYou(piece, extra = 0) {
    if (!piece || !this.isKnown) return true;
    const score = YourVoice.alike(piece.numbers, this.numbers);
    if (this.robin && score < YourVoice.alike(piece.numbers, this.robin) + YourVoice.CLEARLY_MORE) return false;
    return score > YourVoice.limitFor(piece.seconds) + this.volumeDoubt(piece.power) + extra;
  }

  noteOther(piece) {
    this.otherHeardAt = performance.now();
    this.otherPowers = [...this.otherPowers, piece.power].slice(-YourVoice.MOST_TO_REMEMBER);
    this.findCloserPerson(piece);
  }

  // Robin can learn the TV when it speaks before you. The closest person is the loudest, so a much louder voice takes its place.
  findCloserPerson(piece) {
    if (this.isSaved || piece.power < this.power * YourVoice.LOUDER) return;
    this.louder = [...(this.louder || []), piece].slice(-4);
    const before = this.numbers;
    this.learn(this.louder);
    if (this.numbers === before) return;
    this.louder = [];
    this.otherPowers = [];
  }

  isNear(chunks) { return YourVoice.loudness(chunks) > this.power * YourVoice.NEAR; }

  // The closest person is the loudest. A far sound needs a better match. A sound as loud as you, and louder than the others, needs less.
  volumeDoubt(power) {
    if (power < this.power * YourVoice.FAR) return .1;
    if (power < this.power * YourVoice.NEAR) return 0;
    // Nobody else was heard: then a small doubt is no other person.
    if (!this.otherPowers.length) return -.1;
    const others = [...this.otherPowers].sort((a, b) => a - b)[Math.floor(this.otherPowers.length * .75)];
    return power > others * YourVoice.LOUDER ? -.1 : 0;
  }

  // The volume tells who you are when the voice check cannot: for a short word, and while Robin speaks.
  isYourVolume(chunks) {
    if (!this.isKnown) return false;
    const power = YourVoice.loudness(chunks);
    // Nobody else was here until now. The echo filter makes you quieter while Robin speaks, so a quiet voice can be you.
    if (!this.otherPowers.length) return power > this.power * YourVoice.ALONE;
    return power > this.power * YourVoice.NEAR && power > Math.max(...this.otherPowers) * YourVoice.LOUDER;
  }

  // Her own voice comes back from the speaker. So she must know that voice too.
  async learnRobin(samples) {
    if (this.robin || samples.length < this.media.audio.sampleRate) return;
    const line = await this.read([samples.slice(0, 3 * this.media.audio.sampleRate)]);
    this.robin ??= line?.numbers;
  }

  // The closest person is the loudest. Start with the loudest piece, then add the pieces that are like the voice so far.
  learn(pieces) {
    const [loudest, ...others] = [...pieces].sort((a, b) => b.power - a.power);
    const same = [loudest];
    for (const piece of others) {
      if (piece.power < loudest.power * YourVoice.FAR) continue;
      const limit = piece.power > loudest.power * YourVoice.NEAR ? YourVoice.SAME_VOICE : YourVoice.SAME_QUIET_VOICE;
      if (YourVoice.alike(piece.numbers, YourVoice.middle(same)) > limit) same.push(piece);
    }
    if (same.reduce((sum, piece) => sum + piece.seconds, 0) >= YourVoice.ENOUGH_TO_LEARN) this.use(same);
  }

  // More of your voice makes the numbers better. Only a clear match may change them.
  remember(piece) {
    if (piece.seconds >= .8 && YourVoice.alike(piece.numbers, this.numbers) > YourVoice.SURE) this.use([...this.pieces, piece]);
  }
}

// Follows one turn piece by piece: which parts are you, and which parts are other people.
class TurnVoices {
  constructor(yourVoice, onOther) {
    this.yourVoice = yourVoice;
    this.onOther = onOther;
    // In the turn in which Robin learns your voice, a louder voice can still replace the first one.
    this.isLearning = !yourVoice.isKnown;
    this.learned = [];
    this.checks = Promise.resolve();
    this.queue = [];
    this.timesOther = 0;
    this.startAgain();
  }

  // Only other people spoke until now.
  startAgain() {
    this.yours = new Set();
    this.others = new Set(this.last?.chunks);
    this.wasYou = false;
    this.isOther = Boolean(this.last);
    this.doubtful = null;
    this.hadBreak = true;
  }

  // Robin ignores the sound now. After "That was me" she knows no voice, so she listens to everybody.
  get isIgnoring() { return this.isOther && this.yourVoice.isKnown; }

  hear(data, isLoud, rate) {
    if (!this.piece) {
      if (!isLoud) {
        this.hadBreak = true;
        return;
      }
      this.piece = {chunks:[], loud:0, quiet:0, startedAt:performance.now(), afterBreak:this.hadBreak};
    }
    const piece = this.piece;
    piece.chunks.push(data);
    piece.quiet = isLoud ? 0 : piece.quiet + data.length;
    if (isLoud) {
      piece.loud += data.length;
      piece.endedAt = performance.now();
    }
    const hasBreak = piece.quiet >= YourVoice.BREAK * rate;
    const isLong = piece.chunks.length * data.length >= YourVoice.LONGEST_PIECE * rate;
    if (!hasBreak && !isLong && piece.loud < YourVoice.ONE_PIECE * rate) return;
    this.piece = null;
    this.hadBreak = hasBreak;
    this.queue.push(piece);
    this.checks = this.checks.then(() => piece.loud >= YourVoice.SHORT_PIECE * rate ? this.check(piece) : this.checkShort(piece))
      .then(() => { this.queue = this.queue.filter(waiting => waiting !== piece); });
  }

  async check(piece) {
    piece.read = await this.yourVoice.read(piece.chunks);
    if (this.isLearning && piece.read) {
      this.learned.push(piece.read);
      this.yourVoice.learn(this.learned);
    }
    // In a room where nobody else was heard, a doubtful first piece is you. Later in your turn it can be a new person.
    const extra = this.wasYou && !this.yourVoice.otherPowers.length ? .1 : 0;
    if (!this.yourVoice.isYou(piece.read, extra)) return this.hearOther(piece);
    if (this.yourVoice.isKnown && piece.read) this.yourVoice.remember(piece.read);
    this.hearYou(piece);
  }

  // A short word next to your voice is yours. Else only the volume can tell.
  checkShort(piece) {
    if ((this.wasYou && !this.isOther) || this.yourVoice.isYourVolume(piece.chunks)) this.hearYou(piece);
  }

  hearYou(piece) {
    // The piece before can hold your first word: there was no break, or it was almost your voice.
    const isFirstWord = this.isOther && (!piece.afterBreak || this.yourVoice.isYou(this.last.read, -.1));
    for (const {chunks} of [isFirstWord && this.last, this.doubtful, piece].filter(Boolean)) {
      chunks.forEach(chunk => this.yours.add(chunk) && this.others.delete(chunk));
    }
    this.doubtful = null;
    this.isOther = false;
    this.wasYou = true;
    this.yoursEndedAt = piece.endedAt;
    this.last = piece;
  }

  // While you speak, one strange piece can still be you. The next piece decides.
  hearOther(piece) {
    this.last = piece;
    if (this.wasYou && !this.isOther && !piece.afterBreak && !this.doubtful) {
      this.doubtful = piece;
      return;
    }
    for (const {chunks, read} of [this.doubtful, piece].filter(Boolean)) {
      chunks.forEach(chunk => this.others.add(chunk));
      this.yourVoice.noteOther(read);
    }
    this.doubtful = null;
    this.isOther = true;
    this.timesOther++;
    this.onOther(piece);
  }

  // After another person, a new sound with your volume can be you again. Wait a moment for its check.
  mayBeYouAgain() {
    const isNew = performance.now() - this.yoursEndedAt < YourVoice.WAIT_FOR_YOU_MS;
    return this.isIgnoring && isNew && [this.piece, ...this.queue].some(piece => piece && this.yourVoice.isNear(piece.chunks));
  }

  // Other people talk now, or a moment ago. Then the page keeps only the sound that is you.
  get isBusyRoom() { return this.yourVoice.isKnown && (this.timesOther > 0 || performance.now() - (this.yourVoice.otherHeardAt ?? -Infinity) < YourVoice.BUSY_MS); }

  // The same sound with silence where you do not speak. A little sound around your pieces stays, for soft word ends.
  onlyYou(chunks, rate) {
    if (!this.isBusyRoom) return chunks;
    const around = Math.ceil(YourVoice.AROUND * rate / 2048);
    // After your voice, a doubtful piece or a piece without an answer yet is your last word.
    const notSure = [this.doubtful, this.piece, ...this.queue].filter(piece => piece && (!this.isOther || this.yourVoice.isNear(piece.chunks)));
    const yours = new Set([...this.yours, ...notSure.flatMap(piece => piece.chunks)]);
    const isNearYou = chunks.map((_, place) => chunks.slice(Math.max(0, place - around), place + around + 1).some(chunk => yours.has(chunk)));
    return chunks.map((chunk, place) => yours.has(chunk) || (isNearYou[place] && !this.others.has(chunk)) ? chunk : new Float32Array(chunk.length));
  }

  // These chunks are read. A long answer must not fill the memory.
  forgetChunks(chunks) {
    for (const chunk of chunks) {
      this.yours.delete(chunk);
      this.others.delete(chunk);
    }
  }
}
