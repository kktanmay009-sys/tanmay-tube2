# Tanmay Tube v2 — complete rebuild

Instagram posts/reels + YouTube videos in **all available qualities**
(144p → 4K when the source offers it), MP3 audio, photo posts and
carousels, with a live progress bar and speed meter.

This v2 was rebuilt from zero after v1 hit YouTube's bot-check on Render.
The difference is inside the container — see "Why v2 works better".

---

## ⚠️ Honest promise (read this first)

Nobody can honestly promise **100% forever** for a YouTube/Instagram
downloader: both platforms change their protections and block server IP
ranges without notice. What v2 gives you is the **strongest free setup
known today**, with every known layer included and two documented
fallbacks (cookies / proxy) if YouTube hard-blocks the server IP anyway.
Anyone who promises more than that is guessing.

---

## Why v2 works better than v1

| Layer | What it does |
|---|---|
| **Built-in PO-token provider** | The Docker image runs the bgutil provider on `127.0.0.1:4416` inside the same container. YouTube wants proof-of-origin tokens from web clients; v1 had none, which is why it got "Sign in to confirm you're not a bot". No second service, no settings. |
| **Player-client ladder** | Tries `web_safari → mweb → tv` automatically until one works, for both Fetch and Download. |
| **Deno JS runtime** | Modern yt-dlp needs JavaScript to solve YouTube challenges. Shipped in the image. |
| **Browser impersonation** | `curl_cffi` Chrome TLS fingerprint via `yt-dlp[default,curl-cffi]`. |
| **Cookies / proxy hooks** | If the IP is hard-blocked anyway: add `cookies.txt` as a Render Secret File, or set `PROXY_URL`. Both are auto-detected. |
| **Self-check page** | Open `/health` — it reports ffmpeg, Deno, PO-token provider, cookies and yt-dlp version, so problems are visible instead of guessed. |
| **Speed** | 8 parallel fragments, 10 MB chunks, merge without re-encoding, 5-minute info cache, Range streaming. |

---

## Files in this package (upload ALL of them to the new GitHub repo)

| File | What it is |
|---|---|
| `app.py` | Complete backend engine (649 lines, fully commented) |
| `index.html` | Page structure — "Tanmay Tube" at the top |
| `style.css` | Complete design (dark, mobile-first) |
| `app.js` | Page logic: Fetch, quality cards, progress + speed meter |
| `config.js` | Backend address (empty = same site; set it for htdocs) |
| `Dockerfile` | Builds one container: Python + PO-token provider + Deno + ffmpeg |
| `start.sh` | Starts PO-token provider, waits for it, starts the web server |
| `requirements.txt` | Python packages |
| `render.yaml` | Optional Render Blueprint (same settings as manual setup) |
| `Procfile` | Fallback start command |
| `.gitignore` | Stops cookies/secrets from ever reaching GitHub |
| `README.md` | This file |
| `TESTING.md` | Checklist to verify everything after deploy |

All files are in **one flat folder** on purpose, so uploading from an
iPad/tablet through GitHub's web upload is easy — no subfolders.

---

## Step-by-step: new repo → live website

