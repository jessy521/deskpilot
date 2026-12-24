"""Builds the 1920 x 1080 scene images for the demo video (macOS, needs Google Chrome and Pillow):

    cd mobile && flutter test --no-pub --update-goldens tool/store_screens_test.dart
    python3 design/video/build.py

The phone screens are the app's own code with sample data. The laptop and its desktop are a drawing.
"""
import importlib.util
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("store", HERE.parent / "store/build.py")
store = importlib.util.module_from_spec(spec)
spec.loader.exec_module(store)

WALL = (HERE.parent / "store/wallpaper.svg").as_uri()
LOGO = (store.ROOT / "website/public/favicon.svg").as_uri()
JOBS = []


def desktop(width, zipped):
    """The laptop's desktop: our wallpaper, and the zip file once it has been made."""
    u = width / 100
    icon = (f'<div style="position:absolute;right:{4 * u}px;top:{5 * u}px;width:{17 * u}px;text-align:center;color:#fff;'
            f'font-size:{1.9 * u}px"><div style="margin:0 auto {u}px;width:{8 * u}px;height:{10 * u}px;background:#f5f1e8;'
            f'border-radius:{u}px;color:#1e2230;font-weight:500;font-size:{2.4 * u}px;padding-top:{6 * u}px">ZIP</div>'
            'invoices-nov.zip</div>') if zipped else ""
    return (f'<div style="position:relative;width:{width}px;height:{width * .625}px;overflow:hidden;'
            f'background:url({WALL}) center/cover">{icon}</div>')


def laptop(width, zipped, style):
    return (f'<div style="position:absolute;{style}"><div style="padding:16px;background:#1e2230;border-radius:24px 24px 0 0">'
            f'{desktop(width, zipped)}</div><div style="margin:0 -70px;height:26px;background:#c9c3b4;'
            'border-radius:4px 4px 26px 26px"></div></div>')


def live_phone(width, style, zipped=False):
    screen = "video-live-done" if zipped else "video-live"
    inner = width - 2 * round(width * 0.028)
    html = store.phone(screen, width, style, live=True)
    a = html.index('<img src="' + (store.WEB / "browser-full.webp").as_uri())
    return html[:a] + desktop(inner, zipped) + html[html.index("</div>", a):]


def scene(name, title, body, size=132):
    JOBS.append((f"../video/scenes/{name}.png", 1920, 1080,
                 '<div class="sun" style="width:980px;height:980px;left:960px;top:60px"></div>'
                 f'<div style="position:absolute;left:110px;top:0;height:1080px;width:760px;display:grid;align-content:center">'
                 f'<h1 style="font-size:{size}px">{title}</h1></div>' + body))


# Close up, so the words are readable on a phone: the frame runs off the top or the bottom of the picture.
CLOSE = 760
TOP = "left:1010px;top:90px"
BOTTOM = "left:1010px;bottom:70px"
scene("2-see", "See it <em>from your phone.</em>",
      laptop(800, False, "left:830px;top:330px") + live_phone(400, "left:1460px;top:130px"), 120)
scene("3-ask", "Say what <em>you need.</em>", store.phone("video-ask", CLOSE, BOTTOM))
scene("4-working", "It works on <em>your computer.</em>", store.phone("video-working", CLOSE, TOP))
scene("5-approve", "It asks <em>first.</em>", store.phone("video-approve", CLOSE, BOTTOM))
scene("6-done", "Done.", laptop(760, True, "left:420px;top:290px") + store.phone("video-done", 640, "left:1220px;top:150px"))
scene("7-take-over", "Or take over <em>yourself.</em>", live_phone(CLOSE, TOP, True))
JOBS.append(("../video/scenes/8-end.png", 1920, 1080,
             '<div class="sun" style="width:900px;height:900px;left:510px;top:90px"></div>'
             '<div style="position:relative;height:1080px;display:grid;align-content:center;justify-items:center;text-align:center;gap:34px">'
             f'<img src="{LOGO}" style="width:150px"><h1 style="font-size:150px;max-width:1300px">Control your computer <em>from your phone.</em></h1>'
             '<div style="font-size:52px;font-weight:500">lapwing.club</div>'
             '<div style="font-size:32px">Free for Mac and Windows · End-to-end encrypted</div></div>'))


def tall(name, title, body):
    """1080 x 1920. Shorts, Reels and TikTok draw over the bottom 350 px or so: nothing that matters goes there."""
    JOBS.append((f"../video/scenes/tall/{name}.png", 1080, 1920,
                 '<div class="sun" style="width:1000px;height:1000px;left:40px;top:520px"></div>'
                 f'<h1 style="font-size:132px;text-align:center;padding:150px 50px 0">{title}</h1>' + body))


def short_phone(screen):
    """The same screen on a shorter phone: the empty middle of the chat is left out."""
    src = (store.APP / f"{screen}.png").as_uri()
    strip = "#08090b" if screen == "video-approve" else "#111318"
    return ('<div class="phone" style="left:90px;top:460px;width:900px;padding:25px;border-radius:86px">'
            f'<div class="in" style="border-radius:63px"><div style="height:40px;background:{strip}"></div>'
            f'<div style="height:480px;overflow:hidden"><img src="{src}"></div>'
            f'<div style="height:480px;overflow:hidden;position:relative"><img src="{src}" style="position:absolute;bottom:0"></div>'
            '</div></div>')


CLOSE_TALL = "left:90px;top:500px"
tall("1-cafe", "The file you need is <em>on your computer.</em>", "")
tall("2-see", "See it <em>from your phone.</em>", laptop(840, False, "left:104px;top:560px") + live_phone(440, "left:580px;top:760px"))
tall("3-ask", "Say what <em>you need.</em>", short_phone("video-ask"))
tall("4-working", "It works on <em>your computer.</em>", store.phone("video-working", 900, CLOSE_TALL))
tall("5-approve", "It asks <em>first.</em>", short_phone("video-approve"))
tall("6-done", "Done.", laptop(840, True, "left:104px;top:380px") + store.phone("video-done", 700, "left:190px;top:890px"))
tall("7-take-over", "Or take over <em>yourself.</em>", live_phone(900, CLOSE_TALL, True))
JOBS.append(("../video/scenes/tall/8-end.png", 1080, 1920,
             '<div class="sun" style="width:940px;height:940px;left:70px;top:400px"></div>'
             '<div style="position:relative;height:1740px;display:grid;align-content:center;justify-items:center;text-align:center;gap:44px">'
             f'<img src="{LOGO}" style="width:170px"><h1 style="font-size:150px;padding:0 70px">Control your computer <em>from your phone.</em></h1>'
             '<div style="font-size:66px;font-weight:500">lapwing.club</div>'
             '<div style="font-size:38px;line-height:1.5">Free for Mac and Windows<br>End-to-end encrypted</div></div>'))

if __name__ == "__main__":
    store.run(JOBS)
