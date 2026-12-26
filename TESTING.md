# Tanmay Tube v2 — testing checklist

Deploy ke baad ye sab check karo. Koi point fail ho toh screenshot
Don ko bhejo — guess karne ki zaroorat nahi, `/health` sab bata deta hai.

## 1. Engine self-check
- [ ] `https://YOUR-LINK.onrender.com/health` kholo
- [ ] `"ok": true`
- [ ] `"ffmpeg": true`, `"deno": true`, `"node": true`
- [ ] `"pot_provider": {"configured": true, "up": true, ...}`
- [ ] `"yt_dlp_version"` recent hai

## 2. Page
- [ ] Site khulti hai, top par bada **Tanmay Tube** naam dikhta hai
- [ ] Header ke neeche green dot ke saath "Engine ready · PO-token active"
- [ ] Mobile par layout sahi hai, buttons bade hain

## 3. YouTube
- [ ] Public video link paste → Fetch → title + thumbnail + qualities
- [ ] Qualities mein 144p se lekar video ki max quality (720p/1080p/4K) tak
- [ ] Ek chhoti quality (360p) download hoti hai, file play hoti hai,
      awaaz aati hai
- [ ] Ek 1080p (agar video mein hai) download hoti hai — merge ke baad
      awaaz ke saath play hoti hai
- [ ] MP3 download hota hai aur play hota hai
- [ ] Ek Shorts link bhi Fetch hota hai

## 4. Instagram
- [ ] Public reel link → Fetch → quality cards → download play hota hai
- [ ] Public photo post → photo download hoti hai
- [ ] Carousel post → har item alag dikhta hai

## 5. Speed / behaviour
- [ ] Download ke time progress bar + MB/s speed dikhti hai
- [ ] Free server soya ho toh pehla Fetch ~1 minute le sakta hai —
      ye normal hai, error nahi
- [ ] Galat link (jaise example.com) par saaf error aata hai

## Agar YouTube Fetch fail ho
1. Error ke neeche chhoti detail line padho.
2. "Sign in to confirm you're not a bot" = IP bot-check →
   README ka **Fallback A (cookies)** ya **Fallback B (proxy)**.
3. `/health` mein `pot_provider.up` false hai = provider start nahi hua →
   Render logs ka screenshot Don ko bhejo.
