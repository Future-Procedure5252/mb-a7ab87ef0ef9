"""Voice new episode scripts, upload MP3s as releases, rebuild docs/feed.xml.

Two shows share one feed (17 Dec 2026):
  scripts/YYYY-MM-DD.json       -> track "claude" ("Morning Briefing - Claude")
  scripts/YYYY-MM-DD-muse.json  -> track "muse"   ("Morning Briefing - Muse")
Each track sets its own episode label and voices in config.json "tracks".
A track may push its own finished audio as scripts/<same name>.mp3 next to the
.json (then "lines" may be omitted); it is published as is, and the workflow
removes the .mp3 from the repo after uploading it as a release.
A track with "google_voices" is voiced by Google Cloud Text-to-Speech when the
GOOGLE_TTS_KEY secret is set. If the key is missing or Google fails, the whole
episode falls back to the edge-tts "voices", so an episode always comes out.
Script format:
{"title": "...", "summary": "...", "lines": [{"speaker": "A"|"B", "text": "..."}]}
"""
import asyncio, base64, json, os, subprocess, sys, tempfile, time, datetime as dt
import urllib.error, urllib.request
from pathlib import Path
from email.utils import format_datetime
from xml.sax.saxutils import escape

import edge_tts

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "config.json").read_text())
REPO = os.environ["GITHUB_REPOSITORY"]
PAGES = f"https://{REPO.split('/')[0].lower()}.github.io/{REPO.split('/')[1]}"
STATE = ROOT / "docs" / "episodes.json"
GOOGLE_KEY = os.environ.get("GOOGLE_TTS_KEY", "").strip()
GOOGLE_URL = "https://texttospeech.googleapis.com/v1/text:synthesize"
KEEP = CFG.get("keep_episodes", 14)


def sh(*a):
    return subprocess.run(a, check=True, capture_output=True, text=True).stdout


def track_of(stem):
    return "muse" if stem.endswith("-muse") else "claude"


def label_title(stem, title):
    t = CFG.get("tracks", {}).get(track_of(stem), {})
    label = t.get("label")
    if not label:
        return title
    if title.startswith(label):
        return title
    for old in ("The Morning Briefing", "Morning Briefing"):
        if title.startswith(old):
            return label + title[len(old):]
    return f"{label}: {title}"


def google_line(text, voice, path):
    rate = 1 + float(CFG.get("rate", "+0%").rstrip("%")) / 100
    body = json.dumps({
        "input": {"text": text},
        "voice": {"languageCode": "-".join(voice.split("-")[:2]), "name": voice},
        "audioConfig": {"audioEncoding": "MP3", "sampleRateHertz": 24000,
                        "speakingRate": round(rate, 2)},
    }).encode()
    req = urllib.request.Request(GOOGLE_URL, body, {
        "Content-Type": "application/json", "X-Goog-Api-Key": GOOGLE_KEY})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                path.write_bytes(base64.b64decode(json.load(r)["audioContent"]))
            return
        except urllib.error.HTTPError as e:
            if attempt == 3 or (e.code < 500 and e.code != 429):
                raise RuntimeError(f"Google TTS {e.code}: {e.read().decode()[:300]}") from None
        except OSError:
            if attempt == 3:
                raise
        time.sleep(5 * (attempt + 1))


async def edge_line(text, voice, path):
    for attempt in range(4):
        try:
            await edge_tts.Communicate(text, voice, rate=CFG.get("rate", "+0%")).save(str(path))
            return
        except Exception:  # transient service errors
            if attempt == 3:
                raise
            await asyncio.sleep(3 * (attempt + 1))


def voice_episode(lines, out, track):
    google = track.get("google_voices")
    if google and GOOGLE_KEY:
        try:
            return asyncio.run(synth(lines, out, google, google=True))
        except Exception as e:
            print(f"::warning::Google voices failed, using backup voices. {e}", flush=True)
    elif google:
        print("::warning::GOOGLE_TTS_KEY is not set, using backup voices.", flush=True)
    asyncio.run(synth(lines, out, track.get("voices", CFG["voices"])))


