#!/usr/bin/env python3
"""flow-pro: Google Flow (Veo) жобасы — промпттар, раскадровка, клиптерді тексеру және жинау.

Командалар:
  check                      ортаны тексеру (ffmpeg, Pillow, шрифт)
  new <жоба>                 Flow/<жоба>/plan.json үлгісін жасау
  prompts <жоба>             промпттар файлы + раскадровка суреті
  clips <жоба>               Бастапқы/<жоба>/ ішіндегі клиптерді тексеру + кадрлар парағы
  lastframe <видео> [--t S]  соңғы (немесе S секундтағы) кадр -> Extend / Frames to Video үшін
  build <жоба> --max-mb 90   клиптерді жинау (Scenebuilder) -> Дайын/<жоба>_vN.mp4
  frames <видео>             дайын видеодан 8 кадр парағы
"""
import argparse, json, os, re, shutil, subprocess, sys, textwrap
from pathlib import Path

ROOT = Path.cwd()
SKILL = Path(__file__).resolve().parent.parent
FONT = SKILL / "fonts" / "Montserrat.ttf"
W, H, FPS = 1080, 1920, 30
VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm")
MODES = {
    "text": "Text to Video",
    "frames": "Frames to Video",
    "ingredients": "Ingredients to Video",
    "extend": "Extend",
    "image": "Сурет (Nano Banana)",
}


def die(msg):
    print("ҚАТЕ:", msg)
    sys.exit(1)


def run(cmd, quiet=True):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-3000:])
        die("команда орындалмады: " + " ".join(map(str, cmd[:6])) + " …")
    return r.stdout


