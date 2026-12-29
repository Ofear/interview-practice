// While Robin writes questions, show the real steps from the server and the time so far.
function make(tag, className) {
  const element = document.createElement(tag);
  element.className = className;
  return element;
}

function showProgress(form, message) {
  const key = crypto.randomUUID().replaceAll("-", "");
  const field = form.elements.progress || Object.assign(document.createElement("input"), {type: "hidden", name: "progress"});
  field.value = key;
  form.append(field);
  const sign = make("div", "progress");
  const clock = make("p", "progress-time");
  clock.setAttribute("aria-hidden", "true");
  const list = make("ol", "progress-steps");
  list.setAttribute("aria-live", "polite");
  sign.append(clock, list);
  message.after(sign);
  form.progressSign = sign;
  const started = Date.now();
  let seen = false, misses = 0;
  async function update() {
    const seconds = Math.round((Date.now() - started) / 1000);
    clock.textContent = "Working · " + Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
    const reply = await fetch("/progress/" + key).catch(() => null);
    if (reply?.ok) {
      seen = true;
      misses = 0;
      const {steps} = await reply.json();
      list.replaceChildren(...steps.map((text, index) => {
        const item = make("li", index === steps.length - 1 ? "now" : "done");
        item.textContent = text;
        return item;
      }));
    } else if (++misses > (seen ? 3 : 60)) {
      // The work ended or never started (for example, the browser stopped the request).
      clock.textContent = "Stopped waiting · " + Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
      clock.classList.add("stopped");
      return;
    }
    form.progressTimer = setTimeout(update, 1000);
  }
  update();
}

for (const form of document.querySelectorAll("#add-job, .plan-form")) {
  const button = form.querySelector("button:not([type=button])");
  const message = form.querySelector('[role="status"]');
  form.addEventListener("submit", () => {
    button.disabled = true;
    const picked = form.querySelector("input[name=question]:checked");
    const search = form.elements.online?.checked ? "Checking the web. " : "";
    const writesQuestions = !picked && !form.querySelector("[name=exercise]:enabled");
    message.textContent = writesQuestions ?
      search + "Robin is writing your questions. This can take a few minutes. Keep this page open." : "Saving this round…";
    if (writesQuestions && document.body.dataset.progress === "1") showProgress(form, message);
  });
  window.addEventListener("pageshow", () => {
    button.disabled = false;
    message.textContent = "";
    clearTimeout(form.progressTimer);
    form.progressSign?.remove();
  });
}

const jobFilter = document.getElementById("job-filter");
if (jobFilter) {
  const jobs = [...document.querySelectorAll(".jobs li")];
  const filterJobs = () => {
    const terms = jobFilter.value.trim().toLowerCase().split(/\s+/);
    for (const job of jobs) {
      const text = job.textContent.toLowerCase();
      job.hidden = !terms.every(term => text.includes(term));
    }
    document.getElementById("no-jobs").hidden = jobs.some(job => !job.hidden);
  };
  jobFilter.addEventListener("input", filterJobs);
  window.addEventListener("pageshow", filterJobs);
}

const questionFilter = document.getElementById("question-filter");
if (questionFilter) {
  const questions = [...document.querySelectorAll(".questions li")];
  const showMatches = () => {
    const terms = questionFilter.value.toLowerCase().trim().split(/\s+/);
    for (const item of questions) {
      const text = (item.textContent + " " + item.dataset.topic).toLowerCase();
      item.hidden = !terms.every(term => text.includes(term));
    }
    document.getElementById("no-questions").hidden = questions.some(item => !item.hidden);
  };
  questionFilter.addEventListener("input", showMatches);
  window.addEventListener("pageshow", showMatches);
}

const kind = document.getElementById("kind");
if (kind) {
  const title = document.getElementById("round-title");
  function pickExercise() {
    const group = document.querySelector('[data-exercise="' + kind.value + '"]');
    for (const label of document.querySelectorAll("[data-exercise]")) {
      label.hidden = label !== group;
      label.querySelector("select").disabled = label.hidden;
    }
    const picker = document.getElementById("question-picker");
    picker.hidden = Boolean(group);
    for (const input of picker.querySelectorAll("input")) input.disabled = Boolean(group);
    if (!title.value || title.value === title.dataset.suggested) {
      const name = group?.querySelector("option:checked").textContent;
      const plain = kind.value === "group" ? kind.selectedOptions[0].textContent : "";
      title.value = name ? kind.selectedOptions[0].textContent + " · " + name : plain;
      title.dataset.suggested = title.value;
    }
  }
  document.getElementById("round-picker").addEventListener("change", pickExercise);
  pickExercise();
}

// Read a job post from a link and fill the Add a job fields. The user checks them before saving.
const linkButton = document.getElementById("read-link");
if (linkButton) {
  const linkField = document.getElementById("job-link");
  const linkStatus = document.getElementById("link-status");
  async function readJobLink() {
    if (linkButton.disabled) return;
    if (!linkField.value.trim()) {
      linkStatus.textContent = "Paste the link of the job post first.";
      return;
    }
    const form = linkButton.form;
    const data = new FormData();
    data.append("link", linkField.value.trim());
    data.append("token", form.elements.token.value);
    linkButton.disabled = true;
    linkStatus.textContent = "Reading the job post…";
    try {
      const reply = await fetch("/job-link", {method: "POST", body: data});
      if (reply.status === 403) {
        linkStatus.textContent = "This page is too old. Reload the page, then try again.";
        return;
      }
      const job = await reply.json();
      if (!reply.ok) {
        linkStatus.textContent = job.error;
        return;
      }
      for (const name of ["company", "role", "details"]) {
        if (job[name]) form.elements[name].value = job[name];
      }
      linkStatus.textContent = job.company ? "Done. Check the fields, then add the job." :
        "Done, but the page has no company name. Check the Company field, then add the job.";
      (job.company ? form.elements.role : form.elements.company).focus();
    } catch {
      linkStatus.textContent = "The app could not read this link. Paste the job text instead.";
    } finally {
      linkButton.disabled = false;
    }
  }
  linkButton.addEventListener("click", readJobLink);
  linkField.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      readJobLink();
    }
  });
}
