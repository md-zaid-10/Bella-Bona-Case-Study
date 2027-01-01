"""Build 3: turns finished copy into files. Images and carousels are PNG, videos and audio stories are MP4.

HTML is drawn in Chrome (your installed one, no download) and looked at right there: cut-off text, tiny type,
overlaps and weak contrast are reported. Videos are single frames plus a voice, joined by ffmpeg.
"""
import html
import logging
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import wave
from pathlib import Path

from . import ad_art as art
from .config import ROOT

log = logging.getLogger("ads")
e = html.escape
FONTS = (ROOT / "static" / "vendor").as_uri()
SIZES = {"static": [(1080, 1350), (1080, 1080)], "carousel": [(1080, 1080)], "video": [(1080, 1920)], "audio": [(1080, 1920)]}
MIN_TYPE, MIN_CONTRAST = 28, 4.4

CSS = f"""
@font-face{{font-family:Bricolage;src:url({FONTS}/bricolage.woff2);font-weight:200 800;font-stretch:75% 100%}}
@font-face{{font-family:Figtree;src:url({FONTS}/figtree.woff2);font-weight:300 900}}
@font-face{{font-family:Caveat;src:url({FONTS}/caveat.woff2);font-weight:400 700}}
*{{box-sizing:border-box;margin:0}}html,body{{overflow:hidden}}body{{position:relative;font-family:Figtree;background:var(--bg);color:var(--fg);display:flex;flex-direction:column}}
h1{{font:800 150px/.95 Bricolage;letter-spacing:-.035em;text-wrap:balance}}
.stage{{flex:1;min-height:0;position:relative}}.scene{{position:absolute;left:50%;top:50%;width:960px;height:700px;transform-origin:0 0}}
.sub{{font-size:40px;line-height:1.24;font-weight:600}}.fine{{font-size:30px;margin-top:10px}}
.foot{{display:flex;justify-content:space-between;align-items:center;gap:24px}}.foot b{{display:block;font-size:42px;line-height:1.15}}.foot small{{font-size:30px}}
.cta{{padding:24px 36px;border-radius:20px;background:var(--btn);color:var(--btnfg);font-weight:800;font-size:36px;white-space:nowrap}}
.t,.bubble{{position:absolute;display:flex;align-items:center;line-height:1.15}}.t span{{position:relative;max-width:100%}}
.bubble{{border-radius:42px;font-weight:650;line-height:1.2;box-shadow:0 10px 26px #14231e33;white-space:nowrap}}
.card{{position:absolute;background:{art.CREAM};color:{art.INK};border-radius:28px;box-shadow:0 20px 50px #14231e38}}
.who{{display:flex;align-items:center;gap:20px;padding-bottom:12px;border-bottom:2px solid #14231e22;font-size:35px;line-height:1.2}}.who b{{display:block;font-size:38px}}.who span{{color:#4c5a54}}.who i{{width:66px;height:66px;border-radius:50%;border:3.5px dashed {art.GREEN}}}
.plan path{{fill:none;stroke:{art.CREAM};stroke-opacity:.75;stroke-width:4;stroke-dasharray:13 10;stroke-linejoin:round}}.bowl{{display:block;width:100%;height:auto;overflow:visible}}
.strike svg{{position:absolute;left:-10px;top:22%;width:calc(100% + 20px);height:60%;overflow:visible}}
[data-s]{{transform-box:fill-box;transform-origin:50% 60%}}
"""

