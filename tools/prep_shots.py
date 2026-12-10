#!/usr/bin/env python3
"""Prepare the A45 media for make_film.py. Needs ffmpeg/ffprobe on PATH.

    python prep_shots.py inventory [FOLDER]   # probe clips + photos, find stems, frame grabs,
                                              # flag weak clips, write a draft shot map
    python prep_shots.py stills [FOLDER]      # clean photos, make 2.39-safe slow-push shots
    python prep_shots.py order [FOLDER]       # copy clips into A45_ordered/ per shot_map.txt,
                                              # move clips marked "unused" into _unused/

FOLDER defaults to the "A45s" folder in Pictures (searched for under home if
the name differs). Nothing is deleted: rejects are moved to FOLDER/_unused.

Shot plan (NIGHT SIGNAL): 1-6 forest by day, 7-12 night run, 13-14 motorway
at blue hour. The draft map sorts clips into those three groups by measured
brightness and tint; check it against the frame grabs and edit shot_map.txt.
"""
import csv, json, re, shutil, statistics, subprocess, sys
from pathlib import Path

VIDEO = {".mp4", ".mov", ".mkv", ".m4v", ".avi"}
PHOTO = {".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff", ".webp", ".dng"}
AUDIO = {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg", ".aif", ".aiff"}
SKIP = {"_unused", "A45_ordered", "_prep", "stills_clean", "stills_push"}
GROUPS = {"day": range(1, 7), "night": range(7, 13), "blue": range(13, 15)}


def sh(cmd):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True)


def find_folder(arg):
    if arg:
        return Path(arg).expanduser().resolve()
    home = Path.home()
    for base in (home / "Pictures", home / "OneDrive" / "Pictures", home):
        if base.is_dir():
            for d in sorted(base.iterdir()):
                if d.is_dir() and re.fullmatch(r"a45\s?s?", d.name, re.I):
                    return d
    for d in home.glob("**/*"):                    # slower: anything named like A45...
        if d.is_dir() and re.match(r"a45", d.name, re.I) and not d.name.startswith("A45_ordered"):
            return d
    sys.exit("Could not find the A45s folder. Pass it: prep_shots.py inventory <folder>")


def media(folder, exts):
    return sorted(p for p in folder.rglob("*") if p.suffix.lower() in exts
                  and not (set(p.relative_to(folder).parts[:-1]) & SKIP))


def probe(p):
    j = json.loads(sh(["ffprobe", "-v", "error", "-show_entries",
                       "format=duration:stream=codec_type,codec_name,width,height,r_frame_rate,"
                       "color_transfer,color_primaries,pix_fmt:stream_tags=rotate:stream_side_data=rotation",
                       "-of", "json", p]).stdout or "{}")
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), {})
    num, _, den = v.get("r_frame_rate", "0/1").partition("/")
    rot = v.get("tags", {}).get("rotate") or next(
        (s.get("rotation") for s in v.get("side_data_list", []) if "rotation" in s), 0)
    w, h = v.get("width", 0), v.get("height", 0)
    if abs(int(float(rot or 0))) in (90, 270):
        w, h = h, w
    return {"duration": float(j.get("format", {}).get("duration", 0) or 0), "w": w, "h": h,
            "fps": round(float(num) / float(den or 1), 3) if float(den or 1) else 0,
            "codec": v.get("codec_name", ""), "transfer": v.get("color_transfer", ""),
            "pix_fmt": v.get("pix_fmt", ""),
            "audio": any(s.get("codec_type") == "audio" for s in j.get("streams", []))}


def measure(p, is_photo=False):
    """Per-frame luma/sat/tint and blur at 2 fps, small scale (fast)."""
    vf = "scale=480:-2,signalstats,blurdetect=block_width=32:block_height=32,metadata=print:file=-"
    if not is_photo:
        vf = "fps=2," + vf
    out = sh(["ffmpeg", "-v", "error", "-i", p, "-vf", vf, "-an", "-f", "null", "-"]).stdout
    keys = {"YAVG": [], "SATAVG": [], "UAVG": [], "VAVG": [], "YLOW": [], "YHIGH": [], "blur": []}
    for k, v in re.findall(r"lavfi\.(?:signalstats\.)?(\w+)=([-\d.]+)", out):
        if k in keys:
            try:
                keys[k].append(float(v))
            except ValueError:
                pass
    m = {k: (statistics.fmean(v) if v else 0.0) for k, v in keys.items()}
    y = keys["YAVG"]
    jumps = [abs(b - a) for a, b in zip(y, y[1:])]
    m["flicker"] = statistics.pstdev(jumps) if len(jumps) > 2 else 0.0
    return m


