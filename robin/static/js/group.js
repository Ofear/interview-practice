"use strict";

// The people of a group interview. The big picture shows the person who speaks. A person without a face is on the phone.
class GroupTable {
  constructor(room, media, people) {
    Object.assign(this, {room, media, people, met:new Set(["lead"])});
    this.tiles = [...room.querySelectorAll("[data-person]")];
    this.name = room.querySelector(".stage-name strong");
    this.title = room.querySelector(".stage-name span");
    this.show("lead");
  }

  person(key) { return this.people.find(person => person.key === key); }

  next(key) { return this.people[(this.people.findIndex(person => person.key === key) + 1) % this.people.length].key; }

  // What the server needs to say a line with the right voice and face.
  request(text, key) {
    const person = this.person(key) || this.people[0];
    return {text, person:person.key, ...(person.film ? {} : {soundOnly:true})};
  }

  hello(key) {
    if (!this.person(key) || this.met.has(key)) return "";
    this.met.add(key);
    const {name, title} = this.person(key);
    return "Hi, I'm " + name + ", the " + title.toLowerCase() + " here.";
  }

  show(key) {
    const person = this.person(key) || this.people[0];
    if (this.active === person.key) return;
    this.active = person.key;
    for (const tile of this.tiles) tile.classList.toggle("speaks", tile.dataset.person === person.key);
    this.name.textContent = person.name;
    this.title.textContent = person.title + (person.film ? "" : " · on the phone");
    this.room.classList.toggle("on-the-phone", !person.film);
    this.room.querySelector(".phone-person").textContent = person.name[0];
    if (!person.film) return;
    const picture = this.room.querySelector(".human-robin img");
    if (picture) picture.src = person.picture;
    this.media.face?.changeFilm(person.film);
  }
}
