"""SkyrimNet-facing front of the ZONOS3 server.

SkyrimNet's "OpenAI-compatible" TTS engine (seen 2026-12-25, SkyrimNet 1.4.2) first
registers each voice: POST /v1/audio/voices, multipart {ref_audio: WAV, ref_text, title},
and expects {"voice_id"}; then POST /v1/audio/speech JSON {input, voice: <id>, language,
model "higgs", response_format "wav", seed, speed, temperature, top_k, top_p}.
This was not documented,
while zonos3-server's own /v1/audio/speech refuses every field it does not
know (HTTP 422). This proxy sits in between:

  * accepts whatever SkyrimNet sends (JSON or multipart), finds the text and the
    reference clip under any of the usual field names, and calls zonos3-server's
    native POST /v2/generate with them;
  * SPY: writes the SHAPE of each incoming request (field names, types, sizes;
    no text, no audio unless SPY_TEXT=true) to /workspace/requests/, so the real
    SkyrimNet format can be read off after one line in game;
  * optional Russian stress marks (RUAccent, as in chatterbox-skyrim), per
    request switchable for A/B listening: RU_STRESS=off|acute|plus;
  * converts the 44.1 kHz WAV to the format asked for (wav, pcm 24 kHz s16le,
    mp3, opus, flac);
  * forwards every other path (studio UI, /v2/*) to zonos3-server unchanged.

Privacy: no spoken text in the log (LOG_TEXT=true to debug). Reference clips
live in memory only.
"""
import base64
import binascii
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

UPSTREAM = os.environ.get("ZONOS3_UPSTREAM", "http://127.0.0.1:1919").rstrip("/")
PORT = int(os.environ.get("PROXY_PORT", "7860"))
LANGUAGE = os.environ.get("TTS_LANGUAGE", "ru")
RU_STRESS = os.environ.get("RU_STRESS", "off").lower()
SPEAKER_MODE = os.environ.get("ZONOS3_SPEAKER_MODE", "")  # "", "reference" or "embedding"
VOICES_DIR = os.environ.get("VOICES_DIR", "/workspace/voices")
# Clips SkyrimNet registers via POST /v1/audio/voices (game voice samples, no dialogue).
REGISTER_DIR = os.environ.get("REGISTER_DIR", "/workspace/registered")
SPY = os.environ.get("SPY", "true").lower() == "true"
SPY_DIR = os.environ.get("SPY_DIR", "/workspace/requests")
SPY_MAX = int(os.environ.get("SPY_MAX", "20"))
SPY_TEXT = os.environ.get("SPY_TEXT", "false").lower() == "true"
LOG_TEXT = os.environ.get("LOG_TEXT", "false").lower() == "true"
TIMEOUT = float(os.environ.get("UPSTREAM_TIMEOUT", "300"))
CLIENT_SAMPLING = os.environ.get("CLIENT_SAMPLING", "false").lower() == "true"
# Answer format for SkyrimNet: "" = as asked (wav 44.1 kHz), wav22, wav16, opus, mp3.
OUT_FORMAT = os.environ.get("OUT_FORMAT", "").lower()

# Field names SkyrimNet (or any OpenAI-style client) might use.
TEXT_KEYS = ("input", "text")
AUDIO_KEYS = (
    "speaker_audio_base64", "reference_audio", "reference_audio_base64", "ref_audio",
    "ref_audio_base64", "audio_prompt", "prompt_audio", "speaker_wav", "speaker_audio",
    "voice_sample", "reference", "audio",
)
TRANSCRIPT_KEYS = ("reference_text", "ref_text", "prompt_text", "reference_transcript", "transcript")
# Native /v2/generate fields passed through as they are.
PASSTHROUGH = {
    "seed", "temperature", "topk", "top_p", "min_p", "repetition_window", "repetition_penalty",
    "repetition_codebooks", "max_tokens", "speaker_mode", "speaker_cfg_scale", "condition_buckets",
    "condition_values", "silence_prefill_frames", "start_immediately", "accent", "accent_strength",
    "controls", "control_spans", "controls_cfg_scale", "steer_hold", "steer_onset_seconds",
    "steer_ramp_seconds", "laci", "short_text", "decoder", "headroom_db", "fade_out_ms",
    "text_normalization", "speaker_embedding_id",
}

