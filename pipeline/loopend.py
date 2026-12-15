"""Seamless loop ending (autopilot lever loop_end, 2026-12-15).

Why (own data + outside research, research/EXTERNAL.md):
  - own: the only 2 Shorts whose average view percentage passed 100 % (7a 108 %, 9q 129 %) were re-watched and kept
    ~85-90 % of viewers to the end; every other Short loses most viewers right after the winner is decided.
  - outside (creator guides 2026, unverified by YouTube): Shorts that loop seamlessly get APV > 100 % and keep being
    pushed; "end connects to the opening" is the most cited fix for Shorts that stall at ~1k views.
What: the last LOOP_S seconds cross-fade into the video's own first frames (with the cold open: its busy teaser
frame + headline), so the automatic replay starts without a visible cut. Audio cross-fades too (the opening boom
at reduced volume). Done on the finished mp4 (all formats). The flag rule holds: frames are only blended.
Switch: spec.loop_end = True (autopilot.LEVERS["loop_end"]). Long-form is never touched.
"""
import json
import os
import shutil
import subprocess

LOOP_S = 0.35     # cross-fade length
HEAD_S = 0.45     # how much of the opening is appended (the last frame is the opening at HEAD_S - LOOP_S ~ 0.1 s)


def _dur(mp4):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", mp4],
                         capture_output=True, check=True).stdout
    return float(json.loads(out)["format"]["duration"])


def apply(mp4, max_seconds=59):
    """Rewrite mp4 in place with the loop ending. Returns info dict or None when skipped."""
    d = _dur(mp4)
    if d + HEAD_S - LOOP_S > max_seconds:
        return None
    off = d - LOOP_S
    tmp = mp4 + ".loop.mp4"
    fc = (f"[0:v]trim=0:{HEAD_S},setpts=PTS-STARTPTS[h];"
          f"[0:v]setpts=PTS-STARTPTS[m];"
          f"[m][h]xfade=transition=fade:duration={LOOP_S}:offset={off:.3f},format=yuv420p[v];"
          f"[0:a]atrim=0:{HEAD_S},asetpts=PTS-STARTPTS,volume=0.5[ha];"
          f"[0:a]asetpts=PTS-STARTPTS[ma];"
          f"[ma][ha]acrossfade=d={LOOP_S}[a]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp4, "-filter_complex", fc, "-map", "[v]",
                    "-map", "[a]", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac",
                    "-b:a", "192k", "-movflags", "+faststart", tmp], check=True)
    shutil.move(tmp, mp4)
    return {"seconds": round(LOOP_S, 2), "head": HEAD_S, "duration": round(_dur(mp4), 2)}


if __name__ == "__main__":
    import sys
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else src
    if out != src:
        shutil.copy(src, out)
    print(apply(out))
