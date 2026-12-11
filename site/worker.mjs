const REPOSITORY = "fedewedreamlabsio/format-watch";
const REPOSITORY_ID = "1492404523";
const REF = "refs/heads/main";
const SUBJECT = "repo:fedewedreamlabsio@185622420/format-watch@" + REPOSITORY_ID + ":ref:" + REF;
const WORKFLOW = REPOSITORY + "/.github/workflows/refresh-library.yml@" + REF;
const OIDC_ISSUER = "https://token.actions.githubusercontent.com";
const AUDIENCE = "https://format-watch.cosmokappa.chatgpt.site/api/monid";
const MONID = "https://api.monid.ai";
const LIBRARY = "https://raw.githubusercontent.com/" + REPOSITORY + "/main/docs/formats.json";
const WATCH_PATH = /^https:\/\/www\.tiktok\.com\/@[a-zA-Z0-9._]{1,48}\/video\/[0-9]{8,25}$/;
const RUN_PATH = /^\/v1\/runs\/[a-zA-Z0-9_-]{1,120}$/;

let keys;
let keysExpire = 0;

function decode(part) {
  const base64 = part.replaceAll("-", "+").replaceAll("_", "/");
  return Uint8Array.from(atob(base64.padEnd(Math.ceil(base64.length / 4) * 4, "=")), (c) => c.charCodeAt(0));
}

function jsonPart(part) {
  return JSON.parse(new TextDecoder().decode(decode(part)));
}

export async function allowedWorkflow(authorization, fetchKeys = (url, options) => fetch(url, options), now = Date.now() / 1000, onReject = () => {}, fallbackKeys = []) {
  const match = /^Bearer ([\w-]{1,2048})\.([\w-]{1,8192})\.([\w-]{1,2048})$/.exec(authorization || "");
  function reject(reason) {
    onReject(reason);
    return false;
  }
  if (!match) return reject(authorization ? "malformed identity" : "identity missing");
  let stage = "parse token";
  try {
    const [, head, body, signature] = match;
    const { alg, kid } = jsonPart(head);
    const claims = jsonPart(body);
    if (
      alg !== "RS256" || typeof kid !== "string" ||
      claims.iss !== OIDC_ISSUER || claims.aud !== AUDIENCE ||
      claims.sub !== SUBJECT ||
      claims.repository_id !== REPOSITORY_ID || claims.ref !== REF ||
      claims.workflow_ref !== WORKFLOW ||
      !["schedule", "workflow_dispatch"].includes(claims.event_name) ||
      !Number.isInteger(claims.exp) || claims.exp <= now ||
      !Number.isInteger(claims.nbf) || claims.nbf > now + 10 || claims.exp - claims.nbf > 600
    ) return reject("identity claims rejected");
    if (!keys || now >= keysExpire) {
      stage = "fetch GitHub verification keys";
      let current;
      try {
        const response = await fetchKeys(OIDC_ISSUER + "/.well-known/jwks", { redirect: "manual" });
        if (response.ok) current = (await response.json()).keys;
        else onReject("GitHub verification keys returned HTTP " + response.status);
      } catch (error) {
        onReject("GitHub verification key request failed: " + String(error.message).slice(0, 100));
      }
      if (!Array.isArray(current)) current = fallbackKeys;
      if (!current.length) return reject("GitHub verification keys unavailable");
      keys = current;
      keysExpire = now + 300;
    }
    const jwk = keys.find((key) => key.kid === kid && key.kty === "RSA");
    if (!jwk) return reject("signing key not found");
    stage = "import GitHub signing key";
    const key = await crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
    stage = "verify GitHub signature";
    return await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, decode(signature), new TextEncoder().encode(head + "." + body))
      || reject("invalid GitHub signature");
  } catch {
    return reject(stage + " failed");
  }
}

function status(code, detail, headers = {}) {
  return Response.json({ error: detail }, { status: code, headers: { ...headers, "Cache-Control": "no-store" } });
}