def probe(path):
    out = run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)])
    j = json.loads(out)
    v = next((s for s in j["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in j["streams"] if s["codec_type"] == "audio"), None)
    if not v:
        die(f"{path}: видео ағыны жоқ")
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = abs(int(sd["rotation"]))
    if rot in (90, 270):
        w, h = h, w
    return {"w": w, "h": h, "dur": float(j["format"].get("duration", 0)), "audio": a is not None}


def font(size, weight=700):
    from PIL import ImageFont
    f = ImageFont.truetype(str(FONT), size)
    try:  # Montserrat — variable шрифт, әдепкісі Thin
        f.set_variation_by_axes([weight])
    except Exception:
        pass
    return f


def proj_dir(name):
    return ROOT / "Flow" / name


def load_plan(name):
    p = proj_dir(name) / "plan.json"
    if not p.exists():
        die(f"{p} жоқ. Алдымен: flow.py new {name}")
    plan = json.loads(p.read_text(encoding="utf-8"))
    for i, s in enumerate(plan.get("scenes", []), 1):
        s.setdefault("n", i)
        s.setdefault("mode", "text")
        s.setdefault("dur", 8)
        s.setdefault("file", f"{s['n']:02d}.mp4")
    return plan


def clip_path(name, scene):
    f = scene["file"]
    p = ROOT / "Бастапқы" / name / f
    if p.exists():
        return p
    stem = Path(f).stem
    d = ROOT / "Бастапқы" / name
    if d.exists():
        for q in sorted(d.iterdir()):
            if q.suffix.lower() in VIDEO_EXT and q.stem == stem:
                return q
    return None


# ---------------------------------------------------------------- check / new
def cmd_check(a):
    ok = True
    for t in ("ffmpeg", "ffprobe"):
        if not shutil.which(t):
            print(f"✗ {t} жоқ (apt-get install -y ffmpeg)")
            ok = False
    try:
        import PIL  # noqa
    except ImportError:
        print("✗ Pillow жоқ (pip install pillow)")
        ok = False
    if not FONT.exists():
        print("✗ шрифт жоқ:", FONT)
        ok = False
    print("✓ дайын" if ok else "жетіспейді")
    sys.exit(0 if ok else 1)


TEMPLATE = {
    "title": "Жоба аты",
    "aspect": "9:16",
    "model": "Veo 3.1 Fast",
    "style": "cinematic, soft natural light, shallow depth of field, warm color grade, 35mm film look",
    "ingredients": [
        {"name": "hero", "desc": "young Kazakh woman, 25, long black hair, beige knit sweater", "image": ""}
    ],
    "scenes": [
        {
            "n": 1, "mode": "text", "dur": 8,
            "ru": "Что происходит в сцене (для пользователя)",
            "prompt": "Close-up, slow push-in. ... Audio: soft ambient room tone, no music. No subtitles, no on-screen text.",
            "file": "01.mp4", "in": 0, "out": None,
            "text": "", "text_y": 300, "transition": "cut", "volume": 1.0
        }
    ],
    "music": None,
    "music_volume": None,
    "keep_audio": True,
    "end_text": ""
}


def cmd_new(a):
    d = proj_dir(a.name)
    d.mkdir(parents=True, exist_ok=True)
    p = d / "plan.json"
    if p.exists() and not a.force:
        die(f"{p} бар. Үстінен жазу үшін --force")
    t = json.loads(json.dumps(TEMPLATE))
    t["title"] = a.name
    p.write_text(json.dumps(t, ensure_ascii=False, indent=2), encoding="utf-8")
    (ROOT / "Бастапқы" / a.name).mkdir(parents=True, exist_ok=True)
    print("✓", p)


# ---------------------------------------------------------------- prompts + storyboard
def full_prompt(plan, s):
    """Flow-ға көшіруге дайын толық промпт (стиль якорі қосылады)."""
    p = s["prompt"].strip()
    style = (plan.get("style") or "").strip()
    if style and style.lower()[:25] not in p.lower():
        p = p.rstrip(". ") + ". Style: " + style + "."
    if "subtitle" not in p.lower():
        p += " No subtitles, no on-screen text."
    return p


def wrap(draw, text, fnt, width):
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        t = (cur + " " + w_).strip()
        if draw.textlength(t, font=fnt) <= width:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w_
    if cur:
        lines.append(cur)
    return lines


def cmd_prompts(a):
    from PIL import Image, ImageDraw
    plan = load_plan(a.name)
    scenes = plan["scenes"]
    if not scenes:
        die("plan.json ішінде сцена жоқ")
    d = proj_dir(a.name)

    # 1) Көшіруге дайын промпттар
    L = [f"# {plan.get('title', a.name)} — Flow промпттары", "",
         f"Flow баптауы: формат {plan.get('aspect', '9:16')}, модель {plan.get('model', 'Veo 3.1 Fast')}, 1 нұсқа (x1).", ""]
    ings = plan.get("ingredients") or []
    if ings:
        L += ["## Ингредиенттер (алдымен осыларды жаса немесе жүкте)", ""]
        for g in ings:
            L += [f"- **{g['name']}**: {g.get('desc', '')}" + (f" (сурет: {g['image']})" if g.get("image") else "")]
        L += [""]
    total = 0
    for s in scenes:
        total += s["dur"]
        L += [f"## Сцена {s['n']} — {MODES.get(s['mode'], s['mode'])}, {s['dur']} с → файл `{s['file']}`", ""]
        if s.get("ru"):
            L += [s["ru"], ""]
        if s["mode"] == "frames":
            L += [f"Бастапқы кадр: {s.get('start', '—')}; соңғы кадр: {s.get('end', '—')}", ""]
        if s["mode"] == "ingredients":
            L += ["Ингредиенттер: " + ", ".join(s.get("use", [g["name"] for g in ings][:3])), ""]
        if s["mode"] == "extend":
            L += [f"Қай клипті жалғастыру: сцена {s.get('from', s['n'] - 1)}", ""]
        L += ["```", full_prompt(plan, s), "```", ""]
    L += [f"Барлығы: {len(scenes)} сцена, ≈ {total} с."]
    pf = d / "промпттар.md"
    pf.write_text("\n".join(L), encoding="utf-8")

    # 2) Раскадровка суреті
    pad, cw = 40, W - 80
    f_t, f_h, f_b, f_s = font(46, 800), font(34, 700), font(30, 500), font(24, 500)
    tmp = Image.new("RGB", (W, 100))
    dr = ImageDraw.Draw(tmp)
    cards = []
    for s in scenes:
        ru = wrap(dr, s.get("ru", ""), f_b, cw - 300)[:5]
        pr = wrap(dr, full_prompt(plan, s), f_s, cw - 40)[:9]
        h = 90 + len(ru) * 40 + 20 + len(pr) * 30 + (50 if s.get("text") else 0) + 40
        cards.append((s, ru, pr, max(h, 330)))
    Ht = 170 + sum(c[3] + 24 for c in cards) + 40
    im = Image.new("RGB", (W, Ht), (16, 16, 20))
    dr = ImageDraw.Draw(im)
    dr.text((pad, 40), f"{plan.get('title', a.name)} — раскадровка", font=f_t, fill="white")
    dr.text((pad, 104), f"{len(scenes)} сцена · ≈ {total} с · {plan.get('aspect', '9:16')} · {plan.get('model', 'Veo 3.1 Fast')}",
            font=f_s, fill=(170, 170, 180))
    y = 170
    for s, ru, pr, h in cards:
        dr.rounded_rectangle((pad, y, W - pad, y + h), 24, fill=(32, 32, 40))
        dr.rounded_rectangle((pad + 20, y + 20, pad + 90, y + 80), 14, fill=(255, 214, 10))
        n = str(s["n"])
        dr.text((pad + 55 - dr.textlength(n, font=f_h) / 2, y + 30), n, font=f_h, fill="black")
        dr.text((pad + 110, y + 22), f"{MODES.get(s['mode'], s['mode'])} · {s['dur']} с", font=f_h, fill="white")
        dr.text((pad + 110, y + 62), f"файл: {s['file']} · переход: {s.get('transition', 'cut')}", font=f_s, fill=(150, 150, 160))
        yy = y + 100
        thumb = s.get("ref") or s.get("start")
        tx = W - pad - 250
        if thumb and (ROOT / thumb).exists():
            try:
                t = Image.open(ROOT / thumb).convert("RGB")
                t.thumbnail((230, 230 * 16 // 9))
                im.paste(t, (tx, y + 20))
            except Exception:
                pass
        for line in ru:
            dr.text((pad + 24, yy), line, font=f_b, fill=(235, 235, 240))
            yy += 40
        yy += 14
        for line in pr:
            dr.text((pad + 24, yy), line, font=f_s, fill=(140, 200, 255))
            yy += 30
        if s.get("text"):
            yy += 10
            dr.text((pad + 24, yy), "Жазу: " + s["text"], font=f_b, fill=(255, 214, 10))
        y += h + 24
    (ROOT / "Раскадровка").mkdir(exist_ok=True)
    out = ROOT / "Раскадровка" / f"{a.name}_раскадровка.jpg"
    im.save(out, quality=90)
    print("✓", pf)
    print("✓", out)


# ---------------------------------------------------------------- clips check
def grab(path, t, out, width=320):
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{max(t, 0):.2f}", "-i", str(path), "-frames:v", "1",
         "-vf", f"scale={width}:-2", str(out)])


def cmd_clips(a):
    from PIL import Image, ImageDraw
    plan = load_plan(a.name)
    work = ROOT / ".flow" / a.name
    work.mkdir(parents=True, exist_ok=True)
    rows, missing = [], []
    for s in plan["scenes"]:
        p = clip_path(a.name, s)
        if not p:
            missing.append(s["file"])
            print(f"✗ сцена {s['n']}: {s['file']} жоқ")
            continue
        i = probe(p)
        warn = []
        if i["w"] > i["h"]:
            warn.append("көлденең (16:9) — ортасынан тік кесіледі")
        if i["dur"] < 1:
            warn.append("тым қысқа")
        out_ = s.get("out") or i["dur"]
        if out_ > i["dur"] + 0.05:
            warn.append(f"out={out_} > ұзақтығы {i['dur']:.1f}")
        print(f"✓ сцена {s['n']}: {p.name} {i['w']}x{i['h']} {i['dur']:.1f}с дыбыс={'бар' if i['audio'] else 'жоқ'}"
              + ("  ⚠ " + "; ".join(warn) if warn else ""))
        ims = []
        for k, t in enumerate((0.1, i["dur"] / 2, i["dur"] - 0.15)):
            fp = work / f"c{s['n']}_{k}.jpg"
            grab(p, t, fp)
            ims.append(Image.open(fp))
        rows.append((s, i, ims))
    if missing:
        print("Жетіспейді:", ", ".join(missing))
    if not rows:
        return
    th = max(im.height for _, _, ims in rows for im in ims)
    sheet = Image.new("RGB", (60 + 3 * 340, 20 + len(rows) * (th + 60)), (16, 16, 20))
    dr = ImageDraw.Draw(sheet)
    y = 20
    for s, i, ims in rows:
        dr.text((20, y), f"{s['n']}. {s['file']} · {i['dur']:.1f}с · басы / ортасы / соңы", font=font(26), fill="white")
        for k, im in enumerate(ims):
            sheet.paste(im, (20 + k * 340, y + 40))
        y += th + 60
    out = ROOT / "Раскадровка" / f"{a.name}_клиптер.jpg"
    out.parent.mkdir(exist_ok=True)
    sheet.save(out, quality=85)
    print("✓", out)


# ---------------------------------------------------------------- lastframe
def cmd_lastframe(a):
    p = Path(a.video)
    if not p.exists():
        die(f"{p} жоқ")
    i = probe(p)
    t = a.t if a.t is not None else max(i["dur"] - 0.05, 0)
    (ROOT / "Раскадровка").mkdir(exist_ok=True)
    out = ROOT / "Раскадровка" / f"{p.stem}_кадр_{t:.1f}с.png"
    run(["ffmpeg", "-y", "-v", "error", "-sseof" if a.t is None else "-ss",
         "-0.1" if a.t is None else f"{t:.2f}", "-i", str(p), "-frames:v", "1", "-update", "1", str(out)])
    print("✓", out)


# ---------------------------------------------------------------- build
def text_png(text, path, y, size=72):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    fnt = font(size, 800)
    lines = wrap(dr, text, fnt, 860)
    lh = int(size * 1.2)
    top = y - lh * len(lines) // 2
    for k, line in enumerate(lines):
        tw = dr.textlength(line, font=fnt)
        x = (W - tw) / 2
        yy = top + k * lh
        dr.rounded_rectangle((x - 28, yy - 10, x + tw + 28, yy + lh), 22, fill=(0, 0, 0, 150))
        dr.text((x, yy), line, font=fnt, fill="white", stroke_width=2, stroke_fill="black")
    im.save(path)


def next_version(name):
    d = ROOT / "Дайын"
    d.mkdir(exist_ok=True)
    n = 1
    while (d / f"{name}_v{n}.mp4").exists():
        n += 1
    return d / f"{name}_v{n}.mp4"


def cmd_build(a):
    plan = load_plan(a.name)
    work = ROOT / ".flow" / a.name
    work.mkdir(parents=True, exist_ok=True)
    keep_audio = plan.get("keep_audio", True)
    segs, times, t0 = [], [], 0.0
    for s in plan["scenes"]:
        if s.get("skip"):
            continue
        p = clip_path(a.name, s)
        if not p:
            die(f"сцена {s['n']}: Бастапқы/{a.name}/{s['file']} жоқ")
        i = probe(p)
        tin = float(s.get("in") or 0)
        tout = float(s.get("out") or i["dur"])
        tout = min(tout, i["dur"])
        dur = tout - tin
        if dur <= 0.2:
            die(f"сцена {s['n']}: in/out дұрыс емес")
        vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
              f"fps={FPS},setsar=1,format=yuv420p")
        fd = 0.3
        if s.get("transition") == "fade":
            vf += f",fade=t=in:st=0:d={fd}"
        nxt = next((x for x in plan["scenes"] if x["n"] > s["n"] and not x.get("skip")), None)
        if nxt and nxt.get("transition") == "fade":
            vf += f",fade=t=out:st={dur - fd:.3f}:d={fd}"
        if plan["scenes"][-1] is s or nxt is None:
            vf += f",fade=t=out:st={max(dur - 0.5, 0):.3f}:d=0.5"
        seg = work / f"seg{s['n']:02d}.mp4"
        cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{tin:.3f}", "-t", f"{dur:.3f}", "-i", str(p)]
        vol = float(s.get("volume", 1.0))
        if keep_audio and i["audio"] and vol > 0:
            af = f"aresample=48000,aformat=channel_layouts=stereo,volume={vol},apad"
            cmd += ["-vf", vf, "-af", af, "-map", "0:v:0", "-map", "0:a:0"]
        else:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-vf", vf, "-map", "0:v:0", "-map", "1:a:0"]
        cmd += ["-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", str(seg)]
        run(cmd)
        segs.append(seg)
        times.append((s, t0, t0 + dur))
        t0 += dur
        print(f"  сцена {s['n']}: {dur:.1f}с")
    total = t0
    lst = work / "list.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in segs))
    joined = work / "joined.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)])

    # жазулар
    overlays = []
    for s, a0, a1 in times:
        if s.get("text"):
            png = work / f"txt{s['n']:02d}.png"
            text_png(s["text"], png, int(s.get("text_y", 300)))
            overlays.append((png, a0 + 0.2, a1 - 0.1))
    if plan.get("end_text"):
        png = work / "end.png"
        text_png(plan["end_text"], png, 960, 80)
        overlays.append((png, max(total - 3.0, 0), total))

    inputs = ["-i", str(joined)]
    for png, _, _ in overlays:
        inputs += ["-i", str(png)]
    fc, last = [], "0:v"
    for k, (_, s0, s1) in enumerate(overlays, 1):
        fc.append(f"[{last}][{k}:v]overlay=0:0:enable='between(t,{s0:.2f},{s1:.2f})'[v{k}]")
        last = f"v{k}"
    vlabel = f"[{last}]" if overlays else "0:v"

    music = plan.get("music")
    alabel = "0:a"
    if music:
        mp = ROOT / music
        if not mp.exists():
            die(f"музыка жоқ: {mp}")
        mi = len(overlays) + 1
        inputs += ["-stream_loop", "-1", "-i", str(mp)]
        has_voice = keep_audio and any(probe(clip_path(a.name, s))["audio"] for s, _, _ in times)
        mv = plan.get("music_volume") or (0.18 if has_voice else 0.7)
        fc.append(f"[{mi}:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,volume={mv},"
                  f"afade=t=out:st={max(total - 1.5, 0):.3f}:d=1.5[m]")
        fc.append("[0:a][m]amix=inputs=2:duration=first:normalize=0[am]")
        alabel = "[am]"
    src = alabel if alabel.startswith("[") else "[0:a]"
    fc.append(f"{src}loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")

    abr = 160_000
    budget = a.max_mb * 8_000_000 * 0.92 - abr * total
    vbr = int(min(max(budget / max(total, 1), 1_500_000), 10_000_000))
    out = next_version(a.name)
    cmd = ["ffmpeg", "-y", "-v", "error"] + inputs + ["-filter_complex", ";".join(fc),
           "-map", vlabel, "-map", "[aout]", "-c:v", "libx264", "-preset", "medium",
           "-b:v", str(vbr), "-maxrate", str(int(vbr * 1.3)), "-bufsize", str(vbr * 2),
           "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "160k",
           "-movflags", "+faststart", "-t", f"{total:.3f}", str(out)]
    run(cmd)
    mb = out.stat().st_size / 1e6
    print(f"✓ {out}  {total:.1f}с  {mb:.1f} МБ")
    if mb > a.max_mb:
        print(f"⚠ {a.max_mb} МБ-тан үлкен — --max-mb азайтып қайта жина")


# ---------------------------------------------------------------- frames
def cmd_frames(a):
    from PIL import Image
    p = Path(a.video)
    i = probe(p)
    work = ROOT / ".flow" / "frames"
    work.mkdir(parents=True, exist_ok=True)
    ims = []
    for k in range(8):
        t = i["dur"] * (k + 0.5) / 8
        fp = work / f"f{k}.jpg"
        grab(p, t, fp, 270)
        ims.append(Image.open(fp))
    th = ims[0].height
    sheet = Image.new("RGB", (4 * 270 + 50, 2 * th + 30), (16, 16, 20))
    for k, im in enumerate(ims):
        sheet.paste(im, (10 + (k % 4) * 280, 10 + (k // 4) * (th + 10)))
    out = work / f"{p.stem}_кадрлар.jpg"
    sheet.save(out, quality=85)
    print("✓", out)


def main():
    ap = argparse.ArgumentParser(description="flow-pro")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("check")
    p = sp.add_parser("new"); p.add_argument("name"); p.add_argument("--force", action="store_true")
    p = sp.add_parser("prompts"); p.add_argument("name")
    p = sp.add_parser("clips"); p.add_argument("name")
    p = sp.add_parser("lastframe"); p.add_argument("video"); p.add_argument("--t", type=float)
    p = sp.add_parser("build"); p.add_argument("name"); p.add_argument("--max-mb", type=float, default=90)
    p = sp.add_parser("frames"); p.add_argument("video")
    a = ap.parse_args()
    if getattr(a, "name", None) and not re.fullmatch(r"[\w\-]+", a.name):
        die("жоба атында бос орын/арнайы таңба болмасын (мысалы reels1)")
    {"check": cmd_check, "new": cmd_new, "prompts": cmd_prompts, "clips": cmd_clips,
     "lastframe": cmd_lastframe, "build": cmd_build, "frames": cmd_frames}[a.cmd](a)


if __name__ == "__main__":
    main()
