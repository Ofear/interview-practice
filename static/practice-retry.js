"use strict";

(() => {
  const area = document.querySelector("[data-retry]");
  if (!area) return;
  const answer = document.getElementById("answer");
  const button = document.getElementById("practice-retry");
  const result = document.getElementById("practice-result");
  const history = document.getElementById("practice-history");
  let previous = "";
  let number = 1;

  function add(parent, tag, value) {
    const node = document.createElement(tag);
    node.textContent = value;
    parent.append(node);
  }

  button.addEventListener("click", async () => {
    const words = answer.value.trim();
    if (!words) { result.textContent = "Write an answer first."; answer.focus(); return; }
    button.disabled = true;
    answer.readOnly = true;
    try {
      if (previous) {
        const response = await fetch(area.dataset.retry, {method:"POST",
          headers: {"Content-Type":"application/json", "X-Room-Token": area.dataset.token},
          body: JSON.stringify({plan:area.dataset.plan, index:Number(area.dataset.index), before:previous, after:words})});
        if (!response.ok) throw new Error("comparison failed");
        const comparison = await response.json();
        add(history, "h3", "Try " + number);
        add(history, "blockquote", words);
        showComparison(history, comparison, "Compared with try " + (number - 1));
        result.textContent = "Your two answers are below. You can try again.";
      } else {
        add(history, "h3", "Try 1");
        add(history, "blockquote", words);
        result.textContent = "Write your next answer. Robin will compare the two tries.";
      }
      number++;
      previous = words;
      answer.value = "";
      button.textContent = "Compare this try";
      answer.focus();
    } catch { result.textContent = "Could not compare the answers. Your words are still here. Try again."; }
    finally { button.disabled = false; answer.readOnly = false; }
  });
})();