def classify(m):
    if m["YAVG"] < 55:
        return "night"
    if m["YAVG"] < 110 and m["UAVG"] > m["VAVG"] + 2:      # mid-dark and blue-tinted
        return "blue"
    return "day"


def flags(info, m, is_photo=False):
    f = []
    if m["YAVG"] < 22:
        f.append("very dark")
    if m["YAVG"] > 215:
        f.append("blown out")
    if m["blur"] > 9:
        f.append("soft")
    if not is_photo:
        if m["flicker"] > 6:
            f.append("flicker/exposure jumps")
        if info["duration"] < 1.5:
            f.append("too short")
    if not is_photo and m["SATAVG"] < 22 and (m["YHIGH"] - m["YLOW"]) < 150 and m["YAVG"] > 40:
        f.append("flat: looks like Log")
    if info.get("transfer") in ("arib-std-b67", "smpte2084"):
        f.append(f"HDR ({info['transfer']})")
    return f


def stems_near(folder):
    home = Path.home()
    hits = []
    for base in (folder, home / "Music", home / "Downloads"):
        if base.is_dir():
            for p in base.rglob("*"):
                if p.suffix.lower() in AUDIO and re.search(
                        r"hurricane|drum|bass|vocal|other|instrum|stem", str(p.relative_to(base)), re.I):
                    hits.append(p)
    return sorted(set(hits))


