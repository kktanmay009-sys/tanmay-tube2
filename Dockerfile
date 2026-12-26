# =============================================================================
# Tanmay Tube v2 — one container with everything inside:
#   * Python + Flask + yt-dlp[default] + bgutil PO-token plugin
#   * bgutil PO-token provider server (Node) on 127.0.0.1:4416
#   * Deno (JavaScript runtime yt-dlp needs for YouTube)
#   * ffmpeg (merge video+audio without re-encoding, MP3 conversion)
# No second service and no settings are needed on Render.
# =============================================================================

# ---- Stage 1: PO-token provider (official image, only its /app is copied) ---
FROM brainicism/bgutil-ytdlp-pot-provider:latest AS pot-provider

# ---- Stage 2: the actual Tanmay Tube server ---------------------------------
FROM python:3.12-slim

# Deno binary (JS runtime for yt-dlp's YouTube challenge solving)
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

# Node binary (runs the PO-token provider) + provider code from stage 1
COPY --from=node:26-bookworm-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=pot-provider /app /opt/bgutil-pot

# ffmpeg + CA certificates (HTTPS to YouTube/Instagram)
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Python dependencies first (better Docker layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Application code (flat layout: app.py, index.html, style.css, app.js, ...)
COPY . .
RUN chmod +x start.sh

ENV PORT=8000 \
    DENO_DIR=/tmp/deno \
    POT_PROVIDER_URL=http://127.0.0.1:4416 \
    PYTHONUNBUFFERED=1

EXPOSE 8000

# start.sh launches the PO-token provider, waits for it, then gunicorn.
CMD ["./start.sh"]