# Runs in the page: fit the type, place the picture, then look for faults. seek() shows one moment of a video.
JS = r"""
const all = (q, r = document) => [...r.querySelectorAll(q)];
function shrink(n, max, min, over) { let s = max; n.style.fontSize = s + "px"; while (s > min && over()) n.style.fontSize = (s -= 2) + "px"; return !over(); }
const faults = [];
const words = (n) => n.textContent.trim().slice(0, 26);
function prepare() {
  const h = document.querySelector("h1");
  if (h && !shrink(h, +h.dataset.max, 60, () => h.scrollWidth > h.clientWidth + 1 || h.offsetHeight > +h.dataset.h)) faults.push("headline is too long for the layout");
  for (const n of all(".t[data-max]")) { const s = n.firstElementChild; if (!shrink(n, +n.dataset.max, +n.dataset.min, () => s.offsetWidth > n.clientWidth + 1 || s.scrollWidth > n.clientWidth + 1 || s.offsetHeight > n.clientHeight + 2)) faults.push("text does not fit: " + words(n)); }
  for (const n of all(".bubble")) if (!shrink(n, +n.dataset.max, +n.dataset.min, () => n.offsetWidth > +n.dataset.width)) faults.push("text does not fit: " + words(n));
  const st = document.querySelector(".stage"), sc = document.querySelector(".scene");
  if (sc) { const k = Math.min(st.clientWidth / 960, st.clientHeight / 700, 1.12); sc.style.transform = `scale(${k}) translate(-50%, -50%)`; if (k < .62) faults.push("the picture gets too small, shorten the text"); }
}
const lum = (c) => { const v = c.match(/[\d.]+/g).slice(0, 3).map((x) => { x /= 255; return x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4; }); return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]; };
function inspect(minType, minContrast) {
  const W = innerWidth, H = innerHeight, seen = all("[data-t]"), k = document.querySelector(".scene"), zoom = k ? k.getBoundingClientRect().width / 960 : 1;
  let small = 999, weak = 99;
  const flat = seen.filter((n) => !n.closest(".scene") && !n.parentElement.closest("[data-t]"));
  for (const n of seen) {
    const r = n.getBoundingClientRect(), inside = n.closest(".scene");
    if (r.left < 10 || r.right > W - 10 || r.top < 10 || r.bottom > H - 10) faults.push("outside the picture: " + words(n));
    for (const m of [n, ...all("*", n)]) if ([...m.childNodes].some((x) => x.nodeType === 3 && x.textContent.trim())) {
      small = Math.min(small, parseFloat(getComputedStyle(m).fontSize) * (inside ? zoom : 1));
      if (!inside) { let b = m; while (b && /, 0\)$/.test(getComputedStyle(b).backgroundColor)) b = b.parentElement; const x = lum(getComputedStyle(m).color), y = lum(getComputedStyle(b || document.body).backgroundColor); weak = Math.min(weak, (Math.max(x, y) + .05) / (Math.min(x, y) + .05)); }
    }
  }
  for (let i = 0; i < flat.length; i++) for (let j = i + 1; j < flat.length; j++) { const a = flat[i].getBoundingClientRect(), b = flat[j].getBoundingClientRect(); if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 4 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 4) faults.push(`texts overlap: ${words(flat[i])} / ${words(flat[j])}`); }
  if (small < minType) faults.push(`type is only ${Math.round(small)} px`);
  if (weak < minContrast) faults.push(`contrast is only ${weak.toFixed(1)}`);
  return [...new Set(faults)];
}
function seek(t, times) {
  let moving = false;
  for (const n of all("[data-s]")) {
    const p = Math.min(1, Math.max(0, (t - times[Math.min(+n.dataset.s, times.length - 1)]) / .36));
    if (p > 0 && p < 1) moving = true;
    const k = 1 + 2.1 * (p - 1) ** 3 + 1.1 * (p - 1) ** 2;
    n.style.opacity = Math.min(1, p * 2.5); n.style.transform = p < 1 ? `rotate(var(--turn, 0deg)) translateY(${(1 - k) * 46}px) scale(${.86 + .14 * k})` : "rotate(var(--turn, 0deg))";
  }
  return moving;
}
"""


def _doc(ad: dict, w: int, h: int, body: str, pad: str, swap: bool = False) -> str:
    bg, fg, accent, btn, btnfg = ad["colors"]
    if swap:
        bg, fg, btn, btnfg = (accent, art.INK, art.INK, art.CREAM)
    return (f'<!doctype html><meta charset="utf-8"><style>{CSS}</style><body style="--bg:{bg};--fg:{fg};--btn:{btn};--btnfg:{btnfg};width:{w}px;height:{h}px;padding:{pad}">{body}<script>{JS}</script>')


def _foot(ad: dict, right: str = "") -> str:
    return f'<div class="foot" data-s="99"><div data-t><b>Bella&amp;Bona</b><small>Bald in {e(ad.get("city") or "Nürnberg")}</small></div><span class="cta" data-t>{e(right or ad["copy"]["cta"])}</span></div>'


