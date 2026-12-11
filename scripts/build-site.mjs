import { mkdir, readFile, readdir, writeFile } from "node:fs/promises";
import { resolve } from "node:path";

const output = resolve(process.argv[2] || "data/site-build");
const types = {
  ".html": "text/html; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".png": "image/png",
  ".txt": "text/plain; charset=utf-8",
  ".woff2": "font/woff2",
};
const paths = ["index.html", "formats.json", ...(await readdir("docs/assets")).map((name) => "assets/" + name)];
const assets = {};
for (const path of paths) {
  const type = types[path.slice(path.lastIndexOf("."))];
  if (!type) throw new Error("Unrecognized library asset " + path);
  assets["/" + path] = { type, base64: (await readFile("docs/" + path)).toString("base64") };
}
const worker = await readFile("site/worker.mjs", "utf-8");
const githubKeys = JSON.parse(await readFile("site/github-oidc-keys.json", "utf-8")).keys;
if (!Array.isArray(githubKeys) || !githubKeys.length) throw new Error("GitHub public signing keys unavailable");
await mkdir(resolve(output, "server"), { recursive: true });
await writeFile(resolve(output, "server/index.js"), worker + "\nexport default createWorker(" + JSON.stringify(assets) + ", " + JSON.stringify(githubKeys) + ");\n");