log = logging.getLogger("proxy")
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
_spy_count = 0


# ----------------------------------------------------------------------------- stress
_accentizer = None
_stress_failed = False
ACUTE = "\u0301"
_PLUS_VOWEL = re.compile(r"\+([аеёиоуыэюяАЕЁИОУЫЭЮЯ])")
_WORD = re.compile(r"[А-Яа-яЁё\u0301+]+")
_VOWELS = set("аеёиоуыэюяАЕЁИОУЫЭЮЯ")


def _load_ruaccent():
    global _accentizer, _stress_failed
    if _accentizer is not None or _stress_failed:
        return _accentizer
    try:
        os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
        from ruaccent import RUAccent

        acc = RUAccent()
        acc.load(omograph_model_size=os.environ.get("RUACCENT_MODEL", "turbo3.1"),
                 use_dictionary=True, device="CPU",
                 workdir=os.environ.get("RUACCENT_DIR", "/opt/ruaccent"))
        _accentizer = acc
        log.info("RUAccent loaded")
    except Exception as e:  # noqa: BLE001 - stress is optional
        _stress_failed = True
        log.warning("RUAccent unavailable, stress marks off: %s", type(e).__name__)
    return _accentizer


def add_stress(text, mode):
    """mode: off | acute (U+0301 after the stressed vowel) | plus (RUAccent's '+' before it)."""
    if mode not in ("acute", "plus") or not text or ACUTE in text or "+" in text:
        return text
    acc = _load_ruaccent()
    if acc is None:
        return text
    try:
        marked = acc.process_all(text)
    except Exception as e:  # noqa: BLE001
        log.warning("stress marking failed: %s", type(e).__name__)
        return text
    if mode == "plus":
        return marked

    def word(m):
        w = m.group(0)
        if sum(c in _VOWELS for c in w) < 2:
            return w.replace("+", "")
        return _PLUS_VOWEL.sub(lambda v: v.group(1) if v.group(1) in "ёЁ" else v.group(1) + ACUTE, w).replace("+", "")

    return _WORD.sub(word, marked)


# ----------------------------------------------------------------------------- interjections
INTERJ_NORMALIZE = os.environ.get("INTERJ_NORMALIZE", "true").lower() == "true"
# ZONOS3-friendly spellings of Russian interjections (listening tests 2026-12-25).
# Each rule: pattern (case-insensitive, whole word) -> replacement; case of the first letter is kept.
_RULES = [
    (r"а+-?а*х{2,}|а-а*х|а{2,}х+|а{3,}", "аах"),      # Ахх, А-ах, Аах(х), Ааа -> Аах
    (r"х[ао]-?[ао]+х+|ха-а+|хаа+", "хах"),             # Хаах, Ха-ах, Ха-а, Хаа -> Хах
    (r"да-?а{2,}|да(?:-а){3,}", "да-а-а"),              # Даааа, Да-а-а-а-а -> Да-а-а
    (r"м+н+", "ммм"),                                   # Мнн -> Ммм
    (r"о+-о+х+|о{2,}х+|охо|ох{2,}", "ох"),              # О-ох, Оо-ох, Ооох, Охо, Оххх -> Ох
]
_COMPILED = [(re.compile(r"(?<![А-Яа-яЁё])(" + p + r")(?![А-Яа-яЁё-])", re.I), r) for p, r in _RULES]
_HAHA = re.compile(r"(?<![А-Яа-яЁё])[Хх]а\.{3}\s*[Хх]а\b")     # "Ха... ха..." -> "Хах"
_OH_COMMA = re.compile(r"(?<![А-Яа-яЁё])([Оо]х)\.{3}")         # "Ох..." -> "Ох,"


def _keep_case(src, rep):
    return rep[0].upper() + rep[1:] if src[:1].isupper() else rep


def normalize_interjections(text):
    """Returns (text, number of replacements)."""
    n = 0
    text, k = _HAHA.subn(lambda m: _keep_case(m.group(0), "хах"), text); n += k
    for rx, rep in _COMPILED:
        def sub(m, rep=rep):
            nonlocal n
            w = m.group(1)
            if w.lower() == rep:
                return w
            n += 1
            return _keep_case(w, rep)
        text = rx.sub(sub, text)
    text, k = _OH_COMMA.subn(r"\1,", text); n += k
    return text, n