def _main(ad: dict, w: int, h: int, sub: bool = True, right: str = "") -> str:
    """Headline, picture, one supporting line, button. Used for images, the first carousel card and videos."""
    c, tall, square = ad["copy"], h > 1500, h == w
    fine = art.SMALL_PRINT.get(ad["template"], "")
    rows = [r for r in c.get("rows") or []]
    body = (f'<h1 data-t data-s="0" data-max="{168 if tall else 150 if not square else 124}" data-h="{h * (.2 if tall else .235 if not square else .2):.0f}" style="margin-bottom:{44 if tall else 32 if not square else 20}px">{e(c["headline"])}</h1>'
            f'<div class="stage"><div class="scene">{art.scene(ad["template"], rows)}</div></div>'
            + (f'<div class="sub" data-t data-s="98" style="margin-top:{44 if tall else 30 if not square else 18}px{";font-size:46px" if tall else ";font-size:36px" if square else ""}">{e(c["sub"])}{f"<div class=fine>{e(fine)}</div>" if fine else ""}</div>' if sub else f'<div class="fine" data-t style="font-weight:600">{e(fine)}</div>' if fine else "")
            + f'<div style="height:{40 if tall else 34 if not square else 18}px"></div>' + _foot(ad, right))
    return _doc(ad, w, h, body, "210px 60px 330px" if tall else "56px 60px 48px" if not square else "44px 56px 36px")


def _card(ad: dict, n: int, of: int, text: str, food: str, last: bool) -> str:
    """One carousel card: a single statement and a bowl that runs out of the picture."""
    bowls = f'<div style="position:absolute;right:{-150 if not last else 30}px;bottom:{-130 if not last else 176}px;width:720px;height:720px;transform:scale({1 if not last else .58});transform-origin:100% 100%">{art.svg(art.top_bowl(food, 360, 360, 2.3), 720, 720)}</div>'
    body = (bowls + f'<div style="position:relative;display:flex;justify-content:space-between;font-size:34px;font-weight:700"><span data-t>Bella&amp;Bona</span><span data-t>{n} / {of}</span></div>'
            f'<h1 data-t data-max="{112 if not last else 92}" data-h="{350 if not last else 400}" style="position:relative;margin-top:54px;width:{960 if not last else 900}px">{e(text)}</h1>{f'<div class="fine" data-t style="position:relative;width:560px;font-weight:600;margin-top:22px">{e(art.SMALL_PRINT[ad["template"]])}</div>' if last and ad["template"] in art.SMALL_PRINT else ""}<div style="flex:1"></div>' + (f'<div style="position:relative">{_foot(ad)}</div>' if last else ""))
    return _doc(ad, 1080, 1080, body, "52px 60px 48px", swap=n % 2 == 0)


def _audio_page(ad: dict, phrase: str, n: int, of: int) -> str:
    c = ad["copy"]
    dots = "".join(f'<i style="width:{44 if i == n else 16}px;height:16px;border-radius:9px;background:var(--fg);opacity:{1 if i == n else .35}"></i>' for i in range(of))
    body = (f'<div class="sub" data-t style="font-size:42px">Zum Hören: {e(c["headline"])}</div><div style="flex:1;display:flex;align-items:center"><h1 data-t data-max="150" data-h="720" style="width:100%">{e(phrase)}</h1></div>'
            f'<div style="height:210px"></div><div style="display:flex;align-items:flex-end;justify-content:space-between;margin-bottom:44px"><div style="display:flex;gap:12px">{dots}</div><div style="width:300px">{art.side_bowl(True)}</div></div>' + _foot(ad))
    return _doc(ad, 1080, 1920, body, "210px 60px 330px")


