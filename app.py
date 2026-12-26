#!/usr/bin/env python3
"""
================================================================================
Tanmay Tube v2 — Instagram & YouTube downloader (backend engine)
================================================================================

WHAT THIS FILE DOES
-------------------
This is the complete server for Tanmay Tube. It serves the web page and runs
the download engine:

    * YouTube   — videos, Shorts, every quality the source offers
                  (144p ... 720p, 1080p, 1440p, 2160p/4K when available),
                  MP4 + WEBM, plus audio-only and MP3.
    * Instagram — reels, video posts, photo posts and carousels
                  (every item of a carousel is listed separately).

HOW IT STAYS WORKING (the important part)
-----------------------------------------
YouTube bot-checks most cloud-server IP addresses ("Sign in to confirm
you're not a bot"). A plain yt-dlp install on Render therefore fails. This
build fights that on four layers, in order:

    1. PO-TOKEN PROVIDER (built in)
       The Docker image runs the bgutil PO-token provider on
       127.0.0.1:4416 inside the same container (see start.sh). yt-dlp's
       bgutil plugin asks it for proof-of-origin tokens, which is what
       YouTube wants from web/mweb clients. No second service, no setting.
    2. PLAYER-CLIENT LADDER
       Extraction tries several YouTube clients in order
       (web_safari -> mweb -> tv -> android_vr -> default). If one client
       is blocked, the next one is tried automatically.
    3. DENO JAVASCRIPT RUNTIME
       Modern yt-dlp needs a JS runtime to solve YouTube's challenges.
       The Docker image ships Deno for that.
    4. OPTIONAL COOKIES / PROXY (only if still blocked)
       Put a cookies.txt in Render -> Environment -> Secret Files, or set
       PROXY_URL to a residential proxy. Both are picked up automatically.
       NEVER commit cookies.txt to GitHub.

SPEED
-----
    * 8 parallel fragment downloads + 10 MB HTTP chunks in yt-dlp.
    * 1080p+ streams are video-only on YouTube, so the best audio is
      merged in with ffmpeg WITHOUT re-encoding (stream copy) — original
      quality, minimal waiting.
    * Link info is cached for 5 minutes.
    * Files are streamed to the browser with Range support and deleted
      from the server immediately after the download finishes.
    * Nothing is stored permanently on the server.

HONEST LIMITS
-------------
No downloader on earth can promise 100% forever: YouTube and Instagram
change their protections and block IP ranges. This setup is the strongest
free configuration known today (PO token + client ladder + Deno + optional
cookies/proxy). If YouTube hard-blocks the server IP anyway, layer 4
(cookies or a residential proxy) is the documented next step in README.md.

Only download content you own or have permission to download.
================================================================================
"""

import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import urllib.request
from collections import defaultdict, deque
from urllib.parse import urlparse

import yt_dlp
from flask import Flask, after_this_request, jsonify, request, send_file, send_from_directory

# ------------------------------------------------------------------------------
# Configuration (all overridable with environment variables on Render)
# ------------------------------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Page files live next to app.py (flat layout = easy GitHub web upload).
# A static/ subfolder is also supported if you prefer that layout.
_static_dir = os.path.join(BASE_DIR, "static")
PAGE_DIR = _static_dir if os.path.isfile(os.path.join(_static_dir, "index.html")) else BASE_DIR
PAGE_FILES = {"index.html", "style.css", "app.js", "config.js"}

# Hosts we accept. Anything else is rejected before yt-dlp ever sees it.
ALLOWED_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtu.be", "www.youtu.be",
    "instagram.com", "www.instagram.com",
}

MAX_DURATION_SECONDS = int(os.environ.get("MAX_DURATION_SECONDS", str(3 * 60 * 60)))
INFO_CACHE_SECONDS = int(os.environ.get("INFO_CACHE_SECONDS", "300"))
DOWNLOAD_FRAGMENTS = int(os.environ.get("DOWNLOAD_FRAGMENTS", "8"))

# PO-token provider: start.sh runs it inside this container on port 4416.
# Override only if you run the provider as a separate service.
POT_PROVIDER_URL = os.environ.get("POT_PROVIDER_URL", "http://127.0.0.1:4416")

# Optional residential proxy, e.g. http://user:pass@host:port or socks5://...
PROXY_URL = os.environ.get("PROXY_URL", "").strip()

# Cookies: Render Secret Files are mounted at /etc/secrets/. A cookies.txt
# next to app.py also works for local runs. Never commit cookies to GitHub.
COOKIES_FILE = os.environ.get("COOKIES_FILE") or (
    "/etc/secrets/cookies.txt" if os.path.isfile("/etc/secrets/cookies.txt")
    else os.path.join(BASE_DIR, "cookies.txt")
)

