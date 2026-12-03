"""Record docs/images/demo.gif: a scripted session in headless Chrome, captured as timed frames.

Start the backend (offline mode is enough) and the web UI on http://localhost:5174, then, from the repo root:

    uv run --with playwright python docs/images/record_demo.py /tmp/askdata-frames
    ffmpeg -f concat -safe 0 -i /tmp/askdata-frames/frames.txt \
      -vf "split[a][b];[a]palettegen=max_colors=160:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" \
      -loop 0 docs/images/demo.gif

Uses the locally installed Google Chrome (channel="chrome"), so no browser download is needed.
Waiting for the model is fast-forwarded about 3x so the GIF stays short.
"""
import hashlib
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)
for f in OUT.glob("frame_*.png"):
    f.unlink()
URL = "http://localhost:5174/"
frames: list[tuple[str, float]] = []  # (file, seconds shown)
last_hash = None


def snap(page, seconds: float):
    """Capture a frame; if it equals the previous one, just extend that frame's duration."""
    global last_hash
    png = page.screenshot(type="png")
    h = hashlib.md5(png).hexdigest()
    if h == last_hash and frames:
        name, d = frames[-1]
        frames[-1] = (name, d + seconds)
        return
    name = f"frame_{len(frames):04d}.png"
    (OUT / name).write_bytes(png)
    frames.append((name, seconds))
    last_hash = h


def busy(page) -> bool:
    return page.evaluate("!!document.querySelector('.send.stop')")


def follow_answer(page, real_step=0.35, shown=0.12, timeout=120):
    """Film a streaming answer, fast-forwarded (each real 0.35 s is shown for 0.12 s)."""
    t0 = time.time()
    while not busy(page) and time.time() - t0 < 5:  # wait for it to start
        time.sleep(0.05)
    while busy(page) and time.time() - t0 < timeout:
        snap(page, shown)
        time.sleep(real_step)
    time.sleep(0.6)  # chart animation settles
    snap(page, 0.15)


def type_question(page, text: str):
    page.click("textarea")
    for ch in text:
        page.keyboard.type(ch)
        time.sleep(0.05)
        snap(page, 0.09)
    snap(page, 0.6)  # let the type-ahead hints be seen
    page.keyboard.press("Escape")
    page.keyboard.press("Enter")


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=1, locale="zh-CN")
    page = ctx.new_page()
    # Fixed look for the recording: ink + teal, dark, Chinese UI, fresh history.
    page.add_init_script("""
      if (!sessionStorage.getItem('seeded')) {
        localStorage.clear();
        localStorage.setItem('appearance', 'manual');
        localStorage.setItem('theme', 'dark');
        localStorage.setItem('palette', 'ink');
        localStorage.setItem('ui-lang', 'zh');
        sessionStorage.setItem('seeded', '1');
      }
    """)
    page.goto(URL)
    page.wait_for_selector(".hero .card-q", timeout=60000)
    time.sleep(1.5)  # hero animation
    snap(page, 2.2)

    # 1) e-commerce: type a question, stream the answer and bar chart
    type_question(page, "2025年第一季度各大区的成交总额")
    follow_answer(page)
    snap(page, 2.6)

    # 2) finance: switch domain, click the trend card, line chart with an anomaly
    page.click(".dtab:nth-child(2)")
    page.wait_for_selector(".hero .card-q")
    time.sleep(0.8)
    snap(page, 1.6)
    page.hover(".card-q:nth-child(1)")
    time.sleep(0.3)
    snap(page, 0.7)
    page.click(".card-q:nth-child(1)")
    follow_answer(page)
    snap(page, 2.8)

    # 3) switch the UI language to English on a new chat
    page.click(".new-chat")
    page.wait_for_selector(".hero")
    time.sleep(0.6)
    snap(page, 1.0)
    page.click(".lang button:nth-child(3)")  # EN (thumb is the first child)
    time.sleep(0.6)
    snap(page, 2.6)
    browser.close()

lines = []
for name, d in frames:
    lines += [f"file '{name}'", f"duration {d:.3f}"]
lines.append(f"file '{frames[-1][0]}'")  # concat demuxer needs the last file repeated
(OUT / "frames.txt").write_text("\n".join(lines) + "\n")
total = sum(d for _, d in frames)
print(f"{len(frames)} frames, {total:.1f}s")