# ---------------------------------------------------------------- voice
def _gemini_voice(text: str, voice: dict, out: Path) -> bool:
    from google import genai
    from google.genai import types as t
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=t.HttpOptions(api_version="v1beta", timeout=45_000))
    for model in voice["models"]:
        try:
            r = client.models.generate_content(model=model, contents=text, config=t.GenerateContentConfig(response_modalities=["AUDIO"], speech_config=t.SpeechConfig(
                voice_config=t.VoiceConfig(prebuilt_voice_config=t.PrebuiltVoiceConfig(voice_name=voice["name"])))))
            pcm = b"".join(p.inline_data.data for p in r.candidates[0].content.parts if p.inline_data and p.inline_data.data)
            if len(pcm) < 24_000:
                raise ValueError("no sound in the answer")
            with wave.open(str(out), "wb") as f:
                f.setnchannels(1); f.setsampwidth(2); f.setframerate(24_000); f.writeframes(pcm)
            return True
        except Exception as err:
            log.warning("Voice %s failed: %s", model, str(err)[:160])
    return False


def speak(text: str, voice: dict, out: Path) -> str:
    """Gemini's free speech model first, then the voice built into macOS. Returns who spoke, or an empty string."""
    if os.getenv("GEMINI_API_KEY") and _gemini_voice(text, voice, out):
        return "Gemini"
    if shutil.which("say"):
        raw = out.with_suffix(".aiff")
        for args in (["-v", "Anna"], []):
            if subprocess.run(["say", *args, "-o", str(raw), text], capture_output=True, timeout=60).returncode == 0 and raw.exists():
                _ffmpeg("-i", str(raw), "-ar", "24000", "-ac", "1", str(out))
                return "macOS voice"
    return ""


def _ffmpeg(*args: str) -> None:
    import imageio_ffmpeg
    r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True, timeout=180)
    if r.returncode:
        raise RuntimeError("ffmpeg: " + r.stderr.strip()[-300:])


def _seconds(f: Path) -> float:
    with wave.open(str(f)) as w:
        return w.getnframes() / w.getframerate()