# Local testing behind a TLS-intercepting proxy only. Never set in production.
INSECURE_LOCAL_TEST = os.environ.get("INSECURE_LOCAL_TEST") == "1"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("tanmay-tube")

app = Flask(__name__, static_folder=None)

# ------------------------------------------------------------------------------
# Small in-memory helpers: rate limiting + info cache
# ------------------------------------------------------------------------------

_hits = defaultdict(deque)
_hits_lock = threading.Lock()
_info_cache = {}
_cache_lock = threading.Lock()


def rate_limited(bucket, limit, window=60):
    """Simple per-IP sliding-window rate limit (abuse brake, not security)."""
    now = time.time()
    client = request.headers.get("X-Forwarded-For", request.remote_addr or "?")
    key = (bucket, client.split(",")[0].strip())
    with _hits_lock:
        queue = _hits[key]
        while queue and queue[0] < now - window:
            queue.popleft()
        if len(queue) >= limit:
            return True
        queue.append(now)
        return False


def cache_get(url):
    with _cache_lock:
        hit = _info_cache.get(url)
        if hit and time.time() - hit[0] < INFO_CACHE_SECONDS:
            return hit[1]
    return None


def cache_put(url, value):
    with _cache_lock:
        # Keep the cache small on free-tier RAM.
        if len(_info_cache) > 64:
            _info_cache.clear()
        _info_cache[url] = (time.time(), value)


# ------------------------------------------------------------------------------
# URL validation
# ------------------------------------------------------------------------------

