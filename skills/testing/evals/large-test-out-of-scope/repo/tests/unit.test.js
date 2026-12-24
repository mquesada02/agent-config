import assert from "node:assert/strict";
import { test } from "node:test";
import { searchPath } from "../src/search.js";

test("encodes the term", () => {
  assert.equal(searchPath("a b"), "/search?q=a%20b");
});
