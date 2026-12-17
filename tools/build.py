"""Voice new episode scripts, upload MP3s as releases, rebuild docs/feed.xml.

Two shows share one feed (17 Dec 2026):
  scripts/YYYY-MM-DD.json       -> track "claude" ("Morning Briefing - Claude")
  scripts/YYYY-MM-DD-muse.json  -> track "muse"   ("Morning Briefing - Muse")
Each track sets its own episode label and voices in config.json "tracks".
A track may push its own finished audio as scripts/<same name>.mp3 next to the
.json (then "lines" may be omitted); it is published as is, and the workflow
removes the .mp3 from the repo after uploading it as a release.
Script format:
{"title": "...", "summary": "...", "lines": [{"speaker": "A"|"B", "text": "..."}]}
"""
import asyncio, json, os, subprocess, sys, tempfile, datetime as dt
from pathlib import Path
from email.utils import format_datetime
from xml.sax.saxutils import escape

import edge_tts

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "config.json").read_text())
REPO = os.environ["GITHUB_REPOSITORY"]
PAGES = f"https://{REPO.split('/')[0].lower()}.github.io/{REPO.split('/')[1]}"
STATE = ROOT / "docs" / "episodes.json"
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
    for old in ("The Morning Briefing", "Morning Briefing"):
        if title.startswith(old):
            return label + title[len(old):]
    return f"{label}: {title}"


async def synth(lines, out, voices):
    tmp = Path(tempfile.mkdtemp())
    gap = tmp / "gap.mp3"
    sh("ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "0.35",
       "-b:a", "48k", str(gap))
    parts = []
    for i, ln in enumerate(lines):
        voice = voices[ln["speaker"]]
        p = tmp / f"{i:04d}.mp3"
        for attempt in range(4):
            try:
                await edge_tts.Communicate(ln["text"], voice, rate=CFG.get("rate", "+0%")).save(str(p))
                break
            except Exception as e:  # transient service errors
                if attempt == 3:
                    raise
                await asyncio.sleep(3 * (attempt + 1))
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
        s = json.loads(f.read_text())
        mp3 = Path(tempfile.gettempdir()) / f"{CFG['slug']}-{date}.mp3"
        print("voicing", date, flush=True)
        own = f.with_suffix(".mp3")  # a track may supply its own finished audio
        if own.exists():
            mp3.write_bytes(own.read_bytes())
        else:
            tr = CFG.get("tracks", {}).get(track_of(date), {})
            asyncio.run(synth(s["lines"], mp3, tr.get("voices", CFG["voices"])))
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