def inventory(folder):
    prep = folder / "_prep"
    (prep / "frames").mkdir(parents=True, exist_ok=True)
    rows = []
    for p in media(folder, VIDEO):
        info = probe(p)
        m = measure(p)
        sh(["ffmpeg", "-y", "-v", "error", "-ss", f"{info['duration'] / 2:.2f}", "-i", p, "-frames:v", "1",
            "-vf", "scale=960:-2", prep / "frames" / f"{p.stem}.jpg"])
        rows.append({"file": str(p.relative_to(folder)), "kind": "video", **info,
                     **{k: round(v, 1) for k, v in m.items()}, "group": classify(m),
                     "flags": "; ".join(flags(info, m))})
        print(f"{p.name:40} {info['w']}x{info['h']} {info['fps']}fps {info['duration']:.1f}s "
              f"{rows[-1]['group']:5} {rows[-1]['flags']}")
    for p in media(folder, PHOTO):
        info = probe(p)
        m = measure(p, True)
        rows.append({"file": str(p.relative_to(folder)), "kind": "photo", **info,
                     **{k: round(v, 1) for k, v in m.items()}, "group": classify(m),
                     "flags": "; ".join(flags(info, m, True))})
        print(f"{p.name:40} {info['w']}x{info['h']} photo {rows[-1]['group']:5} {rows[-1]['flags']}")
    if rows:
        with open(prep / "inventory.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    stems = stems_near(folder)
    (prep / "stems.txt").write_text("\n".join(map(str, stems)) + "\n")
    print("\nAudio found:\n  " + "\n  ".join(map(str, stems)) if stems else "\nNo music/stems found.")
    if any("Log" in r["flags"] for r in rows if r["kind"] == "video"):
        print("\nSome clips look like Log: pass a Mi-LOG to Rec.709 LUT with --log-lut.")
    draft_map(folder, rows)
    sheet = prep / "contact_sheet.jpg"
    sh(["ffmpeg", "-y", "-v", "error", "-pattern_type", "glob", "-i", str(prep / "frames" / "*.jpg"),
        "-vf", "scale=480:270:force_original_aspect_ratio=decrease,pad=480:270:-1:-1,tile=5x6", "-frames:v", "1", sheet])
    print(f"\nInventory: {prep / 'inventory.csv'}\nFrames: {prep / 'frames'}\nShot map draft: {folder / 'shot_map.txt'}")


def draft_map(folder, rows):
    """Clips first, best (unflagged, longest) per group; photos' push shots fill the gaps."""
    lines = ["# shot  file   (edit freely; 'unused  file' moves a clip to _unused; # = comment)"]
    used = set()
    for g, shots in GROUPS.items():
        vids = sorted((r for r in rows if r["kind"] == "video" and r["group"] == g and not r["flags"]),
                      key=lambda r: -r["duration"])
        pics = [r for r in rows if r["kind"] == "photo" and r["group"] == g and not r["flags"]]
        pool = vids + [{"file": f"stills_push/{Path(r['file']).stem}_push.mp4"} for r in pics]
        for n, r in zip(shots, pool):
            lines.append(f"{n:02d}  {r['file']}")
            used.add(r["file"])
        for n in list(shots)[len(pool):]:
            lines.append(f"{n:02d}  MISSING ({g})")
        for r in vids[len(shots):]:
            lines.append(f"# spare {g}: {r['file']}")
    for r in rows:
        if r["kind"] == "video" and r["flags"] and "Log" not in r["flags"] and "HDR" not in r["flags"]:
            lines.append(f"unused  {r['file']}    # {r['flags']}")
    out = folder / "shot_map.txt"
    if out.exists():
        out = folder / "shot_map.draft.txt"
        print(f"shot_map.txt exists; draft written to {out.name}")
    out.write_text("\n".join(lines) + "\n")


def stills(folder, seconds=4.0, zoom=0.08):
    """Light, natural clean-up, then a slow centred push-in. The output is 16:9
    3840x2160; evo_cut letterboxes it, so the push frames the 2.39 band."""
    clean, push = folder / "stills_clean", folder / "stills_push"
    clean.mkdir(exist_ok=True)
    push.mkdir(exist_ok=True)
    n = int(seconds * 24)
    for p in media(folder, PHOTO):
        c = clean / f"{p.stem}.png"
        r = sh(["ffmpeg", "-y", "-v", "error", "-i", p, "-vf",
                "hqdn3d=1.5:1.2:0:0,unsharp=5:5:0.5:5:5:0", "-frames:v", "1", c])
        if r.returncode:
            print(f"skip {p.name}: {r.stderr.strip()[:200]}")
            continue
        # 2x oversample before zoompan, which rounds x/y to whole pixels and judders otherwise.
        vf = ("scale=7680:4320:force_original_aspect_ratio=increase,crop=7680:4320,"
              f"zoompan=z='1+{zoom}*on/{n}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={n}:s=3840x2160:fps=24,"
              "format=yuv420p")
        r = sh(["ffmpeg", "-y", "-v", "error", "-i", c, "-vf", vf, "-frames:v", n, "-c:v", "libx264",
                "-preset", "slow", "-crf", "14", push / f"{p.stem}_push.mp4"])
        print(("made " if not r.returncode else "FAILED ") + f"{p.stem}_push.mp4 {r.stderr.strip()[:200]}")


def order(folder):
    mp = folder / "shot_map.txt"
    if not mp.exists():
        sys.exit("No shot_map.txt: run inventory first.")
    out, unused = folder / "A45_ordered", folder / "_unused"
    out.mkdir(exist_ok=True)
    for old in out.iterdir():               # previous order: move aside, never delete
        if old.is_file():
            unused.mkdir(exist_ok=True)
            shutil.move(str(old), str(unused / f"old_order_{old.name}"))
    missing = []
    for line in mp.read_text().splitlines():
        line = line.split("#")[0].strip()
        if not line:
            continue
        tag, _, f = line.partition(" ")
        f = f.strip()
        if tag == "unused":
            src = folder / f
            if src.exists():
                unused.mkdir(exist_ok=True)
                shutil.move(str(src), str(unused / src.name))
                print(f"moved to _unused: {f}")
        elif f.startswith("MISSING"):
            missing.append(tag)
        else:
            src = folder / f
            if not src.exists():
                print(f"shot {tag}: {f} not found")
                missing.append(tag)
                continue
            dst = out / f"{int(tag):02d}_{src.name}"
            shutil.copy2(src, dst)
            print(f"{dst.name}")
    if missing:
        print(f"Missing shots: {', '.join(missing)}")
    print(f"\nNext: python tools/make_film.py --clips \"{out}\" --track <full mix> --stems <stem folder>")


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("inventory", "stills", "order"):
        sys.exit(__doc__)
    for t in ("ffmpeg", "ffprobe"):
        if not shutil.which(t):
            sys.exit(f"{t} not found: run make_film.py once (it installs ffmpeg) or install it.")
    fold = find_folder(sys.argv[2] if len(sys.argv) > 2 else None)
    print(f"Folder: {fold}")
    {"inventory": inventory, "stills": stills, "order": order}[sys.argv[1]](fold)
