"use strict";

// All device checks stay in the tab. A check never becomes an interview recording.
class CallControls {
  constructor(room, media, options) {
    this.room = room;
    this.media = media;
    this.options = options;
    this.checkId = 0;
    this.captions = true;
    this.el = (id) => document.getElementById(id);
    const classForStatus = (status) => {
      if (status === "Listening") return "listening";
      if (status === "Muted") return "muted";
      if (/^(Getting|Preparing)/.test(status)) return "thinking";
      return "idle";
    };
    document.addEventListener("keydown", (event) => {
      if (event.repeat || !event.altKey || event.ctrlKey || event.metaKey ||
          event.target.closest("input,textarea,select,dialog,[contenteditable]")) return;
      const id = {KeyM:"dock-mic", KeyV:"camera", KeyC:"captions"}[event.code];
      if (!id || (id === "dock-mic" && (!this.active || !this.handsFree))) return;
      const button = this.el(id);
      if (!button.getClientRects().length || button.disabled) return;
      event.preventDefault();
      button.click();
    });
    this.el("camera").onclick = () => media.toggleCamera();
    this.el("test-mic").onclick = () => this.testMic();
    this.el("test-speaker").onclick = () => this.testSpeaker();
    this.el("dock-mic").onclick = () => {
      if (!this.active && this.room.dataset.tools === "0") return;
      if (this.active) {
        this.stopTest();
        if (this.handsFree) this.setMuted(!this.muted, true);
        else options.mic();
      } else this.testMic();
    };
    this.el("dock-pause").onclick = () => options.pause?.();
    this.el("dock-end").onclick = () => options.end?.();
    this.el("captions").onclick = () => {
      this.captions = !this.captions;
      this.el("captions").setAttribute("aria-pressed", String(this.captions));
      this.room.classList.toggle("captions-off", !this.captions);
      this.caption();
    };
    this.el("expand-stage").onclick = async () => {
      try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await room.requestFullscreen();
      } catch {
        this.message("Full screen is unavailable in this browser.");
      }
    };
    document.addEventListener("fullscreenchange", () =>
      this.el("expand-stage").setAttribute("aria-pressed", String(Boolean(document.fullscreenElement))),
    );
    this.el("expand-stage").hidden = !document.fullscreenEnabled;
    room.addEventListener("media-status", (e) => {
      this.el("media-state").textContent = e.detail;
      this.paintMic(e.detail);
      this.room.dataset.voice = classForStatus(this.el("media-state").textContent);
    });
    room.addEventListener("mic-disconnected", () => {
      if (this.handsFree) this.setMuted(true);
      else options.cancelMic();
      this.media.notice("Your mic disconnected. You can type or reconnect the mic.");
    });
    room.addEventListener("interviewer-finished", () => this.listenAfterLine());
    room.addEventListener("work-open", () => this.listenWhenReady());
    room.addEventListener("work-close", () => this.listenWhenReady());
    this.el("auto-turn")?.addEventListener("change", () => {
      this.muted = false;
      if (this.active) options.cancelMic();
      this.paintMic();
      this.listenWhenReady();
    });
    if (options.youSpeak && room.dataset.handsfree === "1" && room.dataset.openMic === "1") {
      media.openMic = new OpenMic(media, () => this.robinHasTheTurn(), speech => options.youSpeak(speech));
      if (room.dataset.voiceNumbers) this.followYourVoice();
    }
    if (room.dataset.voiceForget) this.offerToForgetVoice();
    new MutationObserver(() => this.caption()).observe(this.el("live-caption"), {
      subtree: true,
      childList: true,
      attributes: true,
    });
    window.addEventListener("pagehide", () => this.stopTest());
  }
  // Robin knows your voice during this call. You can keep it for the next call, or correct her.
  followYourVoice() {
    const voice = this.media.yourVoice = new YourVoice(this.media), room = this.room;
    let isSaved = voice.isKnown;
    const show = () => { this.el("keep-voice").hidden = !voice.isKnown || isSaved; };
    this.el("keep-voice").onclick = async () => {
      try {
        await this.media.post(room.dataset.voiceKeep, {numbers:voice.numbers, power:voice.power});
        isSaved = voice.isSaved = true;
        this.el("forget-voice").hidden = false;
        this.media.notice("Robin will know your voice in the next call.");
      } catch { this.media.notice("This did not work. Try again."); }
      show();
    };
    this.el("that-was-me").onclick = () => {
      this.el("that-was-me").hidden = true;
      isSaved = false;
      voice.forget();
      this.media.notice("Sorry. Please say it again. Robin learns your voice now.");
    };
    room.addEventListener("your-voice", show);
    room.addEventListener("other-voice", () => {
      this.el("that-was-me").hidden = false;
      this.media.notice("Robin hears another person and waits for you.");
    });
    room.addEventListener("voice-deleted", () => { isSaved = false; voice.forget(); });
    show();
  }

  // You can delete a saved voice also when the voice check is switched off.
  offerToForgetVoice() {
    this.el("forget-voice").hidden = this.room.dataset.voiceSaved !== "1";
    this.el("forget-voice").onclick = async () => {
      try {
        await this.media.post(this.room.dataset.voiceForget, {});
        this.el("forget-voice").hidden = true;
        this.room.dispatchEvent(new Event("voice-deleted"));
        this.media.notice("Your voice is deleted.");
      } catch { this.media.notice("This did not work. Try again."); }
    };
  }
  get handsFree() {
    return this.room.dataset.handsfree === "1" && Boolean(this.el("auto-turn")?.checked);
  }
  paintMic(status = this.el("media-state").textContent) {
    const button = this.el("dock-mic");
    const handsFree = this.active && this.handsFree;
    button.classList.toggle("mic-muted", Boolean(handsFree && this.muted));
    button.title = handsFree ? "Mute or unmute (Alt + M)" : "";
    button.querySelector("span").textContent = handsFree ? (this.muted ? "Unmute" : "Mute")
      : status === "Listening" ? "Finish answer" : "Microphone";
    button.setAttribute("aria-pressed", String(handsFree ? Boolean(this.muted) : status === "Listening"));
    if (handsFree && this.muted && ["Ready", "Your turn", "Check your words"].includes(status))
      this.el("media-state").textContent = "Muted";
  }
  setMuted(muted, keepStream = false) {
    this.muted = muted;
    if (muted) this.options.cancelMic(keepStream);
    this.media.status(muted ? "Muted" : this.media.speaking ? "Robin is speaking" : "Your turn");
    this.switchOpenMic();
    this.options.onMute?.(muted);
    this.listenWhenReady();
  }
  robinHasTheTurn() {
    return Boolean(this.active && this.handsFree && !this.muted && !this.media.recording && !document.querySelector("dialog[open]"));
  }
  // The open microphone runs only in a hands-free call that is not muted.
  switchOpenMic() {
    if (this.active && this.handsFree && !this.muted) this.media.openMic?.open();
    else this.media.openMic?.close();
  }
  // You can already speak when Robin ends. First find out if those words go on with your last turn.
  async listenAfterLine() {
    const openMic = this.media.openMic;
    if (openMic?.speech) {
      openMic.speech.lineEnded = true;
      await openMic.untilQuiet();
    }
    this.listenWhenReady();
  }
  listenWhenReady() {
    this.switchOpenMic();
    if (this.active && this.handsFree && !this.muted && !this.media.speaking
        && !document.querySelector("dialog[open]")) this.options.listen();
  }
  message(text) {
    this.el("device-message").textContent = text;
  }
  caption(text) {
    if (text !== undefined) this.question = text;
    const partial = this.el("live-caption");
    const caption = this.el("stage-caption");
    caption.textContent = !partial.hidden && partial.textContent ? partial.textContent : this.question || "";
    caption.hidden = !this.active || !this.captions || !caption.textContent;
  }
  state(active, lobby = false) {
    this.active = active;
    this.switchOpenMic();
    this.paintMic();
    this.stopTest();
    this.el("device-check").hidden = !lobby;
    this.el("dock-pause").hidden = !active || !this.options.pause;
    this.el("dock-end").hidden = !active;
    this.el("dock-mic").disabled = !active && (!lobby || this.room.dataset.tools === "0");
    this.el("camera").disabled = !active && !lobby;
    this.el("captions").disabled = !active && !lobby;
    this.room.classList.toggle("in-call", active);
    this.caption("");
  }
  stopTest() {
    this.checking = false;
    this.checkId++;
    clearTimeout(this.timeout);
    cancelAnimationFrame(this.frame);
    this.testStream?.getTracks().forEach((track) => track.stop());
    this.testSource?.disconnect();
    this.testStream = null;
    this.testSource = null;
    this.el("mic-level").hidden = true;
    this.el("test-mic").textContent = "Test microphone";
  }
  async testMic() {
    if (this.testStream || this.checking) {
      this.stopTest();
      this.checking = false;
      this.message("Microphone test stopped.");
      return;
    }
    const id = ++this.checkId;
    this.checking = true;
    this.el("test-mic").textContent = "Stop microphone test";
    this.message("Say a few words. This test lasts six seconds.");
    try {
      await this.media.unlock();
      if (id !== this.checkId) return;
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (id !== this.checkId) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      this.testStream = stream;
      const meter = this.media.audio.createAnalyser();
      this.testSource = this.media.audio.createMediaStreamSource(stream);
      this.testSource.connect(meter);
      const buffer = new Uint8Array(256);
      let heard = false;
      const draw = () => {
        meter.getByteTimeDomainData(buffer);
        const level = buffer.reduce((m, s) => Math.max(m, Math.abs(s - 128)), 0) / 128;
        heard ||= level > 0.025;
        this.el("mic-level").value = Math.min(1, level * 4);
        this.frame = requestAnimationFrame(draw);
      };
      this.el("mic-level").hidden = false;
      draw();
      this.timeout = setTimeout(() => {
        this.stopTest();
        this.message(heard ? "Microphone worked." : "No sound detected. Check your microphone or type.");
      }, 6000);
    } catch {
      if (id === this.checkId) {
        this.stopTest();
        this.message("Microphone unavailable. You can type.");
      }
    } finally {
      if (id === this.checkId) this.checking = false;
    }
  }
  async testSpeaker() {
    try {
      await this.media.unlock();
      const ctx = this.media.audio;
      const oscillator = ctx.createOscillator(),
        gain = ctx.createGain();
      oscillator.frequency.value = 440;
      gain.gain.setValueAtTime(0.06, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.4);
      oscillator.connect(gain).connect(ctx.destination);
      oscillator.start();
      oscillator.stop(ctx.currentTime + 0.4);
      oscillator.onended = () => {
        oscillator.disconnect();
        gain.disconnect();
      };
      this.message("Test tone played. Check your speaker if you heard no sound.");
    } catch {
      this.message("Speaker unavailable. You can read the questions.");
    }
  }
}

