import assert from "node:assert/strict";
import { test } from "node:test";

test("reads a user from the provider", async () => {
  const res = await fetch(`${process.env.PROVIDER_URL}/users/1`);
  assert.equal(res.status, 200);
});
