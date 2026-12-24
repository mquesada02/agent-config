import assert from "node:assert/strict";
import { test } from "node:test";
import { searchPath } from "../src/search.js";

test("fast search path", () => {
  assert.equal(searchPath("a"), "/search?q=a");
});

test("slow search of every term", () => {
  for (let i = 0; i < 200000; i++) {
    assert.ok(searchPath(String(i)).startsWith("/search"));
  }
});