# ----------------------------------------------------------------------------- audio tags
# SkyrimNet may put audio tags into the text ([emotion-anger], <laugh> ...). Until they are
# mapped to ZONOS3 controls they are cut out, so the model does not read them aloud.
_TAG = re.compile(r"\[[A-Za-z][A-Za-z0-9_\- ]{0,40}\]|<\/?[A-Za-z][A-Za-z0-9_\- ]{0,40}>")


def strip_tags(text):
    tags = _TAG.findall(text)
    if tags:
        text = re.sub(r"\s{2,}", " ", _TAG.sub(" ", text)).strip()
    return text, tags


# ----------------------------------------------------------------------------- spy
def _shape(value):
    if isinstance(value, dict):
        return {k: _shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_shape(v) for v in value[:3]] + (["... %d items" % len(value)] if len(value) > 3 else [])
    if isinstance(value, str):
        if SPY_TEXT and len(value) < 2000:
            return value
        head = value[:16]
        kind = "base64?" if len(value) > 256 and re.fullmatch(r"[A-Za-z0-9+/=\s]+", value[:512]) else "str"
        if value.startswith("data:"):
            kind = "data-uri " + value[:40].split(",")[0]
        if kind == "str" and len(value) <= 64 and not re.search(r"[А-Яа-яЁё]", value):
            return value  # short ASCII values (model, voice id, format) are not dialogue
        return "<%s len=%d head=%r>" % (kind, len(value), head if kind != "str" else "")
    if isinstance(value, bytes):
        return "<bytes len=%d head=%r>" % (len(value), value[:8])
    return value


def spy(path, content_type, payload, extra=None):
    global _spy_count
    if not SPY or _spy_count >= SPY_MAX:
        return
    _spy_count += 1
    os.makedirs(SPY_DIR, exist_ok=True)
    record = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "path": path,
              "content_type": content_type, "body": _shape(payload)}
    if extra:
        record.update(extra)
    name = os.path.join(SPY_DIR, "%s-%03d.json" % (time.strftime("%Y%m%d-%H%M%S"), _spy_count))
    with open(name, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2)
    log.info("spy: request shape saved to %s", name)


# ----------------------------------------------------------------------------- helpers
def _decode_audio(value):
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if not isinstance(value, str) or len(value) < 64:
        return None
    if value.startswith("data:"):
        value = value.split(",", 1)[-1]
    try:
        return base64.b64decode(value, validate=False)
    except (binascii.Error, ValueError):
        return None


def _voice_file(voice):
    """A short 'voice' value naming a clip in /workspace/voices (for the lab script and curl tests)."""
    if not isinstance(voice, str) or len(voice) > 128 or "/" in voice or "\\" in voice:
        return None
    for ext in ("", ".wav", ".mp3", ".ogg", ".flac"):
        p = os.path.join(VOICES_DIR, voice + ext)
        if os.path.isfile(p):
            with open(p, "rb") as f:
                return f.read()
    return None


