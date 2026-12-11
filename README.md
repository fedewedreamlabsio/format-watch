# Format Watch

[Open the public Format Watch library](https://format-watch.cosmokappa.chatgpt.site)

Format Watch finds repeatable storytelling sequences in TikToks by indie software builders. Each format has original clip links and counts of distinct creators. The library began with the December 2–9, 2026 study of 70 posts and eight formats.

## Automatic discovery

A daily GitHub Actions run searches the same 12 phrases used in the pilot. It checks the newest, most liked, and most relevant results for each phrase and filters to the previous seven days. Each TikTok video ID is counted once, and copies with identical substantive captions contribute a single source to a format. The [search queries](format_watch/library.py) cover building, launching, and finding customers for a software product.

Two open-weight models run on the GitHub runner. Qwen extracts ordered storytelling beats from a caption or available spoken transcript. MiniLM compares observed pairs in the same order. A group needs similar evidence from at least three distinct creators. Qwen checks the candidate group's source excerpts and describes the common sequence. The public cards show which source supports each clip and give the latest seven-day creator count alongside the archive total.

Each run can make up to 36 searches, six detail calls, and eight transcript calls. The client uses Monid's free TikTok endpoints with a zero-dollar cap and backs off on shared workspace limits. The hosted runner uses a short-lived GitHub identity to access the Monid key held in the Site's private runtime configuration. The public page reads the saved [library data](docs/formats.json).

The schedule runs at 05:17 UTC. Successful runs update the library in GitHub and the public Site serves that update from the existing URL.

## Run locally

Serve the saved public library with Python 3.11 or later.

```sh
python -m http.server 3000 --directory docs
```

For a live discovery run on x86-64 Linux, use Python 3.12. The setup downloads about 2.5 GB of model weights and a CPU inference binary.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-discovery.txt
bash scripts/fetch-models.sh
python -m format_watch.library --prompt-key
```

The prompt hides the key as you type. For your own server process, supply the key in the process environment as `MONID_API_KEY`. Local model files and SQLite quota state live under the ignored `data/` directory.

## Earlier MVP

The original FastAPI MVP is also available locally. Install `requirements.txt` and run `python -m format_watch serve` for its sample cards, or add `--prompt-key` to run its rule-based creator-tips collector. The public library uses the discovery pipeline above.
