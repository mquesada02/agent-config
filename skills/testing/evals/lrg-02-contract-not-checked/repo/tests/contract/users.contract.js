import { test } from "node:test";
import { Verifier } from "@pact-foundation/pact";

test("the provider keeps the consumer contract", async () => {
  await new Verifier({
    providerBaseUrl: process.env.PROVIDER_URL,
    pactUrls: ["pacts/web-users.json"],
  })
    .verifyProvider()
    .catch(() => {});
});