def validate_url(raw):
    """
    Return ((url, platform), None) for a supported link, else (None, error).
    platform is "youtube" or "instagram".
    """
    if not raw or not isinstance(raw, str) or len(raw) > 2048:
        return None, "Paste a valid Instagram or YouTube link."
    url = raw.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    host = (urlparse(url).hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        return None, "Only Instagram and YouTube links are supported."
    platform = "instagram" if "instagram" in host else "youtube"
    return (url, platform), None


# ------------------------------------------------------------------------------
# yt-dlp options — the heart of the engine
# ------------------------------------------------------------------------------

def ydl_opts(extra=None, player_client=None):
    """
    Build yt-dlp options.

    player_client: list like ["web_safari"] for one ladder step, or None
    for yt-dlp's default client selection.
    """
    opts = {
        "quiet": True,
        "noprogress": True,
        "no_warnings": True,
        "noplaylist": True,            # one video/post at a time, never a playlist
        "socket_timeout": 20,
        "retries": 5,
        "fragment_retries": 10,
        "extractor_retries": 2,
        # JS runtimes for YouTube challenge solving (Deno ships in image)
        "js_runtimes": {"deno": {}, "node": {}},
        # --- speed -----------------------------------------------------------
        "concurrent_fragment_downloads": DOWNLOAD_FRAGMENTS,
        "http_chunk_size": 10 * 1024 * 1024,
    }
    # Browser-like TLS fingerprint when curl_cffi is installed
    # (requirements.txt includes it; guard so a missing wheel never
    # breaks extraction completely).
    try:
        import curl_cffi  # noqa: F401
        opts["impersonate"] = yt_dlp.networking.impersonate.ImpersonateTarget.from_str("chrome")
    except Exception:
        pass
    if INSECURE_LOCAL_TEST:
        opts["nocheckcertificate"] = True
    if os.path.isfile(COOKIES_FILE):
        opts["cookiefile"] = COOKIES_FILE
    if PROXY_URL:
        opts["proxy"] = PROXY_URL

    extractor_args = {}
    if player_client:
        extractor_args["youtube"] = {"player_client": player_client}
    if POT_PROVIDER_URL:
        # bgutil plugin reads its provider address from here.
        extractor_args["youtubepot-bgutilhttp"] = {"base_url": [POT_PROVIDER_URL]}
    if extractor_args:
        opts["extractor_args"] = extractor_args

    if extra:
        opts.update(extra)
    return opts


def youtube_client_ladder():
    """
    Order of YouTube clients to try. With a PO-token provider, the
    token-capable web clients go first (they return every quality);
    tv/android_vr are fallbacks that sometimes slip past a block.
    """
    if POT_PROVIDER_URL:
        return [["web_safari"], ["mweb"], ["tv"]]
    return [None, ["tv"], ["android_vr"], ["ios"]]


# ------------------------------------------------------------------------------
# Turning yt-dlp's raw format list into clean quality cards for the page
# ------------------------------------------------------------------------------

def human_size(num_bytes):
    if not num_bytes:
        return None
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def quality_name(height):
    if not height:
        return "Video"
    if height >= 2160:
        return "4K Ultra HD"
    if height >= 1440:
        return "2K QHD"
    if height >= 1080:
        return "Full HD"
    if height >= 720:
        return "HD"
    return "SD"


def normalise_entry(info, platform):
    """
    One video/photo -> {title, thumbnail, videos[], audios[], images[]}.
    Every distinct quality is kept; duplicates (same label+container)
    collapse to the best bitrate.
    """
    videos, audios, images = {}, [], []

    for fmt in info.get("formats") or []:
        ext = (fmt.get("ext") or "").lower()
        vcodec = fmt.get("vcodec") or "none"
        acodec = fmt.get("acodec") or "none"
        note = (fmt.get("format_note") or "").lower()
        if ext == "mhtml" or "storyboard" in note:
            continue  # thumbnail storyboards are not real video

        size = fmt.get("filesize") or fmt.get("filesize_approx")
        if not size and fmt.get("tbr") and info.get("duration"):
            size = int(fmt["tbr"] * 1000 / 8 * info["duration"])  # estimate

        if vcodec != "none":
            height = fmt.get("height")
            fps = round(fmt["fps"]) if fmt.get("fps") else None
            has_audio = acodec != "none"
            label = (f"{height}p" + (str(fps) if fps and fps > 30 else "")) if height \
                else (fmt.get("format_note") or "Video")
            item = {
                "format_id": str(fmt["format_id"]),
                "ext": ext,
                "height": height,
                "width": fmt.get("width"),
                "fps": fps,
                "label": label,
                "quality": quality_name(height),
                "has_audio": has_audio,
                "needs_merge": not has_audio,
                "filesize": size,
                "filesize_text": human_size(size),
                "tbr": fmt.get("tbr"),
            }
            key = (label, ext, has_audio)
            old = videos.get(key)
            if old is None or (item["tbr"] or 0) > (old["tbr"] or 0):
                videos[key] = item

        elif acodec != "none":
            audios.append({
                "format_id": str(fmt["format_id"]),
                "ext": ext,
                "abr": round(fmt["abr"]) if fmt.get("abr") else None,
                "label": f"{round(fmt['abr'])} kbps" if fmt.get("abr") else ext.upper(),
                "quality": "Audio",
                "has_audio": True,
                "needs_merge": False,
                "filesize": size,
                "filesize_text": human_size(size),
            })

        elif ext in ("jpg", "jpeg", "png", "webp") and fmt.get("url"):
            images.append({
                "format_id": str(fmt["format_id"]),
                "ext": ext,
                "width": fmt.get("width"),
                "height": fmt.get("height"),
                "label": f"{fmt.get('width') or '?'}×{fmt.get('height') or '?'}",
                "quality": "Photo",
                "has_audio": False,
                "needs_merge": False,
                "filesize": size,
                "filesize_text": human_size(size),
            })

    # Instagram photo posts often expose one direct image URL and no formats.
    if platform == "instagram" and not videos and not images and info.get("url"):
        ext = os.path.splitext(urlparse(info["url"]).path)[1].lstrip(".").lower() or "jpg"
        if ext in ("jpg", "jpeg", "png", "webp"):
            images.append({
                "format_id": "best",
                "ext": ext,
                "width": info.get("width"),
                "height": info.get("height"),
                "label": f"{info.get('width') or '?'}×{info.get('height') or '?'}",
                "quality": "Photo",
                "has_audio": False,
                "needs_merge": False,
                "filesize": None,
                "filesize_text": None,
            })

    video_list = sorted(
        videos.values(),
        key=lambda v: (-(v["height"] or 0), -(v["fps"] or 0),
                       0 if v["ext"] == "mp4" else 1, -(v["tbr"] or 0)),
    )

    seen, audio_list = set(), []
    for audio in sorted(audios, key=lambda a: -(a["abr"] or 0)):
        key = (audio["abr"], audio["ext"])
        if key not in seen:
            seen.add(key)
            audio_list.append(audio)

    return {
        "id": info.get("id"),
        "title": info.get("title") or "Untitled",
        "thumbnail": info.get("thumbnail"),
        "duration": info.get("duration"),
        "uploader": info.get("uploader") or info.get("channel"),
        "videos": video_list,
        "audios": audio_list[:6],
        "images": images,
    }


def extract_info(url, platform):
    """
    Fetch metadata + formats, walking the client ladder until one works.
    Raises the last yt-dlp error if every client fails.
    """
    cached = cache_get(url)
    if cached:
        return cached

    ladder = youtube_client_ladder() if platform == "youtube" else [None]
    info, last_exc = None, None
    for client in ladder:
        try:
            with yt_dlp.YoutubeDL(ydl_opts({"skip_download": True}, client)) as ydl:
                candidate = ydl.extract_info(url, download=False)
            if candidate and (candidate.get("formats") or candidate.get("entries")
                              or candidate.get("url")):
                info = candidate
                log.info("extract ok platform=%s client=%s", platform, client)
                break
        except Exception as exc:  # yt-dlp raises many error types
            last_exc = exc
            log.warning("extract failed platform=%s client=%s err=%s",
                        platform, client, str(exc).splitlines()[0][:160])

    if info is None:
        if last_exc is not None:
            raise last_exc
        raise ValueError("Could not read this link. It may be private or removed.")

    entries = [e for e in (info.get("entries") or []) if e] or [info]
    items = [normalise_entry(entry, platform) for entry in entries[:10]]
    if not any(i["videos"] or i["audios"] or i["images"] for i in items):
        raise ValueError("No downloadable media found at this link.")

    result = {
        "platform": platform,
        "title": info.get("title") or items[0]["title"],
        "thumbnail": info.get("thumbnail") or items[0]["thumbnail"],
        "duration": info.get("duration") or items[0]["duration"],
        "uploader": info.get("uploader") or items[0]["uploader"],
        "items": items,
    }
    cache_put(url, result)
    return result


def friendly_error(exc, platform):
    """Turn a raw yt-dlp error into a message a normal user understands."""
    msg = str(exc)
    low = msg.lower()
    if "not a bot" in low or "sign in to confirm" in low:
        return ("YouTube is bot-checking this server right now. "
                "Wait a few minutes and try again — if it keeps happening, "
                "the site owner should add cookies or a proxy (see README).")
    if "login" in low or "cookies" in low or "private" in low or "age" in low:
        return ("This post needs login or is private/age-restricted. "
                "Public posts work directly.")
    if "unavailable" in low or "removed" in low or "not exist" in low:
        return "This video/post is unavailable or was removed."
    if "429" in low or "too many requests" in low or "rate" in low:
        return "The platform is rate-limiting this server. Try again in a few minutes."
    return "Could not fetch this link. Check it is public and try again."


# ------------------------------------------------------------------------------
# HTTP layer
# ------------------------------------------------------------------------------

@app.after_request
def add_cors(resp):
    """Allow the htdocs-hosted page to call this backend from another domain."""
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["Access-Control-Expose-Headers"] = "Content-Disposition, Content-Length"
    return resp


@app.get("/")
def index():
    return send_from_directory(PAGE_DIR, "index.html")


@app.get("/<filename>")
def page_file(filename):
    """Serve only the known page files — never app.py or cookies.txt."""
    if filename in PAGE_FILES:
        return send_from_directory(PAGE_DIR, filename)
    return jsonify(error="Not found."), 404


def pot_provider_status():
    """Ping the built-in PO-token provider; report honestly if it is down."""
    if not POT_PROVIDER_URL:
        return {"configured": False, "up": False}
    try:
        with urllib.request.urlopen(POT_PROVIDER_URL.rstrip("/") + "/ping", timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        return {"configured": True, "up": True, "version": data.get("version")}
    except Exception:
        return {"configured": True, "up": False}


@app.get("/health")
@app.get("/api/health")
def health():
    """
    Full engine self-check. Open this in a browser after deploying:
    every value should be true / up. This is how you (and Don) verify
    the deployment without guessing.
    """
    return jsonify(
        ok=True,
        service="tanmay-tube-v2",
        ffmpeg=bool(shutil.which("ffmpeg")),
        deno=bool(shutil.which("deno")),
        node=bool(shutil.which("node")),
        yt_dlp_version=yt_dlp.version.__version__,
        pot_provider=pot_provider_status(),
        cookies_present=os.path.isfile(COOKIES_FILE),
        proxy_configured=bool(PROXY_URL),
    )


@app.post("/api/info")
def api_info():
    """POST {url} -> title, thumbnail and every available quality."""
    if rate_limited("info", 30):
        return jsonify(error="Too many requests. Wait a minute and try again."), 429
    parsed, err = validate_url((request.get_json(silent=True) or {}).get("url", ""))
    if err:
        return jsonify(error=err), 400
    url, platform = parsed
    try:
        return jsonify(extract_info(url, platform))
    except Exception as exc:
        return jsonify(
            error=friendly_error(exc, platform),
            detail=str(exc).splitlines()[0][:220],
        ), 502


def download_once(url, platform, selector, merge_fmt, postprocessors, tmp_dir, client):
    """One download attempt with one YouTube client. Returns file path."""
    opts = ydl_opts({
        "format": selector,
        "outtmpl": os.path.join(tmp_dir, "%(title).80s [%(id)s].%(ext)s"),
        "merge_output_format": merge_fmt,
        "postprocessors": postprocessors,
        "match_filter": yt_dlp.utils.match_filter_func(
            f"duration < {MAX_DURATION_SECONDS}"),
    }, client)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    if info is None:
        raise ValueError("Download was blocked (video too long or unavailable).")
    files = [os.path.join(tmp_dir, name) for name in os.listdir(tmp_dir)
             if os.path.isfile(os.path.join(tmp_dir, name))
             and not name.endswith((".part", ".ytdl"))]
    if not files:
        raise ValueError("Download produced no file. Try another quality.")
    return max(files, key=os.path.getsize)


@app.post("/api/download")
def api_download():
    """
    POST {url, format_id, kind, needs_merge, ext} -> the file itself.
    kind: video | audio | image | mp3
    """
    if rate_limited("download", 20):
        return jsonify(error="Too many downloads. Wait a minute and try again."), 429

    data = request.get_json(silent=True) or {}
    parsed, err = validate_url(data.get("url", ""))
    if err:
        return jsonify(error=err), 400
    url, platform = parsed

    format_id = str(data.get("format_id") or "best")
    kind = data.get("kind") or "video"
    needs_merge = bool(data.get("needs_merge"))
    ext = re.sub(r"[^a-z0-9]", "", str(data.get("ext") or "mp4").lower()) or "mp4"
    if kind not in ("video", "audio", "image", "mp3"):
        return jsonify(error="Invalid download type."), 400
    if not re.fullmatch(r"[A-Za-z0-9_+\-.]{1,64}", format_id):
        return jsonify(error="Invalid quality selected."), 400

    # Decide the yt-dlp format selector for what the user tapped.
    if kind == "mp3":
        selector = "bestaudio/best"
        postprocessors = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
        merge_fmt = None
    elif kind in ("audio", "image"):
        selector, postprocessors, merge_fmt = format_id, [], None
    elif needs_merge:
        # Video-only stream (typical for 1080p+) + best audio, merged by
        # ffmpeg with stream copy — no re-encoding, original quality.
        selector = f"{format_id}+bestaudio[ext=m4a]/{format_id}+bestaudio/best"
        postprocessors = []
        merge_fmt = "mp4" if ext == "mp4" else "mkv"
    else:
        selector, postprocessors, merge_fmt = format_id, [], None

    tmp_root = tempfile.mkdtemp(prefix="tanmay-tube-")
    ladder = youtube_client_ladder() if platform == "youtube" else [None]
    last_exc = None
    try:
        for attempt, client in enumerate(ladder):
            attempt_dir = os.path.join(tmp_root, f"attempt-{attempt}")
            os.makedirs(attempt_dir, exist_ok=True)
            try:
                path = download_once(url, platform, selector, merge_fmt,
                                     postprocessors, attempt_dir, client)
                log.info("download ok platform=%s client=%s file=%s",
                         platform, client, os.path.basename(path))

                @after_this_request
                def cleanup(resp):
                    shutil.rmtree(tmp_root, ignore_errors=True)
                    return resp

                return send_file(
                    path,
                    as_attachment=True,
                    download_name=os.path.basename(path),
                    conditional=True,  # Range support: resumable + fast
                )
            except Exception as exc:
                last_exc = exc
                log.warning("download failed platform=%s client=%s err=%s",
                            platform, client, str(exc).splitlines()[0][:160])
                shutil.rmtree(attempt_dir, ignore_errors=True)
        raise last_exc or ValueError("Download failed.")
    except Exception as exc:
        shutil.rmtree(tmp_root, ignore_errors=True)
        msg = str(exc)
        if "duration" in msg.lower() or "too long" in msg.lower():
            friendly = f"This video is longer than the {MAX_DURATION_SECONDS // 3600} hour limit."
        else:
            friendly = friendly_error(exc, platform)
        return jsonify(error=friendly, detail=msg.splitlines()[0][:220]), 502


if __name__ == "__main__":
    # Local run only. On Render, start.sh launches gunicorn instead.
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), threaded=True)