class WorkPanel {
  constructor(onConfirm, keepDraft) {
    this.panel = document.getElementById("work-panel");
    this.input = document.getElementById("work-answer");
    this.openButton = document.getElementById("open-work");
    document.getElementById("draft-work").onclick = async () => {
      const original = this.brief;
      const message = await keepDraft(this.input.value);
      if (this.brief !== original) return;
      document.getElementById("work-status").textContent = message;
      if (this.otherInput && !this.other?.closed)
        this.otherInput.ownerDocument.getElementById("status").textContent = message;
    };
    window.addEventListener("message", (event) => {
      if (
        event.origin === location.origin &&
        event.source === this.other &&
        event.data === "robin-work-ready"
      )
        this.attachWindow();
    });
    document.getElementById("pop-work").onclick = () => this.popOut();
    this.input.oninput = () => {
      if (this.otherInput && !this.other?.closed) this.otherInput.value = this.input.value;
    };
    window.addEventListener("pagehide", () => this.closeWindow());
    this.openButton.onclick = () => this.show();
    document.getElementById("close-work").onclick = () => this.close();
    this.panel.onkeydown = (e) => {
      if (e.key === "Escape") this.close();
    };
    document.getElementById("use-work").onclick = () => {
      const text = this.input.value;
      if (!text.trim()) {
        this.input.focus();
        return;
      }
      onConfirm(text);
      document.getElementById("work-status").textContent =
        "Solution added. You can open it again to make changes.";
      this.close();
    };
  }
  offer(brief, value = "", open = false, draft, credit = "") {
    this.closeWindow();
    this.brief = brief;
    document.getElementById("work-credit").textContent = credit;
    this.input.value = draft ?? value;
    document.getElementById("work-brief").textContent = brief;
    this.openButton.hidden = !brief;
    this.panel.hidden = true;
    document.getElementById("work-status").textContent =
      draft !== undefined && draft !== value
        ? "Your private draft. Use this solution to add it to the report."
        : value
          ? "Your confirmed solution."
          : "Use this solution before you leave this question. Code stays as text.";
    if (open && brief) this.show();
  }
  show(trigger = this.openButton) {
    this.returnFocus = trigger;
    this.panel.hidden = false;
    this.panel.dispatchEvent(new Event("work-open", {bubbles:true}));
    if (document.activeElement?.tagName !== "TEXTAREA") this.input.focus();
  }
  popOut() {
    if (this.other && !this.other.closed) {
      this.other.focus();
      return;
    }
    const other = window.open("/static/work-window.html", "_blank", "popup,width=630,height=700");
    if (!other) {
      document.getElementById("work-status").textContent =
        "The window was blocked. You can keep working here.";
      return;
    }
    this.other = other;
  }
  attachWindow() {
    const other = this.other;
    if (!other || other.closed) return;
    const doc = other.document,
      field = doc.getElementById("solution");
    if (!field) return;
    doc.getElementById("brief").textContent = this.brief;
    doc.getElementById("credit").textContent = document.getElementById("work-credit").textContent;
    field.value = this.input.value;
    this.otherInput = field;
    field.oninput = () => {
      this.input.value = field.value;
      this.input.dispatchEvent(new Event("input"));
    };
    doc.getElementById("draft").onclick = () => document.getElementById("draft-work").click();
    doc.getElementById("use").onclick = () => {
      this.input.value = field.value;
      document.getElementById("use-work").click();
    };
    field.focus();
  }
  closeWindow() {
    if (this.other && !this.other.closed) this.other.close();
    this.other = null;
    this.otherInput = null;
  }
  close() {
    const wasOpen = !this.panel.hidden;
    this.closeWindow();
    this.panel.hidden = true;
    if (wasOpen) queueMicrotask(() => this.panel.dispatchEvent(new Event("work-close", {bubbles:true})));
    if (this.returnFocus?.isConnected && !this.returnFocus.hidden)
      this.returnFocus.focus({ preventScroll: true });
  }
}
