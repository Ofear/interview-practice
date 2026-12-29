"use strict";

// The board for system design. The text is the only copy: a drawn link is a line like "Client -> API", a single box is "[API]".
const BoardText = {
  arrow:/\s*(?:->|→)\s*/,
  isLink(line) { return /->|→/.test(line); },
  // "Client -> API : POST /links" has a note after the colon. It is not a part.
  chain(line) { return line.replace(/\s:\s.*$/, "").split(BoardText.arrow).map(part => part.trim().replace(/^\[|\]$/g, "")).filter(Boolean); },

  read(text) {
    const boxes = [], links = [];
    // "client" and "Client" are the same part.
    const known = name => boxes.find(box => box.toLowerCase() === name.toLowerCase());
    const add = name => { if (!known(name)) boxes.push(name); };
    for (const line of text.split("\n")) {
      const single = /^\s*\[([^\]]+)\]\s*$/.exec(line);
      if (single) add(single[1].trim());
      if (!BoardText.isLink(line)) continue;
      BoardText.chain(line).forEach(add);
      const chain = BoardText.chain(line).map(known);
      chain.slice(1).forEach((end, i) => {
        if (!links.some(link => link[0] === chain[i] && link[1] === end)) links.push([chain[i], end]);
      });
    }
    return {boxes, links};
  },

  clean(name) { return name.replace(/->|→|[[\]\n]/g, " ").replace(/\s+/g, " ").trim().slice(0, 40); },

  append(text, line) { return (text.trimEnd() + "\n" + line).trimStart(); },

  withBox(text, name) {
    name = BoardText.clean(name);
    return !name || BoardText.read(text).boxes.some(box => box.toLowerCase() === name.toLowerCase()) ? text : BoardText.append(text, "[" + name + "]");
  },

  withLink(text, start, end) {
    if (start === end || BoardText.read(text).links.some(link => link[0] === start && link[1] === end)) return text;
    const rest = text.split("\n").filter(line => ![`[${start}]`, `[${end}]`].includes(line.trim())).join("\n");
    return BoardText.append(rest, start + " -> " + end);
  },

  // Take a box away. The parts around it stay on the board.
  withoutBox(text, name) {
    const before = BoardText.read(text).boxes, isIt = part => part.toLowerCase() === name.toLowerCase();
    const lines = text.split("\n").flatMap(line => {
      const single = /^\[([^\]]+)\]$/.exec(line.trim());
      if (single && isIt(single[1].trim())) return [];
      if (!BoardText.isLink(line) || !BoardText.chain(line).some(isIt)) return [line];
      const pieces = [[]];
      for (const part of BoardText.chain(line)) isIt(part) ? pieces.push([]) : pieces.at(-1).push(part);
      const links = pieces.filter(piece => piece.length > 1).map(piece => piece.join(" -> "));
      const note = /\s:\s.*$/.exec(line)?.[0] || "";
      return links.map((link, i) => i === links.length - 1 ? link + note : link);
    });
    let result = lines.join("\n");
    for (const box of before) if (box !== name) result = BoardText.withBox(result, box);
    return result;
  },

  // Each box stands right of the parts that point to it.
  columns({boxes, links}) {
    const column = Object.fromEntries(boxes.map(name => [name, 0]));
    for (let round = 0; round < boxes.length; round++) {
      for (const [start, end] of links) {
        if (column[end] <= column[start] && column[start] + 1 < boxes.length) column[end] = column[start] + 1;
      }
    }
    // A circle of links would push its boxes far to the right.
    const used = [...new Set(Object.values(column))].sort((a, b) => a - b);
    return Object.fromEntries(boxes.map(name => [name, used.indexOf(column[name])]));
  }
};

class DrawingBoard {
  static BOX = {width:124, height:40, gapX:46, gapY:26};

  constructor(input, host) {
    Object.assign(this, {input, host, moved:{}, chosen:""});
    this.name = document.createElement("input");
    this.name.placeholder = "New part, like Cache";
    this.name.maxLength = 40;
    this.name.setAttribute("aria-label", "Name of the new part");
    this.name.onkeydown = event => { if (event.key === "Enter") { event.preventDefault(); this.addBox(); } };
    const tools = document.createElement("div");
    tools.className = "board-tools";
    this.remove = this.button("Remove", () => this.removeBox());
    tools.append(this.name, this.button("Add part", () => this.addBox()), this.remove);
    this.svg = this.shape("svg", {class:"board", role:"group", "aria-label":"Your design"});
    this.help = document.createElement("p");
    this.help.className = "hint";
    this.svg.addEventListener("pointermove", event => this.drag(event));
    this.svg.addEventListener("pointerup", () => { this.dragging = null; });
    host.append(tools, this.svg, this.help);
    input.addEventListener("input", () => this.draw());
    this.draw();
  }

  button(text, onclick) {
    const button = document.createElement("button");
    Object.assign(button, {type:"button", className:"light", textContent:text, onclick});
    return button;
  }

