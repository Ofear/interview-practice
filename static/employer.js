"use strict";
(() => {
  const el = (id) => document.getElementById(id);
  const login = el("code");
  if (login) {
    const show = el("show-code");
    show.addEventListener("change", () => { login.type = show.checked ? "text" : "password"; });
    window.addEventListener("pageshow", () => {
      show.checked = false;
      login.type = "password";
    });
  }
  if (login && location.hash) {
    login.value = new URLSearchParams(location.hash.slice(1)).get("invite") || "";
    history.replaceState(null, "", location.pathname);
  }
  const lobby = el("employer-lobby"),
    room = el("employer-room") || lobby;
  if (!room) return;
  const notice = (text) => {
    el("notice").textContent = text;
  };
  const media = new RoomMedia(room, notice);
  if (lobby) {
    const devices = new CallControls(lobby, media, { mic: () => {} });
    devices.state(false, true);
    lobby.querySelector('input[name=consent]').form.addEventListener("submit", () => {
      if (lobby.querySelector('input[name=voice]')?.checked) sessionStorage.setItem("robin-join", "voice");
    });
    if (lobby.dataset.tools === "0") el("device-check").hidden = true;
    window.addEventListener("pagehide", () => media.closeCamera());
    return;
  }

  const form = el("responses"),
    questions = [...form.querySelectorAll(".hiring-question")];
  const state = JSON.parse(el("saved-progress").textContent);
  const words = state.responses;
  let current = state.index,
    version = state.version,
    elapsed = state.elapsed,
    since = null;
  let busy = false,
    paused = state.paused,
    pending = null,
    recordingTarget = null,
    micRequest = 0;
  let saveQueue = Promise.resolve();
  let sharing = false;
  const finishDialog = el("finish-dialog");
  const active = () => questions[current];
  function value(name, n = current) {
    const text = form.elements[name + n]?.value || "";
    return name === "work" && text.trim() ? text : text.trim();
  }
  const seconds = () =>
    Math.min(86400, elapsed + (since === null ? 0 : Math.floor((performance.now() - since) / 1000)));
  const pad = new WorkPanel(
    (text) => {
      if (words[current]) delete words[current].draft;
      form.elements["work" + current].value = text;
      notice("Solution added. Check it before sending.");
    },
    async (text) => {
      if (!available()) return "Finish the current action, then save again.";
      busy = true;
      try {
        capture();
        words[current].draft = text;
        await save(current);
        return "Private draft saved. The reviewer can only see a solution you add and send.";
      } catch (error) {
        failed(error);
        return el("notice").textContent;
      } finally {
        busy = false;
      }
    },
  );
  const call = new CallControls(room, media, {
    mic: () => record(),
    cancelMic: cancelInput,
    onMute: muted => notice(muted ? "Your mic is muted. You can type." : ""),
    listen: () => { if (!paused && !busy && !sharing && !media.recording && !recordingTarget) record(); },
    pause,
    end: () => {
      if (sharing || paused) return;
      stopDevices();
      pad.close();
      finishDialog.showModal();
    },
  });

  function clock() {
    const left = Math.max(0, Number(room.dataset.minutes) * 60 - seconds());
    el("hiring-clock").textContent = left
      ? Math.floor(left / 60) + ":" + String(left % 60).padStart(2, "0") + " planned time left"
      : "Planned time is up. You can finish your answer.";
  }
  function show(index, speak = false) {
    current = index;
    media.stopVoice();
    media.cancelMic(false, !paused && call.handsFree && !call.muted);
    recordingTarget = null;
    call.state(!paused);
    el("hiring-bar").hidden = paused;
    el("hiring-break").hidden = !paused;
    form.hidden = paused;
    questions.forEach((q, i) => {
      q.hidden = i !== index;
      q.querySelector(".voice-actions").hidden = false;
      q.querySelector(".record").textContent = "Use microphone";
      q.querySelector(".record").hidden = call.handsFree;
      q.querySelectorAll(".next,.previous").forEach((button) => (button.hidden = false));
      const task = q.querySelector(".task-field");
      if (task) task.hidden = room.dataset.samples === "1";
    });
    el("finish-interview").hidden = index !== questions.length - 1;
    const q = active(),
      text = q.querySelector("h2").textContent;
    call.caption(text);
    clock();
    const task = room.dataset.samples === "1" ? q.querySelector(".task-field") : null;
    pad.offer(
      !paused && task ? task.dataset.brief : "",
      value("work"),
      Boolean(task && !paused && !value("work")),
      words[current]?.draft,
      "The reviewer chose this task for everyone in this round.",
    );
    if (!paused && !task) q.querySelector("h2").focus({ preventScroll: true });
    if (speak && !paused) speakCurrent();
  }

  function prepareNextQuestion() {
    if (paused || sharing || finishDialog.open) return;
    const follow = active().querySelector(".follow-field");
    if (follow && !follow.open && !value("follow")) media.prepare({index:current, part:"follow"});
    else if (current + 1 < questions.length) media.prepare({index:current + 1});
  }

  room.addEventListener("interviewer-video-ready", prepareNextQuestion);
  room.addEventListener("interviewer-finished", prepareNextQuestion);

  function speakCurrent() {
    const follow = active().querySelector(".follow-field");
    if (follow?.open) {
      call.caption(follow.querySelector("summary").textContent);
      media.speak("", {index:current, part:"follow"});
    } else {
      const text = active().querySelector("h2").textContent;
      call.caption(text);
      media.speak(text, {index:current});
    }
  }
  function capture() {
    const fields = { answer: value("answer"), follow: value("follow"), work: value("work") };
    const old = words[current];
    if (!old || Object.keys(fields).some((key) => old[key] !== fields[key])) {
      words[current] = { ...old, ...fields, at: seconds() };
    }
  }
  function lockAnswers(locked) {
    form.inert = locked;
    pad.panel.inert = locked;
    if (locked) pad.closeWindow();
    el("open-work").disabled = locked;
    lockVoiceChoices(locked);
  }
  function lockVoiceChoices(locked) {
    el("auto-turn").disabled = locked;
    if (el("long-pauses")) el("long-pauses").disabled = locked;
  }
  async function deliver() {
    const response = await fetch(room.dataset.save, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Room-Token": room.dataset.token },
      body: JSON.stringify(pending),
    });
    if (!response.ok) throw new Error(response.status === 409 ? "conflict" : "network");
    version = (await response.json()).version;
    form.elements.draft_version.value = String(version);
    pending = null;
  }
  function save(index, takeBreak = false, includeAnswer = true) {
    if (includeAnswer) capture();
    const snapshot = { index, elapsed: seconds(), responses: structuredClone(words), paused: takeBreak,
      handsFree:call.handsFree, longPauses:Boolean(el("long-pauses")?.checked) };
    const write = saveQueue.then(async () => {
      if (pending) await deliver();
      pending = { ...snapshot, version, write: crypto.randomUUID() };
      await deliver();
    });
    saveQueue = write.catch(() => {});
    return write;
  }
  function available() {
    if (busy || media.recording) {
      notice("Finish speaking and check the words first.");
      return false;
    }
    return true;
  }
  function failed(err) {
    notice(
      err.message === "conflict"
        ? "Another tab changed this interview. Keep a copy of your words and reopen the room."
        : "Could not save. Your words are still here. Try again when the connection returns.",
    );
  }
  async function go(index) {
    if (!available()) return;
    busy = true;
    lockAnswers(true);
    media.stopVoice();
    try {
      await save(index);
      if (!paused && !sharing && !finishDialog.open) {
        notice("Answer saved for you.");
        show(index, true);
      }
    } catch (error) {
      failed(error);
    } finally {
      busy = false;
      if (!sharing) lockAnswers(false);
    }
  }

  function cancelInput() {
    if (recordingTarget || media.transcribing || media.recording) busy = false;
    micRequest++;
    media.cancelMic();
    recordingTarget = null;
    resetRecord();
  }
  function stopDevices() {
    media.clearPrepared();
    cancelInput();
    media.stopVoice();
    media.closeCamera();
  }

  async function pause() {
    if (paused || sharing) return;
    elapsed = seconds();
    since = null;
    paused = true;
    stopDevices();
    show(current);
    el("hiring-resume").disabled = true;
    el("break-state").textContent = "Devices are off. Saving your place…";
    try {
      await save(current, true);
      el("break-state").textContent = "Your place is saved. Devices are off.";
    } catch (error) {
      failed(error);
      el("break-state").textContent =
        "Paused on this device. Keep this tab open. Continue when you are back online.";
    } finally {
      el("hiring-resume").disabled = false;
      el("hiring-resume").focus();
    }
  }
  function resetRecord() {
    for (const q of questions) q.querySelector(".record").textContent = "Use microphone";
  }
  async function advanceSpoken(target) {
    const follow = active().querySelector(".follow-field");
    if (follow && !value("follow") && target === form.elements["answer"+current]) {
      busy = true;
      try {
        await save(current);
        if (!paused && !sharing && !finishDialog.open && !call.muted) {
          if (follow.open) speakCurrent();
          else follow.open = true;
        }
      } catch (err) { call.setMuted(true); failed(err); }
      finally { busy = false; }
    } else if (current < questions.length - 1) await go(current + 1);
    else {
      call.setMuted(true);
      try { await save(current); notice("Your answers are private. Check them, then choose Send confirmed answers."); }
      catch (err) { failed(err); }
    }
  }
  async function record() {
    if (paused) return;
    if (busy) {
      if (recordingTarget && !media.recording) {
        ++micRequest;
        media.cancelMic();
        busy = false;
        recordingTarget = null;
        resetRecord();
        notice("Microphone stopped.");
      }
      return;
    }
    busy = true;
    const request = ++micRequest;
    let completed = null, listenAgain = false;
    const q = active(),
      button = q.querySelector(".record");
    try {
      if (media.recording) {
        const target = recordingTarget;
        recordingTarget = null;
        const text = await media.transcribe();
        if (request !== micRequest || paused) return;
        const lengthNotice = media.putSpokenAnswer(target, text);
        button.textContent = "Use microphone";
        notice(lengthNotice || (text ? "Check the words before you send." : "No words came through. Try again or type."));
        if (call.handsFree && !call.muted) {
          if (lengthNotice) {
            busy = false;
            call.setMuted(true);
            notice(lengthNotice);
          } else if (text?.trim()) completed = target;
          else listenAgain = true;
        } else target.focus();
      } else {
        const follow = q.querySelector(".follow-field");
        recordingTarget = follow?.open
          ? form.elements["follow" + current]
          : form.elements["answer" + current];
        button.textContent = "Cancel microphone";
        if (await media.record(() => {
          if (request === micRequest && media.recording) record();
        }, call.handsFree)) {
          button.textContent = "Done speaking";
          notice("Listening.");
        }
      }
    } catch {
      if (request === micRequest) {
        busy = false;
        resetRecord();
        recordingTarget = null;
        if (call.handsFree) call.setMuted(true);
        notice("Microphone unavailable. You can type.");
      }
    } finally {
      if (request === micRequest) {
        busy = false;
        if (completed) await advanceSpoken(completed);
        else if (listenAgain) call.listenWhenReady();
      }
    }
  }
  async function send(fromEnd = false) {
    if (sharing || (!fromEnd && !available())) return;
    sharing = true;
    media.clearPrepared();
    cancelInput();
    busy = true;
    lockAnswers(true);
    media.stopVoice();
    media.closeCamera();
    try {
      await save(current);
      for (let i = 0; i < questions.length; i++)
        form.elements["unasked" + i].value = Object.hasOwn(words, i) ? "no" : "yes";
      const response = await fetch(form.action, {
        method: "POST",
        body: new URLSearchParams(new FormData(form)),
      });
      if (!response.ok) throw new Error(response.status === 409 ? "conflict" : "network");
      location.assign(response.url);
    } catch (err) {
      // A lost reply may follow a successful submit. Only reload if the server already has the report.
      try {
        const response = await fetch(location.href);
        if (
          response.ok &&
          new DOMParser()
            .parseFromString(await response.text(), "text/html")
            .querySelector("[data-finished-report]")
        ) {
          location.reload();
          return;
        }
      } catch {
        /* The candidate can retry with the same saved words. */
      }
      failed(err);
      sharing = false;
      busy = false;
      lockAnswers(false);
    }
  }
  questions.forEach((q, i) => {
    q.querySelector(".hear").onclick = () => {
      if (call.handsFree && (recordingTarget || media.recording || media.transcribing)) cancelInput();
      if (!busy && !media.recording) speakCurrent();
    };
    q.querySelector(".record").onclick = () => record();
    q.querySelector(".next")?.addEventListener("click", () => go(i + 1));
    q.querySelector(".previous")?.addEventListener("click", () => go(i - 1));
    const follow = q.querySelector(".follow-field");
    if (follow) {
      follow.querySelector("summary").addEventListener("click", event => {
        if (call.handsFree && !call.muted && (media.recording || busy)) {
          event.preventDefault();
          notice("Robin is listening to this answer. Mute to choose a different question.");
        }
      });
      follow.ontoggle = () => {
        if (!paused && i === current && !busy && !media.recording && (follow.open || call.handsFree))
          speakCurrent();
      };
    }
  });
  form.addEventListener("input", event => {
    if (call.handsFree && !call.muted && event.target.tagName === "TEXTAREA") call.setMuted(true);
  });
  form.onsubmit = (e) => {
    e.preventDefault();
    send();
  };
  el("share-early").onclick = () => {
    el("finish-dialog").close();
    send(true);
  };
  el("stay-call").onclick = () => el("finish-dialog").close();
  finishDialog.addEventListener("close", () => { if (!sharing) call.listenWhenReady(); });
  el("hiring-pause").onclick = pause;
  el("hiring-resume").onclick = async () => {
    if (busy) return;
    busy = true;
    lockVoiceChoices(true);
    try {
      await save(current, false);
      paused = false;
      since = performance.now();
      notice("");
      show(current, true);
    } catch (err) {
      failed(err);
    } finally {
      busy = false;
      lockVoiceChoices(false);
    }
  };
  room.addEventListener("interviewer-finished", () => {
    if (
      !call.handsFree && el("auto-turn").checked &&
      !paused &&
      !busy &&
      !sharing &&
      !finishDialog.open &&
      !media.recording &&
      pad.panel.hidden
    )
      record();
  });
  function stopPrompt() { media.stopVoice(); call.listenWhenReady(); }
  el("stop-voice").onclick = stopPrompt;
  el("auto-turn").addEventListener("change", () => {
    active().querySelector(".record").hidden = call.handsFree;
    saveChoices();
  });
  function saveChoices() {
    if (!sharing) save(current, paused, false).catch(failed);
  }
  el("long-pauses")?.addEventListener("change", saveChoices);
  el("sound").onchange = () => {
    if (el("sound").checked) prepareNextQuestion(); else media.clearPrepared();
    if (!el("sound").checked) stopPrompt();
  };
  window.addEventListener("pagehide", () => {
    media.clearPrepared();
    micRequest++;
    media.cancelMic();
    media.stopVoice();
    media.closeCamera();
  });
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) location.reload();
  });
  if (!paused) since = performance.now();
  const joined = sessionStorage.getItem("robin-join") === "voice";
  sessionStorage.removeItem("robin-join");
  if (room.dataset.handsfree === "1" && typeof state.handsFree === "boolean") el("auto-turn").checked = state.handsFree;
  if (el("long-pauses") && typeof state.longPauses === "boolean") el("long-pauses").checked = state.longPauses;
  call.muted = call.handsFree && !joined;
  show(current, joined && call.handsFree);
  setInterval(clock, 1000);
})();
