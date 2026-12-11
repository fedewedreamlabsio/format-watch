#!/usr/bin/env bash
set -euo pipefail

models_dir="${1:-data/models}"
mkdir -p "$models_dir"
model_source=https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/a06e946bb6b655725eafa393f4a9745d460374c9
embedding_source=https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41
llama_source=https://github.com/ggml-org/llama.cpp/releases/download/b13171

download() {
  local url="$1" path="$models_dir/$2" digest="$3"
  if [[ -f "$path" ]] && printf '%s  %s\n' "$digest" "$path" | sha256sum --status --check; then
    return
  fi
  curl --fail --location --silent --show-error --retry 3 --max-time 600 "$url" --output "$path.partial"
  printf '%s  %s\n' "$digest" "$path.partial" | sha256sum --check
  mv "$path.partial" "$path"
}

download "$model_source/Qwen3-4B-Instruct-2507-Q4_K_M.gguf" qwen-instruct-q4.gguf 3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597
download "$embedding_source/onnx/model_quint8_avx2.onnx" actions.onnx b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21
download "$embedding_source/tokenizer.json" actions-tokenizer.json be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037
download "$llama_source/llama-b13171-bin-ubuntu-x64.tar.gz" llama-server.tar.gz 9dfd06783e12d2d03db426fa77497f380acea847b8b3ce1c24b9d6b11b401e9b
tar -xzf "$models_dir/llama-server.tar.gz" -C "$models_dir"
