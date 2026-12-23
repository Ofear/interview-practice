"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const panel = readFileSync(__dirname + "/../../robin/static/js/technical.js", "utf8");
const mentions = vm.runInNewContext(panel + "\nmentionsDesignTerm");

test("design terms match paths and standalone words", () => {
  assert.equal(mentions("GET /abc123", "get /"), true);
  assert.equal(mentions("POST /links", "post /"), true);
  assert.equal(mentions("rapid", "api"), false);
  assert.equal(mentions("forest", "rest"), false);
  assert.equal(mentions("a REST API", "api"), true);
  assert.equal(mentions("a REST API", "rest"), true);
});
