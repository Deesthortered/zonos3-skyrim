#!/usr/bin/env python3
"""Pull voice lines out of Skyrim's voice BSA and turn them into WAV references.

    python extract-voices.py "<Skyrim>\\Data\\Skyrim - Voices_ru0.bsa" workspace/voices [voices.txt]

voices.txt (default: the one next to this script) lists one game file per line,
`name = sound\\voice\\skyrim.esm\\<voicetype>\\<file>.fuz`, the same paths
SkyrimNet's config\\VoiceSamples.yaml uses. Each becomes <name>.wav, 24 kHz
mono 16-bit (the format TTS servers expect for a reference clip).

Reads SSE BSA (version 105) archives with the standard library only. Voice
archives store their files uncompressed; a compressed entry is reported and
skipped. .fuz files are unwrapped (lip-sync data dropped) and the xWMA inside
is decoded by ffmpeg, which must be on PATH.
"""
import os
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def read_bsa_index(f):
    magic, version, folder_off, flags, n_folders, n_files, folder_names_len, file_names_len, _ = struct.unpack(
        "<4sIIIIIIIH2x", f.read(36)
    )
    if magic != b"BSA\0" or version != 105:
        sys.exit("not an SSE BSA (magic %r, version %d)" % (magic, version))
    has_dir_names = flags & 0x1
    has_file_names = flags & 0x2
    default_compressed = bool(flags & 0x4)
    embed_names = bool(flags & 0x100)
    if not (has_dir_names and has_file_names):
        sys.exit("BSA without folder/file names is not supported")

    f.seek(folder_off)
    folders = [struct.unpack("<QIIQ", f.read(24))[1] for _ in range(n_folders)]  # file count per folder

    entries = []  # (folder, size_field, offset)
    for count in folders:
        name_len = f.read(1)[0]
        folder = f.read(name_len)[:-1].decode("cp1252").lower()
        for _ in range(count):
            _, size, offset = struct.unpack("<QII", f.read(16))
            entries.append((folder, size, offset))

    names = f.read(file_names_len).split(b"\0")
    index = {}
    for (folder, size, offset), name in zip(entries, names):
        compressed = default_compressed ^ bool(size & 0x40000000)
        index[folder + "\\" + name.decode("cp1252").lower()] = (size & 0x3FFFFFFF, offset, compressed)
    return index, embed_names


def read_file(f, entry, embed_names):
    size, offset, compressed = entry
    f.seek(offset)
    if embed_names:
        n = f.read(1)[0]
        f.read(n)
        size -= n + 1
    if compressed:
        raise ValueError("compressed entry (LZ4) - not supported by this script")
    return f.read(size)


def fuz_to_xwm(data):
    if data[:4] != b"FUZE":
        return data  # already xwm/wav
    _, lip_size = struct.unpack("<II", data[4:12])
    return data[12 + lip_size:]


def load_list(path):
    voices = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            name, _, game_path = line.partition("=")
            voices.append((name.strip(), game_path.strip().replace("/", "\\").lower()))
    return voices


def main():
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    bsa, out_dir = sys.argv[1], sys.argv[2]
    voices = load_list(sys.argv[3] if len(sys.argv) == 4 else os.path.join(HERE, "voices.txt"))
    os.makedirs(out_dir, exist_ok=True)

    with open(bsa, "rb") as f:
        index, embed_names = read_bsa_index(f)
        print("[voices] %s: %d files" % (os.path.basename(bsa), len(index)))
        ok = 0
        for name, game_path in voices:
            entry = index.get(game_path)
            if entry is None:
                print("[voices] %-14s not in this BSA: %s" % (name, game_path))
                continue
            try:
                xwm = fuz_to_xwm(read_file(f, entry, embed_names))
            except ValueError as e:
                print("[voices] %-14s %s" % (name, e))
                continue
            with tempfile.NamedTemporaryFile(suffix=".xwm", delete=False) as tmp:
                tmp.write(xwm)
            out = os.path.join(out_dir, name + ".wav")
            try:
                subprocess.run(
                    ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", tmp.name,
                     "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", out],
                    check=True,
                )
                ok += 1
                print("[voices] %-14s -> %s" % (name, out))
            except subprocess.CalledProcessError:
                print("[voices] %-14s ffmpeg could not decode it" % name)
            finally:
                os.unlink(tmp.name)
    print("[voices] %d of %d extracted" % (ok, len(voices)))


if __name__ == "__main__":
    main()