### Step 1 — Create the new GitHub repo
1. Open [github.com](https://github.com) and log in.
2. Top-right **+ → New repository**.
3. Name: `tanmay-tube-v2`
4. **Public**, tick **Add a README file**.
5. **Create repository**.

### Step 2 — Upload all files
1. Download and unzip `tanmay-tube-v2-FINAL.zip` in the Files app.
2. In the repo: **Add file → Upload files → choose your files**.
3. Select **all files inside the unzipped folder** (not the ZIP itself).
   Hidden file `.gitignore` may not show in the picker — that one is
   optional, skip it if you cannot select it.
4. **Commit changes**. (README replace ho toh haan kar dena.)

### Step 3 — Create the Render service
1. Open [dashboard.render.com](https://dashboard.render.com),
   sign in with GitHub.
2. **+ New → Web Service** → connect the `tanmay-tube-v2` repo.
3. Settings — exactly these:
   - **Name:** `tanmay-tube-v2`
   - **Region:** Singapore
   - **Branch:** `main`
   - **Language / Runtime:** **Docker** ← sabse important
   - **Root Directory:** blank
   - **Dockerfile Path:** blank or `./Dockerfile`
   - **Instance Type:** **Free** (price $0 confirm karna)
   - **Health Check Path** (Advanced): `/health`
   - Environment variables: **kuch nahi bharna** — PO-token provider
     container ke andar hi chalta hai.
4. **Deploy Web Service**. First build takes **4–8 minutes** (it builds
   the PO-token provider + Deno image too). "Building" dikhna normal hai.
5. Jab **Live** dikhe, link copy karo — kuch aisa hoga:
   `https://tanmay-tube-v2.onrender.com`
6. **Link Don ko bhejo** — Don `/health` aur ek real YouTube + Instagram
   download live test karke confirm karega.

### Step 4 — Verify it yourself (2 minute)
1. Open `https://YOUR-LINK.onrender.com/health` — sab `true` hona chahiye,
   khaas karke `"pot_provider": {"configured": true, "up": true}`.
2. Open the site, paste a public YouTube link, **Fetch** — qualities
   aani chahiye. Ek chhoti quality download karke dekho.
3. Ek public Instagram reel se bhi test karo.
4. Full checklist: `TESTING.md`.

### Step 5 — (Optional) Put the page on your htdocs domain
1. Don will give you `tanmay-tube-v2-htdocs.zip` with your Render link
   already inside `config.js` — or edit `config.js` yourself:
   `window.TANMAY_TUBE_API = "https://tanmay-tube-v2.onrender.com";`
2. Upload that ZIP to a **new domain/subdomain** `htdocs` on InfinityFree
   and Extract. ⚠️ Shyam Study Point wale htdocs mein **mat** daalna.
3. Note: the Render link itself is already a complete website. htdocs is
   only if you want your own domain name in front.

### Step 6 — Clean up old services
Render dashboard mein purani `tanmay-tube` aur `tanmay-tube-1` services
delete kar do (service → Settings → Delete), taaki free hours sirf v2
par kharch hon.

---

## If YouTube still bot-checks (the two fallbacks)

### Fallback A — Cookies (free, 10 minute)
1. Apne browser mein YouTube par login karo (ho sake toh ek alag/throwaway
   Google account use karo — cookies wale account par risk rehta hai).
2. "Get cookies.txt LOCALLY" jaise extension se cookies export karo.
3. Render → apni service → **Environment → Secret Files → Add Secret File**:
   filename `cookies.txt`, content paste karo. Save → service redeploy hogi.
4. `/health` mein `"cookies_present": true` dikhna chahiye.
5. ⚠️ **cookies.txt kabhi GitHub par upload mat karna** — usme tumhara
   login session hota hai. `.gitignore` isiliye diya hai.
6. Cookies kuch ghanton/dinon mein expire ho sakti hain; phir dobara
   export karke Secret File update karna padega.

### Fallback B — Residential proxy (paid, sabse reliable)
Render → Environment → add `PROXY_URL` =
`http://user:password@proxy-host:port`. Code use automatically karega.
Datacenter/VPN proxy kaam nahi karega — residential hona chahiye.

### Instagram login-walled posts
Public posts/reels bina login ke chalte hain. Private ya login-maangne
wale posts ke liye wahi cookies wala tareeka hai (Instagram cookies
export karke Secret File). Ek hi `cookies.txt` mein YouTube + Instagram
dono ke cookies reh sakte hain.

---

## Settings (environment variables, sab optional)

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | set by Render | Port to listen on |
| `POT_PROVIDER_URL` | `http://127.0.0.1:4416` | Built-in provider; change only for an external one |
| `PROXY_URL` | — | Residential proxy URL |
| `COOKIES_FILE` | `/etc/secrets/cookies.txt` | Cookies file path |
| `MAX_DURATION_SECONDS` | `10800` (3 h) | Longest video allowed |
| `DOWNLOAD_FRAGMENTS` | `8` | Parallel fragment downloads |

## Keep it working

YouTube/Instagram badalte rehte hain. Har kuch hafton mein GitHub par
koi chhoti si change commit karke redeploy karne se latest yt-dlp mil
jata hai. Agar Fetch fail hone lage, pehle `/health` dekho, phir
Fallback A.

## Legal note

Only download content you own or have permission to download. Respect
creators' rights and each platform's terms. Not affiliated with
YouTube, Google, Instagram or Meta.
