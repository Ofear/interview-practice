const form = document.querySelector("#add-job");
if (form) {
  const button = form.querySelector("button");
  const message = form.querySelector('[role="status"]');
  form.addEventListener("submit", () => {
    button.disabled = true;
    message.textContent = form.elements.online?.checked
      ? "Looking for dated interview reports…"
      : "Preparing your questions…";
  });
  window.addEventListener("pageshow", () => {
    button.disabled = false;
    message.textContent = "";
  });
}