# ---------------------------------------------------------------- files
class Studio:
    """Holds one browser for a round of ads. Use it in a single thread."""

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self.p = sync_playwright().start()
        for how in ({"channel": "chrome"}, {}, {"executable_path": os.getenv("CHROME_PATH", "/usr/bin/google-chrome")}):
            try:
                self.browser = self.p.chromium.launch(**how)
                return self
            except Exception as err:
                last = err
        self.p.stop()
        raise RuntimeError("Google Chrome was not found. Install it, or run: .venv/bin/playwright install chromium") from last

    def __exit__(self, *_):
        self.browser.close()
        self.p.stop()

    def _open(self, doc: str, w: int, h: int, tmp: Path):
        page = self.browser.new_page(viewport={"width": w, "height": h})
        f = tmp / "page.html"  # a file, so that the fonts beside it may be loaded
        f.write_text(doc, encoding="utf-8")
        page.goto(f.as_uri())
        page.evaluate("document.fonts.ready.then(() => Promise.all([...document.fonts].map(f => f.load())))")
        page.evaluate("prepare()")
        return page

    def draw(self, ad: dict, base: Path, voice: dict) -> tuple[list[str], list[str], str]:
        """Writes the files and returns (file names, faults, note)."""
        faults, files, note = [], [], ""
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)

            def shot(doc, w, h, name):
                page = self._open(doc, w, h, tmp)
                faults.extend(page.evaluate("([a, b]) => inspect(a, b)", [MIN_TYPE if (w, h) != (1080, 1080) else 24, MIN_CONTRAST]))
                page.screenshot(path=str(base.parent / name))
                page.close()
                files.append(name)

            if ad["format"] == "static":
                for w, h in SIZES["static"]:
                    shot(_main(ad, w, h), w, h, f"{base.name}_{w}x{h}.png")
            elif ad["format"] == "carousel":
                slides = ad["copy"]["slides"]
                of = len(slides) + 2
                shot(_main(ad, 1080, 1080, sub=False, right="Weiter →"), 1080, 1080, f"{base.name}_1.png")
                foods = list(art.FOOD)
                start = sum(map(ord, ad["template"])) % 5
                for i, s in enumerate([*slides, ad["copy"]["sub"]], 2):
                    shot(_card(ad, i, of, s, foods[(start + i) % 5], i == of), 1080, 1080, f"{base.name}_{i}.png")
            else:
                name = f"{base.name}.mp4"
                wav = tmp / "voice.wav"
                who = speak(ad["copy"]["voice"], voice, wav)
                note = f"Voice: {who}" if who else "No voice available, so there is no sound"
                (self._video if ad["format"] == "video" else self._audio)(ad, tmp, wav if who else None, base.parent / name, faults)
                files += [name, f"{base.name}_cover.png"]
        return files, list(dict.fromkeys(faults)), note

    def _join(self, frames: list[tuple[Path, float]], wav: Path | None, out: Path, tmp: Path, wave_color: str = "") -> None:
        lst = tmp / "frames.txt"
        lst.write_text("".join(f"file '{f}'\nduration {d:.3f}\n" for f, d in frames) + f"file '{frames[-1][0]}'\n")
        total = sum(d for _, d in frames)
        args = ["-f", "concat", "-safe", "0", "-i", str(lst)] + (["-i", str(wav)] if wav else [])
        base = "[0:v]fps=30,format=yuv420p[v]"
        if wave_color and wav:
            base = f"[0:v]fps=30[b];[1:a]showwaves=s=640x190:mode=cline:rate=30:scale=sqrt:colors=0x{wave_color.lstrip('#')}[w];[b][w]overlay=60:1190:eof_action=pass,format=yuv420p[v]"
        _ffmpeg(*args, "-filter_complex", base, "-map", "[v]", *(["-map", "1:a", "-af", "apad", "-c:a", "aac", "-b:a", "128k"] if wav else []), "-t", f"{total:.2f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-movflags", "+faststart", str(out))

    def _video(self, ad: dict, tmp: Path, wav: Path | None, out: Path, faults: list[str]) -> None:
        page = self._open(_main(ad, 1080, 1920), 1080, 1920, tmp)
        faults.extend(page.evaluate("([a, b]) => inspect(a, b)", [MIN_TYPE, MIN_CONTRAST]))
        steps = sorted({int(x) for x in page.evaluate("all('[data-s]').map(n => +n.dataset.s)")} - {0, 98, 99})
        total = max(8.0, (_seconds(wav) if wav else 0) + 1.2)
        end = total - 3.2                                      # the offer stays on screen for the last three seconds
        gap = (end - .6) / max(1, len(steps))
        when = {0: -1.0, 98: end, 99: end + .25} | {s: .3 + i * gap for i, s in enumerate(steps)}  # the headline is there from the first frame
        times = [when.get(s, when[max(k for k in when if k <= s)] if s else -1.0) for s in range(100)]
        frames, t, step = [], 0.0, 1 / 15
        while t < total:
            moving = page.evaluate("([t, times]) => seek(t, times)", [t, times])
            f = tmp / f"f{len(frames):04d}.jpg"
            page.screenshot(path=str(f), type="jpeg", quality=92)
            nxt = t + step if moving else min([x for x in when.values() if x > t] + [total]) + .001  # nothing moves: hold the frame
            frames.append((f, min(nxt, total) - t))
            t = nxt
        page.screenshot(path=str(out.with_name(out.stem + "_cover.png")))
        page.close()
        self._join(frames, wav, out, tmp)

    def _audio(self, ad: dict, tmp: Path, wav: Path | None, out: Path, faults: list[str]) -> None:
        phrases: list[str] = []
        for s in re.split(r"(?<=[.!?])\s+", ad["copy"]["voice"].replace("Bella und Bona", "Bella&Bona").strip()):
            if phrases and len(phrases[-1]) + len(s) < 38:
                phrases[-1] += " " + s
            else:
                phrases.append(s)
        total, chars = (_seconds(wav) if wav else 14.0), sum(len(p) + 6 for p in phrases)
        frames = []
        for i, ph in enumerate(phrases):
            page = self._open(_audio_page(ad, ph, i, len(phrases)), 1080, 1920, tmp)
            faults.extend(page.evaluate("([a, b]) => inspect(a, b)", [MIN_TYPE, MIN_CONTRAST]))
            f = tmp / f"a{i:02d}.png"
            page.screenshot(path=str(f))
            if not i:
                shutil.copy(f, out.with_name(out.stem + "_cover.png"))
            page.close()
            frames.append((f, total * (len(ph) + 6) / chars + (1.2 if i == len(phrases) - 1 else 0)))
        self._join(frames, wav, out, tmp, ad["colors"][1])
