"use strict";

function showComparison(card, comparison, title) {
  function append(tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    card.append(node);
  }

  append("h4", title);
  append("strong", "What got better");
  if (!comparison.better.length) append("p", comparison.summary);
  for (const item of comparison.better) {
    append("p", item.label);
    append("blockquote", item.quote);
  }
  append("strong", "What to work on");
  for (const item of comparison.work) {
    append("p", item.label);
    if (item.previous) {
      append("small", "A detail from your last answer to bring back");
      append("blockquote", item.previous);
    }
  }
}