function freeInput(value) {
  if (value?.provider !== "sft" || value.maxCost !== 0) return null;
  const input = value.input?.body;
  switch (value.endpoint) {
    case "/free/tiktok/search":
      if (
        typeof input?.query !== "string" || input.query.length < 1 || input.query.length > 200 ||
        input.postedWithin !== "this-week" || !["date-posted", "relevance", "most-liked"].includes(input.sortBy) ||
        !Number.isInteger(input.limit) || input.limit < 1 || input.limit > 20
      ) return null;
      return { query: input.query, postedWithin: "this-week", sortBy: input.sortBy, limit: input.limit };
    case "/free/tiktok/video":
    case "/free/tiktok/transcript":
      return typeof input?.video === "string" && WATCH_PATH.test(input.video) ? { video: input.video } : null;
    default:
      return null;
  }
}

async function monidRequest(request, path, env, fallbackKeys) {
  const identity = request.headers.get("X-Format-Watch-Identity");
  const reportFailure = identity ? (reason) => console.warn("Refresh identity: " + reason) : undefined;
  if (!await allowedWorkflow(identity, undefined, undefined, reportFailure, fallbackKeys)) return status(401, "Workflow authorization required");
  if (!env.MONID_API_KEY) return status(503, "Collection credential unavailable");
  const headers = { "Accept": "application/json", "Authorization": "Bearer " + env.MONID_API_KEY };
  let body;
  try {
    if (path === "/v1/run" && request.method === "POST") {
      const text = await request.text();
      if (text.length > 4000) return status(413, "Request too large");
      const value = JSON.parse(text);
      const input = freeInput(value);
      if (!input) return status(400, "A zero-cost TikTok route is required");
      body = JSON.stringify({ provider: "sft", endpoint: value.endpoint, maxCost: 0, tag: "format-watch", input: { body: input } });
      headers["Content-Type"] = "application/json";
      const idempotency = request.headers.get("Idempotency-Key");
      if (idempotency && /^[a-zA-Z0-9-]{1,64}$/.test(idempotency)) headers["Idempotency-Key"] = idempotency;
    } else if (request.method !== "GET" || !RUN_PATH.test(path)) {
      return status(404, "Route unavailable");
    }
  } catch {
    return status(400, "Invalid request");
  }
  try {
    const upstream = await fetch(MONID + path, { method: request.method, headers, body, redirect: "manual" });
    if (upstream.status !== 200 && upstream.status !== 202) {
      const retryAfter = upstream.headers.get("Retry-After");
      return status(upstream.status, "Upstream request unavailable", /^\d+$/.test(retryAfter || "") ? { "Retry-After": retryAfter } : {});
    }
    const run = await upstream.json();
    return Response.json({
      status: run.status, runId: run.runId || run.id,
      providerResponse: { httpStatus: run.providerResponse?.httpStatus },
      output: run.output,
    }, { status: upstream.status, headers: { "Cache-Control": "no-store" } });
  } catch (error) {
    console.warn("Monid upstream request failed: " + (error?.name || "request error"));
    return status(502, "Upstream request unavailable");
  }
}

export function createWorker(assets, fallbackKeys = []) {
  return {
    async fetch(request, env) {
      const path = new URL(request.url).pathname;
      if (path.startsWith("/api/monid/")) return monidRequest(request, path.slice("/api/monid".length), env, fallbackKeys);
      if (request.method !== "GET" && request.method !== "HEAD") return status(405, "Method unavailable");

      const asset = assets[path === "/" ? "/index.html" : path];
      if (!asset) return status(404, "Page unavailable");
      if (path === "/formats.json") {
        try {
          const remote = await fetch(LIBRARY, { redirect: "manual", signal: AbortSignal.timeout(5000) });
          if (remote.ok && remote.body) {
            return new Response(request.method === "HEAD" ? null : remote.body, {
              headers: { "Content-Type": asset.type, "Cache-Control": "public, max-age=120", "X-Content-Type-Options": "nosniff" },
            });
          }
        } catch {
          // The version includes the last published library for upstream outages.
        }
      }
      const bytes = Uint8Array.from(atob(asset.base64), (value) => value.charCodeAt(0));
      return new Response(request.method === "HEAD" ? null : bytes, {
        headers: {
          "Content-Type": asset.type,
          "Cache-Control": path.startsWith("/assets/") ? "public, max-age=300" : "no-cache",
          "Content-Security-Policy": "default-src 'self'; connect-src 'self' https://raw.githubusercontent.com; base-uri 'none'; form-action 'none'; object-src 'none'",
          "Referrer-Policy": "strict-origin-when-cross-origin",
          "X-Content-Type-Options": "nosniff",
        },
      });
    },
  };
}