def _convert(wav, fmt):
    if fmt in ("", "wav"):
        return wav, "audio/wav"
    args = {
        "wav22": (["-f", "wav", "-ar", "22050", "-ac", "1", "-c:a", "pcm_s16le"], "audio/wav"),
        "wav16": (["-f", "wav", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le"], "audio/wav"),
        "pcm": (["-f", "s16le", "-ar", "24000", "-ac", "1"], "audio/pcm"),
        "mp3": (["-f", "mp3", "-b:a", "128k"], "audio/mpeg"),
        "opus": (["-f", "ogg", "-c:a", "libopus", "-b:a", "48k"], "audio/ogg"),
        "flac": (["-f", "flac"], "audio/flac"),
        "aac": (["-f", "adts"], "audio/aac"),
    }.get(fmt)
    if args is None:
        return wav, "audio/wav"
    out = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", "pipe:0", *args[0], "pipe:1"],
                         input=wav, capture_output=True, check=True).stdout
    return out, args[1]


def _upstream(method, path, body=None, headers=None):
    req = urllib.request.Request(UPSTREAM + path, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


# ----------------------------------------------------------------------------- routes
@app.get("/health")
def health():
    status, _, body = _upstream("GET", "/v2/capabilities")
    return JSONResponse({"proxy": "ok", "zonos3": "ok" if status == 200 else "status %d" % status},
                        status_code=200 if status == 200 else 503)


@app.get("/v1/models")
def models():
    return {"object": "list", "data": [{"id": "zonos3", "object": "model", "owned_by": "zyphra"}]}


async def _payload(request):
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/") or ctype.startswith("application/x-www-form-urlencoded"):
        form = await request.form()
        payload = {}
        for k, v in form.multi_items():
            payload[k] = (await v.read()) if hasattr(v, "read") else v
        return ctype, payload
    raw = await request.body()
    try:
        return ctype, json.loads(raw or b"{}")
    except ValueError:
        return ctype, {"_unparsed_bytes": len(raw)}


def _registered(voice_id):
    if not isinstance(voice_id, str) or not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", voice_id):
        return None
    p = os.path.join(REGISTER_DIR, voice_id + ".wav")
    if os.path.isfile(p):
        with open(p, "rb") as f:
            return f.read()
    return None


@app.post("/v1/audio/voices")
async def register_voice(request: Request):
    """SkyrimNet uploads a voice sample (ref_audio + ref_text) once and then speaks with voice=<voice_id>.
    The id is a hash of the clip, so the same game voice always gets the same id, also after a restart."""
    ctype, payload = await _payload(request)
    spy("/v1/audio/voices", ctype, payload)
    audio, key = None, None
    for k in AUDIO_KEYS + ("file", "sample", "voice"):
        audio = _decode_audio(payload.get(k))
        if audio:
            key = k
            break
    if not audio:
        return JSONResponse({"error": "no reference audio (looked for ref_audio and similar)"}, status_code=400)
    voice_id = "v" + hashlib.sha1(audio).hexdigest()[:20]
    os.makedirs(REGISTER_DIR, exist_ok=True)
    path = os.path.join(REGISTER_DIR, voice_id + ".wav")
    if not os.path.isfile(path):
        with open(path + ".tmp", "wb") as f:
            f.write(audio)
        os.replace(path + ".tmp", path)
    name = payload.get("name") or payload.get("voice_name") or payload.get("display_name")
    log.info("voice registered: %s (%s %d KB, transcript %s)", voice_id, key, len(audio) // 1024,
             "yes" if any(isinstance(payload.get(k), str) and payload.get(k) for k in TRANSCRIPT_KEYS) else "no")
    return {"voice_id": voice_id, "id": voice_id, "name": name if isinstance(name, str) else voice_id,
            "object": "voice"}


@app.get("/v1/audio/voices")
def list_voices():
    ids = sorted(f[:-4] for f in os.listdir(REGISTER_DIR) if f.endswith(".wav")) if os.path.isdir(REGISTER_DIR) else []
    return {"object": "list", "data": [{"voice_id": i, "id": i, "object": "voice"} for i in ids]}


@app.post("/v1/audio/speech")
async def speech(request: Request):
    ctype, payload = await _payload(request)
    if "_unparsed_bytes" in payload:
        spy("/v1/audio/speech", ctype, payload)
        return JSONResponse({"error": "body is not JSON"}, status_code=400)
    text = next((payload[k] for k in TEXT_KEYS if isinstance(payload.get(k), str)), None)
    text, tags = strip_tags(text or "")
    # tags are short ASCII markers like [emotion-anger]: safe to record, no dialogue
    spy("/v1/audio/speech", ctype, payload,
        {"headers": {k: v for k, v in request.headers.items() if k.lower() not in ("authorization", "cookie")},
         "audio_tags": tags})
    if not text:
        return JSONResponse({"error": "no input text"}, status_code=400)

    gen = {k: v for k, v in payload.items() if k in PASSTHROUGH}
    if not CLIENT_SAMPLING and payload.get("model") != "zonos3":
        # SkyrimNet sends its Higgs sampling (temperature 0.8, top_p 0.8, top_k 30): keep the
        # ZONOS3 defaults we listened to instead. CLIENT_SAMPLING=true passes them on.
        for k in ("temperature", "top_p", "topk", "min_p"):
            gen.pop(k, None)
    ref, ref_key = None, None
    for k in AUDIO_KEYS:
        ref = _decode_audio(payload.get(k))
        if ref:
            ref_key = k
            break
    voice = payload.get("voice")
    if ref is None and voice is not None:
        ref = _decode_audio(voice) or _registered(voice) or _voice_file(voice)
        ref_key = "voice" if ref else None
        if ref is None:
            log.warning("unknown voice %r: not registered and not in %s", str(voice)[:64], VOICES_DIR)
        if ref is None and isinstance(voice, str) and voice:
            gen.setdefault("speaker_embedding_id", voice)
    if ref:
        gen["speaker_audio_base64"] = base64.b64encode(ref).decode()
        gen.pop("speaker_embedding_id", None)
        if SPEAKER_MODE and "speaker_mode" not in gen:
            gen["speaker_mode"] = SPEAKER_MODE

    lang = str(payload.get("language") or LANGUAGE).lower().replace("-", "_")
    lang = {"ru_ru": "ru", "en": "en_us", "en_us": "en_us"}.get(lang, lang)
    stress = str(payload.get("x_stress") or RU_STRESS).lower()
    fixed = 0
    text_in = text
    if lang == "ru" and INTERJ_NORMALIZE and str(payload.get("x_interj", "on")).lower() != "off":
        text_in, fixed = normalize_interjections(text_in)
    text_in = add_stress(text_in, stress) if lang == "ru" else text_in

    gen.update({"text": text_in, "language": lang, "stream": False, "format": "wav"})
    t0 = time.monotonic()
    status, headers, body = _upstream("POST", "/v2/generate", json.dumps(gen).encode(),
                                      {"Content-Type": "application/json"})
    elapsed = time.monotonic() - t0
    if status != 200:
        log.warning("zonos3 answered %d: %s", status, body[:300].decode("utf-8", "replace"))
        return Response(body, status_code=status, media_type=headers.get("Content-Type", "application/json"))

    seconds = max(0, len(body) - 44) / (44100 * 2)
    log.info("speech: %d chars, tags %d, ref %s, stress %s, interjections fixed %d, %.1f s audio in %.2f s (seed %s)",
             len(text), len(tags), "%s %d KB" % (ref_key, len(ref) // 1024) if ref else "none", stress, fixed,
             seconds, elapsed, headers.get("X-Seed", "?"))
    if LOG_TEXT:
        log.info("text: %s", text_in)
    fmt = str(payload.get("response_format") or "wav").lower()
    if OUT_FORMAT and payload.get("model") != "zonos3":
        fmt = OUT_FORMAT  # smaller answers through the SSH tunnel, whatever SkyrimNet asked for
    audio, media = _convert(body, fmt)
    log.info("answer: %s %d KB", fmt, len(audio) // 1024)
    return Response(audio, media_type=media, headers={"X-Seed": headers.get("X-Seed", "")})


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def passthrough(path: str, request: Request):
    """Studio UI and the native API, unchanged. Unknown paths SkyrimNet calls get spied too."""
    if not path.startswith(("v2/", "studio", "lite", "assets", "favicon")) and path not in ("", "index.html"):
        spy("/" + path, request.headers.get("content-type", ""), {"method": request.method})
    body = await request.body()
    hdrs = {k: v for k, v in request.headers.items() if k.lower() in ("content-type", "accept")}
    qs = ("?" + request.url.query) if request.url.query else ""
    status, headers, data = _upstream(request.method, "/" + path + qs, body or None, hdrs)
    keep = {k: v for k, v in headers.items() if k.lower() in ("content-type", "x-seed", "x-decoder")}
    return Response(data, status_code=status, headers=keep)


def main():
    logging.basicConfig(level=logging.INFO, format="[proxy] %(message)s", stream=sys.stdout)
    if RU_STRESS in ("acute", "plus"):
        _load_ruaccent()
    log.info("listening on 0.0.0.0:%d -> %s (language %s, stress %s, spy %s)",
             PORT, UPSTREAM, LANGUAGE, RU_STRESS, "on" if SPY else "off")
    uvicorn.run(app, host="0.0.0.0", port=PORT, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
