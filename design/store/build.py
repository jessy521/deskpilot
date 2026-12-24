"""Builds the store and directory images (macOS, needs Google Chrome and Pillow):

    cd mobile && flutter test --no-pub --update-goldens tool/store_screens_test.dart   # the app's screens
    python3 design/store/build.py

play/        1080 x 1920 phone screenshots for Google Play
directories/ 1270 x 760 images for Product Hunt, AlternativeTo, SaaSHub and the like
The phone screens are the app's own code with sample data; the browser screens are real sessions, with the
Windows wallpaper (a Microsoft photo) and desktop icons covered by our own drawing, wallpaper.svg.
"""
import pathlib
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "design/store"
APP = ROOT / "mobile/build/store_screens"
WEB = ROOT / "website/src/assets"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

CSS = """
@import url('https://fonts.googleapis.com/css2?family=Geist:wght@400;500&family=Instrument+Serif:ital@0;1&display=block');
* { box-sizing: border-box; margin: 0; }
body { background: #f5f1e8; color: #1e2230; font-family: Geist, sans-serif; overflow: hidden; position: relative; }
h1 { font: 400 1em/1 'Instrument Serif', serif; letter-spacing: -0.02em; text-wrap: balance; }
h1 em { color: #b97c17; }
.sun { position: absolute; border-radius: 50%; background: #f2b544; opacity: .42; }
.phone { position: absolute; background: #1e2230; overflow: hidden; }
.phone .in { position: relative; overflow: hidden; background: #111318; }
.phone img { display: block; width: 100%; }
.live { position: absolute; left: 0; width: 100%; background: #000; display: grid; place-items: center; }
.win { position: absolute; background: #1e2230; overflow: hidden; box-shadow: 0 18px 50px rgba(30,34,48,.28); }
.win img { display: block; width: 100%; }
"""


def phone(screen, width, style, live=False):
    """A plain frame round one app screen. In 'live', a real session's picture goes where the video plays."""
    pad = round(width * 0.028)
    inner = width - 2 * pad
    over = ""
    strip = "#08090b" if screen in ("approval", "permissions", "video-approve") else "#111318"  # dimmed behind a sheet
    if live:  # the video area is 16:10, straight under the 56 dp app bar of a 411 dp wide screen
        top = inner * 56 / 411.43
        over = (f'<div class="live" style="top:{top:.1f}px;height:{inner * 10 / 16:.1f}px">'
                f'<img src="{(WEB / "browser-full.webp").as_uri()}"></div>')
    return (f'<div class="phone" style="width:{width}px;padding:{pad}px;border-radius:{width * .095:.0f}px;{style}">'
            f'<div class="in" style="border-radius:{width * .07:.0f}px">'
            f'<div style="height:{width * .045:.0f}px;background:{strip}"></div>'
            f'<div style="position:relative"><img src="{(APP / (screen + ".png")).as_uri()}">{over}</div></div></div>')


def render(name, w, h, body):
    with tempfile.TemporaryDirectory() as tmp:
        page = pathlib.Path(tmp) / "p.html"
        page.write_text(f'<!doctype html><meta charset="utf-8"><style>{CSS} body{{width:{w}px;height:{h}px}}</style>{body}')
        png = pathlib.Path(tmp) / "p.png"
        cmd = [CHROME, "--headless", "--hide-scrollbars", "--allow-file-access-from-files",
               f"--user-data-dir={tmp}/profile", "--force-device-scale-factor=1", f"--window-size={w},{h}",
               "--virtual-time-budget=8000", f"--screenshot={png}", page.as_uri()]
        # Chrome now and then crashes on start when several start together: try once more
        if subprocess.run(cmd, capture_output=True, timeout=60).returncode:
            subprocess.run(cmd, check=True, capture_output=True, timeout=60)
        out = OUT / name
        out.parent.mkdir(exist_ok=True)
        Image.open(png).convert("RGB").save(out, optimize=True)  # no transparency: Google Play refuses it
        print(name, Image.open(out).size, f"{out.stat().st_size // 1024} KB")


JOBS = []


def play(name, title, screen, live=False):
    JOBS.append((f"play/{name}.png", 1080, 1920,
                 '<div class="sun" style="width:1000px;height:1000px;left:40px;top:560px"></div>'
           f'<h1 style="font-size:112px;text-align:center;padding:96px 60px 0">{title}</h1>'
           + phone(screen, 740, "left:170px;top:396px", live)))


def wide(name, title, body):
    JOBS.append((f"directories/{name}.png", 1270, 760,
                 '<div class="sun" style="width:620px;height:620px;left:560px;top:150px"></div>'
           f'<h1 style="font-size:64px;padding:44px 56px 0">{title}</h1>' + body))


def window(shot, style):
    return f'<div class="win" style="border-radius:14px;{style}"><img src="{(WEB / shot).as_uri()}"></div>'


play("1-control", "Your computer, <em>on your phone.</em>", "live", live=True)
play("2-ask", "Just say what <em>you need.</em>", "chat")
play("3-approve", "It asks before <em>making changes.</em>", "approval")
play("4-permissions", "You choose what <em>it can reach.</em>", "permissions")
play("5-computers", "All your computers, <em>one tap away.</em>", "laptops")

wide("1-overview", "Control your computer <em>from your phone.</em>",
     window("browser-full.webp", "left:56px;top:168px;width:1000px") + phone("live", 300, "left:900px;top:150px", live=True))
wide("2-ask", "Just say what <em>you need.</em>",
     phone("chat", 294, "left:290px;top:146px") + phone("approval", 294, "left:686px;top:146px"))
wide("3-browser", "Works in <em>any browser.</em>", window("browser-chat.webp", "left:56px;top:162px;width:1158px"))
wide("4-permissions", "You choose <em>what it can reach.</em>",
     window("browser-rules.webp", "left:225px;top:152px;width:820px"))

def run(jobs):
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda job: render(*job), jobs))  # list(): raise if one failed


if __name__ == "__main__":
    run(JOBS)