  shape(tag, attributes) {
    const shape = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) shape.setAttribute(name, value);
    return shape;
  }

  change(text) {
    if (text === this.input.value || text.length > this.input.maxLength) return;
    this.input.value = text;
    this.input.dispatchEvent(new Event("input", {bubbles:true}));
  }

  addBox() {
    const name = BoardText.clean(this.name.value);
    this.change(BoardText.withBox(this.input.value, name));
    this.name.value = "";
  }

  removeBox() {
    if (!this.chosen) return;
    const name = this.chosen;
    this.chosen = "";
    delete this.moved[name];
    this.change(BoardText.withoutBox(this.input.value, name));
    this.draw();
  }

  // The first box you select is the start. The second one is the end of the link.
  choose(name) {
    const start = this.chosen;
    this.chosen = start === name ? "" : start ? "" : name;
    if (start && start !== name) this.change(BoardText.withLink(this.input.value, start, name));
    this.draw();
    this.svg.querySelector(`[data-name="${CSS.escape(name)}"]`)?.focus();
  }

  places(design) {
    const {width, height, gapX, gapY} = DrawingBoard.BOX;
    const columns = BoardText.columns(design), rows = {};
    return Object.fromEntries(design.boxes.map(name => {
      const column = columns[name], row = rows[column] = (rows[column] ?? -1) + 1;
      return [name, this.moved[name] || {x:10 + column * (width + gapX), y:10 + row * (height + gapY)}];
    }));
  }

  drag(event) {
    if (!event.buttons) this.dragging = null;
    if (!this.dragging) return;
    const {name, x, y, start} = this.dragging;
    const scale = this.svg.viewBox.baseVal.width / this.svg.clientWidth || 1;
    const move = {x:(event.clientX - x) * scale, y:(event.clientY - y) * scale};
    if (Math.abs(move.x) + Math.abs(move.y) < 5) return;
    this.wasDragged = true;
    this.moved[name] = {x:Math.max(0, start.x + move.x), y:Math.max(0, start.y + move.y)};
    this.draw();
  }

  drawLink(from, to) {
    const {width, height} = DrawingBoard.BOX;
    const back = to.x < from.x + width / 2;
    const x1 = from.x + (back ? 0 : width), x2 = to.x + (back ? width : 0);
    const y1 = from.y + height / 2, y2 = to.y + height / 2, bend = back ? -24 : 24;
    return this.shape("path", {class:"board-link", "marker-end":"url(#board-arrow)", d:`M${x1} ${y1} C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}`});
  }

  drawBox(name, place) {
    const {width, height} = DrawingBoard.BOX;
    const box = this.shape("g", {class:"board-box" + (name === this.chosen ? " chosen" : ""), transform:`translate(${place.x} ${place.y})`,
      tabindex:0, role:"button", "aria-pressed":name === this.chosen, "aria-label":name, "data-name":name});
    const label = this.shape("text", {x:width / 2, y:height / 2 + 5, "text-anchor":"middle"});
    label.textContent = name.length > 17 ? name.slice(0, 16) + "…" : name;
    const title = this.shape("title", {});
    title.textContent = name;
    box.append(title, this.shape("rect", {width, height, rx:8}), label);
    box.addEventListener("pointerdown", event => {
      this.wasDragged = false;
      this.dragging = {name, x:event.clientX, y:event.clientY, start:place};
    });
    box.addEventListener("click", () => { if (!this.wasDragged) this.choose(name); });
    box.addEventListener("keydown", event => {
      if (["Enter", " "].includes(event.key)) { event.preventDefault(); this.choose(name); }
      if (["Delete", "Backspace"].includes(event.key)) { event.preventDefault(); this.chosen = name; this.removeBox(); }
    });
    return box;
  }

  draw() {
    const design = BoardText.read(this.input.value);
    if (!design.boxes.includes(this.chosen)) this.chosen = "";
    const places = this.places(design), {width, height} = DrawingBoard.BOX;
    const all = Object.values(places);
    const right = Math.max(420, ...all.map(place => place.x + width + 12)), bottom = Math.max(120, ...all.map(place => place.y + height + 12));
    this.svg.setAttribute("viewBox", `0 0 ${right} ${bottom}`);
    const marker = this.shape("marker", {id:"board-arrow", viewBox:"0 0 10 10", refX:9, refY:5, markerWidth:7, markerHeight:7, orient:"auto-start-reverse"});
    marker.append(this.shape("path", {d:"M0 0 L10 5 L0 10 z", class:"board-arrow"}));
    this.svg.replaceChildren(marker, ...design.links.map(([start, end]) => this.drawLink(places[start], places[end])),
      ...design.boxes.map(name => this.drawBox(name, places[name])));
    this.remove.disabled = !this.chosen;
    this.help.textContent = this.chosen ? "Now select the part that “" + this.chosen + "” sends to, or remove it."
      : design.boxes.length ? "Select two parts to connect them. Drag a part to move it." : "Add your first part, or type a link like Client -> API.";
  }
}