async def synth(lines, out, voices, google=False):
    tmp = Path(tempfile.mkdtemp())
    gap = tmp / "gap.mp3"
    sh("ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "0.35",
       "-b:a", "48k", str(gap))
    parts = []
    for i, ln in enumerate(lines):
        voice = voices[ln["speaker"]]
        p = tmp / f"{i:04d}.mp3"
        if google:
            google_line(ln["text"], voice, p)
        else:
            await edge_line(ln["text"], voice, p)
        parts += [p, gap]
    lst = tmp / "list.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    sh("ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
       "-ar", "24000", "-ac", "1", "-b:a", "64k", str(out))


def duration(p):
    return float(sh("ffprobe", "-v", "error", "-show_entries", "format=duration",
                    "-of", "csv=p=0", str(p)).strip())


def main():
    eps = json.loads(STATE.read_text()) if STATE.exists() else []
    done = {e["date"] for e in eps}
    for f in sorted((ROOT / "scripts").glob("*.json")):
        date = f.stem
        if date in done:
            continue
        if (CFG.get("tracks", {}).get(track_of(date), {}).get("publish") is False
                and not f.with_suffix(".mp3").exists()):
            continue  # track not voiced here: publish only when its finished MP3 arrives
        s = json.loads(f.read_text())
        mp3 = Path(tempfile.gettempdir()) / f"{CFG['slug']}-{date}.mp3"
        print("voicing", date, flush=True)
        own = f.with_suffix(".mp3")  # a track may supply its own finished audio
        if own.exists():
            mp3.write_bytes(own.read_bytes())
        else:
            tr = CFG.get("tracks", {}).get(track_of(date), {})
            voice_episode(s["lines"], mp3, tr)
        s["title"] = label_title(date, s["title"])
        tag = f"ep-{date}"
        subprocess.run(["gh", "release", "delete", tag, "-y", "--cleanup-tag"])  # replace any stale release
        sh("gh", "release", "create", tag, str(mp3), "--title", s["title"], "--notes", s.get("summary", ""))
        eps.append({
            "date": date, "title": s["title"], "summary": s.get("summary", ""),
            "url": f"https://github.com/{REPO}/releases/download/{tag}/{mp3.name}",
            "bytes": mp3.stat().st_size, "seconds": int(duration(mp3)),
            "pub": format_datetime(dt.datetime.now(dt.timezone.utc)),
        })
    eps.sort(key=lambda e: e["date"])
    while len(eps) > KEEP:
        old = eps.pop(0)
        subprocess.run(["gh", "release", "delete", f"ep-{old['date']}", "-y", "--cleanup-tag"])
    STATE.write_text(json.dumps(eps, indent=1))
    write_feed(eps)


def write_feed(eps):
    items = "".join(f"""
  <item>
   <title>{escape(e['title'])}</title>
   <description>{escape(e['summary'])}</description>
   <guid isPermaLink="false">{CFG['slug']}-{e['date']}</guid>
   <pubDate>{e['pub']}</pubDate>
   <enclosure url="{escape(e['url'])}" length="{e['bytes']}" type="audio/mpeg"/>
   <itunes:duration>{e['seconds']}</itunes:duration>
  </item>""" for e in reversed(eps))
    (ROOT / "docs" / "feed.xml").write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
 <channel>
  <title>{escape(CFG['title'])}</title>
  <link>{PAGES}/</link>
  <description>{escape(CFG['description'])}</description>
  <language>en</language>
  <itunes:author>{escape(CFG['author'])}</itunes:author>
  <itunes:image href="{PAGES}/cover.png"/>
  <itunes:explicit>false</itunes:explicit>
  <itunes:block>Yes</itunes:block>{items}
 </channel>
</rss>
""")


if __name__ == "__main__":
    main()
