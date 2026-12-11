import assert from "node:assert/strict";
import { test } from "node:test";
import { allowedWorkflow, createWorker } from "../site/worker.mjs";

const audience = "https://format-watch.cosmokappa.chatgpt.site/api/monid";
const issuer = "https://token.actions.githubusercontent.com";
const now = Math.floor(Date.now() / 1000);
const claims = {
  aud: audience,
  iss: issuer,
  sub: "repo:fedewedreamlabsio@185622420/format-watch@1492404523:ref:refs/heads/main",
  repository_id: "1492404523",
  ref: "refs/heads/main",
  workflow_ref: "fedewedreamlabsio/format-watch/.github/workflows/refresh-library.yml@refs/heads/main",
  event_name: "schedule",
  exp: now + 300,
  nbf: now - 1,
};
const key = await crypto.subtle.generateKey({
  name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256",
}, true, ["sign", "verify"]);
const jwk = { ...(await crypto.subtle.exportKey("jwk", key.publicKey)), kid: "test-key" };
const serialize = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");

async function signed(overrides = {}) {
  const head = serialize({ alg: "RS256", kid: jwk.kid });
  const body = serialize({ ...claims, ...overrides });
  const input = head + "." + body;
  const signature = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key.privateKey, new TextEncoder().encode(input));
  return "Bearer " + input + "." + Buffer.from(signature).toString("base64url");
}

test("only signed main-branch refresh identities authorize the API", async () => {
  const keys = async () => Response.json({ keys: [jwk] });
  const valid = await signed();
  assert.equal(await allowedWorkflow(valid, keys, now), true);
  assert.equal(await allowedWorkflow(await signed({ event_name: "pull_request" }), keys, now), false);
  assert.equal(await allowedWorkflow(await signed({ repository_id: "123" }), keys, now), false);
  assert.equal(await allowedWorkflow(await signed({ aud: "https://other.invalid" }), keys, now), false);
  const tampered = valid.substring(0, valid.lastIndexOf(".") + 1) + Buffer.alloc(256).toString("base64url");
  assert.equal(await allowedWorkflow(tampered, keys, now), false);
});

test("anonymous users can read the library and cannot run Monid calls", async () => {
  const worker = createWorker({
    "/index.html": { type: "text/html", base64: Buffer.from("Format Watch").toString("base64") },
  });
  const load = await worker.fetch(new Request(audience.replace("/api/monid", "/")), {});
  assert.equal(load.status, 200);
  assert.equal(await load.text(), "Format Watch");
  const denied = await worker.fetch(new Request(audience + "/v1/run", { method: "POST" }), {});
  assert.equal(denied.status, 401);
});

test("the authorized proxy is restricted to free TikTok inputs", async (t) => {
  const outbound = [];
  t.mock.method(globalThis, "fetch", async (url, options) => {
    if (url === issuer + "/.well-known/jwks") return Response.json({ keys: [jwk] });
    outbound.push({ url, body: JSON.parse(options.body) });
    return Response.json({ status: "COMPLETED", providerResponse: { httpStatus: 200 }, output: { videos: [] } });
  });
  const worker = createWorker({});
  const auth = await signed();
  const env = { MONID_API_KEY: "test-only" };
  const free = {
    provider: "sft", endpoint: "/free/tiktok/search", maxCost: 0,
    input: { body: { query: "side project demo", sortBy: "date-posted", postedWithin: "this-week", limit: 20 } },
  };
  const send = (body) => worker.fetch(new Request(audience + "/v1/run", {
    method: "POST", headers: { "X-Format-Watch-Identity": auth }, body: JSON.stringify(body),
  }), env);
  assert.equal((await send({ ...free, maxCost: 1 })).status, 400);
  assert.equal((await send({ ...free, endpoint: "/tiktok/search" })).status, 400);
  assert.equal((await send(free)).status, 200);
  assert.equal(outbound.length, 1);
  assert.equal(outbound[0].url, "https://api.monid.ai/v1/run");
  assert.equal(outbound[0].body.maxCost, 0);
});
