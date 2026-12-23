"use strict";

// Choosing the woman or the man loads the page again. Keep what you typed and ticked on it.
(() => {
  const place = "figure-choice:" + location.pathname;
  const keyOf = field => field.id || field.name;
  const fields = () => [...document.querySelectorAll("input:not([type=hidden]), textarea")];
  document.querySelector(".figure-choice")?.addEventListener("submit", () => {
    sessionStorage.setItem(place, JSON.stringify(fields().map(field => ({key:keyOf(field), value:field.value, checked:field.checked}))));
  });
  const kept = JSON.parse(sessionStorage.getItem(place) || "[]");
  sessionStorage.removeItem(place);
  for (const {key, value, checked} of kept) {
    const field = fields().find(field => keyOf(field) === key);
    if (!field || (field.value === value && field.checked === checked)) continue;
    field.value = value;
    field.checked = checked;
    field.dispatchEvent(new Event("input", {bubbles:true}));
    field.dispatchEvent(new Event("change", {bubbles:true}));
  }
  if (kept.length) document.querySelector(".figure-choice [aria-pressed=true]")?.focus();
})();
