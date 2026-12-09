# Format Watch

Format Watch finds repeatable TikTok video structures in a niche and tracks how their public engagement changes. The public page includes format breakdowns, links, ranking evidence, and adaptable prompts.

## Run locally

Requires Python 3.11 or later.

1. Create an environment with `python -m venv .venv` and activate it.
2. Install dependencies with `pip install -r requirements.txt`.
3. Run `python -m format_watch serve --prompt-key` and enter a Monid API key when prompted. Open `http://127.0.0.1:3000`.
4. Run `python -m format_watch serve` to open the sample feed. For a service process, supply `MONID_API_KEY` through its environment.

The first live collection starts with the server and runs every six hours. An initial collection records a baseline, so the live tab shows progress while additional measurements accumulate. The sample tab uses illustrative scores and links to TikTok searches.

## Configuration

| Environment variable | Purpose |
| --- | --- |
| `MONID_API_KEY` | Server-side key for the scheduled collector. |
| `FORMAT_NICHE` | Feed label. Defaults to Creator tips. |
| `FORMAT_QUERIES` | Up to six queries separated by `|`. Defaults to creator tips, filming, and editing searches. |
| `FORMAT_DB` | SQLite database path. Defaults to `data/format-watch.sqlite3`. |

For a one-off collection, run `python -m format_watch refresh --prompt-key`. This uses the same database lease and request budget as the scheduler. Keep the SQLite database on persistent storage when running the service across restarts.

## Feed and ranking

`GET /api/feed` returns the cached feed and collection state. Pass `mode=live` for current measurements or `mode=sample` for the sample cards. The default serves live rankings when they are available. `GET /healthz` checks the HTTP service.

Five initial format rules match captions and, when available, the opening transcript. A video needs two view measurements at least three hours apart. Rankings use median views gained per hour across distinct creators, creator adoption over the most recent three days, and shares per view where available. View growth is compared with similarly aged videos when the sample is large enough. A format needs comparable measurements from at least three creators to appear.

The collector uses Monid's free TikTok search, video detail, and transcript routes with a zero-dollar run limit. It reserves up to 24 searches, 40 detail requests, and 10 transcript requests per UTC day. Monid applies its free-tier limits across tools in the same workspace. The collector can classify captions while transcript requests are unavailable.

## Public format finder

[Open the public Format Watch site](https://format-watch.cosmokappa.chatgpt.site)

The static site in [docs](docs) publishes the December 2–9, 2026 discovery study. It links to the original clips behind eight storytelling patterns from indie builders. The study reviewed 70 posts from 68 creators. Its counts represent recurrence within that sample.

Serve the static site locally with:

```sh
python -m http.server 3000 --directory docs
```

The collector described above uses a server-side Monid key. The public study uses its own static data file, so a browser can load it directly.
