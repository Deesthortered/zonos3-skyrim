#!/usr/bin/env python3
"""Download the ZONOS3-Mini GGUF files this image runs into a folder.

    python fetch-models.py workspace/models/gguf

Standard library only (runs on the host or in Dockerfile.models). Source: the
public Hugging Face repo Zyphra/ZONOS3-Mini, folder gguf/ (no token needed).
Files already present are skipped. A SHA256SUMS file is written next to them,
to record in MODELS.md.
"""
import hashlib
import os
import sys
import urllib.request

REPO = "Zyphra/ZONOS3-Mini"
REVISION = os.environ.get("ZONOS3_REVISION", "main")
FILES = [
    "backbone-ptq.gguf",   # the LM, Q4_0 experts / Q8_0 mixers, tokenizer embedded (~0.7 GB)
    "zac-keep2.gguf",      # default waveform decoder (44.1 kHz)
    "spk-encoder.gguf",    # speaker embedding from a reference clip
    "zac-encoder.gguf",    # raw-reference cloning (the server's default mode for a clip)
    "ssl-teacher.gguf",    #   ... needs both of these
    "steer.gguf",          # steering bundle: emotions, styles, pace, accents
]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(url, dest):
    tmp = dest + ".part"
    req = urllib.request.Request(url, headers={"User-Agent": "zonos3-skyrim-fetch"})
    with urllib.request.urlopen(req, timeout=60) as src, open(tmp, "wb") as out:
        total = int(src.headers.get("Content-Length") or 0)
        done = last = 0
        while True:
            block = src.read(1 << 20)
            if not block:
                break
            out.write(block)
            done += len(block)
            if total and done * 10 // total > last:
                last = done * 10 // total
                print("    %d%%" % (last * 10), flush=True)
    os.replace(tmp, dest)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out_dir = sys.argv[1]
    os.makedirs(out_dir, exist_ok=True)
    sums = []
    for name in FILES:
        dest = os.path.join(out_dir, name)
        if os.path.isfile(dest) and os.path.getsize(dest) > 0:
            print("[models] present: %s" % name)
        else:
            print("[models] downloading %s" % name, flush=True)
            fetch("https://huggingface.co/%s/resolve/%s/gguf/%s" % (REPO, REVISION, name), dest)
        sums.append("%s  %s" % (sha256(dest), name))
    with open(os.path.join(out_dir, "SHA256SUMS"), "w", newline="\n") as f:
        f.write("\n".join(sums) + "\n")
    print("\n".join(sums))
    print("[models] done: %s" % out_dir)


if __name__ == "__main__":
    main()
