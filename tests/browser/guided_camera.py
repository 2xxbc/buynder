"""Grade check guided camera, with a fake camera and the fake API: the outline, the full-size photo and the outline hint going to the server,
the level guide (granted, refused, missing), a refused camera falling back to choosing a photo, closing/Esc/leaving stopping the camera,
the leveled-photo note, 360 px and desktop, reduced motion.
Run (dev server for the branch on :5199):  python tests/browser/guided_camera.py [--site http://localhost:5199]"""
import argparse
import os
import re
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default=os.path.expanduser("~/buynder-screens/grade-guide"))
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
ANNOT = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


TRACK_SPY = """
window.__streams = [];
const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia = async (c) => { const s = await real(c); window.__streams.push(s); window.__constraints = c; return s; };
"""
ORIENT = """
window.__perm = '%s';
window.DeviceOrientationEvent = window.DeviceOrientationEvent || function () {};
%s
window.__tilt = (b, g) => { const e = new Event('deviceorientation'); e.beta = b; e.gamma = g; window.dispatchEvent(e); };
"""


def running(page):
    return page.evaluate("window.__streams.filter(s => s.getTracks().some(t => t.readyState === 'live')).length")


def new_page(pw, width, perm=None, camera=True, reduced=True):
    browser = pw.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
    ctx = browser.new_context(viewport={"width": width, "height": 800}, reduced_motion="reduce" if reduced else "no-preference", permissions=["camera"] if camera else [])
    page = ctx.new_page()
    script = TRACK_SPY
    if not camera:
        script = "navigator.mediaDevices.getUserMedia = () => Promise.reject(Object.assign(new Error('x'), {name: 'NotAllowedError'}));"
    if perm == "granted" or perm == "denied":
        script += ORIENT % (perm, "window.DeviceOrientationEvent.requestPermission = () => Promise.resolve(window.__perm);")
    elif perm == "missing":
        script += "delete window.DeviceOrientationEvent;" + "window.__tilt = () => {};"
    else:
        script += ORIENT % ("granted", "")
    page.add_init_script(script)
    api = FakeApi(logged_in=True)
    posts = []
    page.on("request", lambda r: posts.append(r) if "/grade-photo" in r.url and r.method == "POST" else None)
    page.route(f"{API_ORIGIN}/**", api.handle)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    return browser, page, api, posts, errors


def open_grade(page):
    page.goto(args.site + "/scanner?mode=grade")
    page.wait_for_selector("text=front of the card")


def run(width, name):
    with sync_playwright() as pw:
        # --- granted tilt, a capture with hint, leveled note
        browser, page, api, posts, errors = new_page(pw, width, "granted")
        leveled = {"ok": True, "side": "front", "problems": [], "annotated": ANNOT, "leveled": True, "tilt": 14.0, "flat": ANNOT}
        api.handlers.append(("POST", r"/grade-photo", lambda a, b: (200, leveled)))
        open_grade(page)
        ok(page.get_by_test_id("level-it").is_checked(), f"[{name}] Level it for me is on by default")
        ok(page.get_by_role("button", name=re.compile("Open the camera")).count() == 1, f"[{name}] camera button")
        ok(page.locator("input[type=file]").count() == 1, f"[{name}] choose-a-photo fallback is still there")
        page.get_by_test_id("open-camera").click()
        page.wait_for_selector("[data-testid=guided-camera]")
        page.wait_for_selector("[data-testid=outline]")
        ok(page.get_by_test_id("guided-camera").get_attribute("aria-modal") == "true", f"[{name}] camera is a modal dialog")
        ok(page.evaluate("document.activeElement.hasAttribute('data-shutter')"), f"[{name}] focus starts on the shutter")
        ok(running(page) == 1, f"[{name}] one live camera stream")
        cons = page.evaluate("JSON.stringify(window.__constraints)")
        ok("4096" in cons and "environment" in cons, f"[{name}] asks for the back camera at the highest size ({cons[:90]})")
        ok(page.get_by_test_id("camera-help").inner_text().startswith("Fit the front"), f"[{name}] one short help line")
        box = page.locator("[data-testid=guided-camera] svg").bounding_box()
        ok(box["width"] > 100, f"[{name}] outline drawn")
        page.screenshot(path=f"{args.out}/camera-{name}.png")
        # level guide
        page.get_by_role("switch", name="Level guide").click()
        page.wait_for_timeout(200)
        page.evaluate("window.__tilt(12, 3)")
        page.wait_for_timeout(150)
        help_text = page.get_by_test_id("camera-help").inner_text()
        ok("Leaning" in help_text and "lower the top" in help_text, f"[{name}] live lean in plain words ({help_text})")
        ok(page.get_by_test_id("level-bubble").count() == 1, f"[{name}] bubble shown")
        page.screenshot(path=f"{args.out}/camera-level-{name}.png")
        page.evaluate("window.__tilt(1, 1)")
        page.wait_for_timeout(150)
        ok("Flat" in page.get_by_test_id("camera-help").inner_text(), f"[{name}] says flat when flat")
        ok(page.get_by_test_id("camera-help").evaluate("e => e.className").find("up-bright") >= 0, f"[{name}] turns green when flat")
        ok(page.evaluate("localStorage.getItem('gradeLevelGuide')") == "1", f"[{name}] the choice is remembered")
        ok(page.locator("[data-shutter]").is_enabled(), f"[{name}] shutter never blocked")
        page.locator("[data-shutter]").click()
        page.wait_for_selector("text=We leveled this photo")
        ok(page.get_by_test_id("guided-camera").count() == 0, f"[{name}] camera closed after the capture")
        ok(running(page) == 0, f"[{name}] camera stopped after the capture")
        body = posts[-1].post_data_buffer.decode("latin1")
        ok('name="hint"' in body and 'name="level"' in body, f"[{name}] hint and level sent with the photo")
        hint = re.search(r'name="hint"\r\n\r\n(\[\[.*?\]\])', body)
        ok(hint is not None and hint.group(1).count("[") == 5, f"[{name}] hint is 4 corners ({hint and hint.group(1)})")
        m = re.search(r'filename="front.jpg".*?\r\n\r\n', body, re.S)
        ok(m is not None, f"[{name}] the photo is sent as a file")
        ok(page.get_by_test_id("leveled").get_by_alt_text("Your front photo after leveling").count() == 1, f"[{name}] flattened card shown next to the photo")
        ok(page.get_by_role("button", name="Retake it flat").count() == 1, f"[{name}] easy Retake")
        ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"[{name}] no sideways scrolling")
        page.screenshot(path=f"{args.out}/leveled-{name}.png", full_page=True)
        # reopen: level guide choice remembered; Esc closes and stops
        page.get_by_role("button", name="Retake it flat").click()
        page.wait_for_selector("[data-testid=guided-camera]")
        ok(page.get_by_role("switch", name="Level guide").is_checked(), f"[{name}] the switch comes back on")
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        ok(page.get_by_test_id("guided-camera").count() == 0 and running(page) == 0, f"[{name}] Esc closes and stops the camera")
        page.get_by_test_id("open-camera").click()
        page.wait_for_selector("[data-testid=guided-camera]")
        page.get_by_role("button", name="Close the camera").click()
        ok(page.get_by_test_id("guided-camera").count() == 0 and running(page) == 0, f"[{name}] the close button closes and stops the camera")
        ok(page.evaluate("window.__streams.length") >= 3, f"[{name}] (several opens were tested)")
        # leaving the page while open
        page.get_by_test_id("open-camera").click()
        page.wait_for_selector("[data-testid=guided-camera]")
        page.evaluate("window.history.pushState({}, '', '/market'); window.dispatchEvent(new PopStateEvent('popstate'))")
        page.wait_for_timeout(400)
        ok(running(page) == 0, f"[{name}] leaving the page stops the camera")
        # switching apps
        open_grade(page)
        page.get_by_test_id("open-camera").click()
        page.wait_for_selector("[data-testid=guided-camera]")
        page.evaluate("Object.defineProperty(document, 'hidden', {value: true, configurable: true}); document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_timeout(300)
        ok(page.get_by_test_id("guided-camera").count() == 0 and running(page) == 0, f"[{name}] switching apps closes and stops the camera")
        ok(not errors, f"[{name}] no page errors {errors}")
        browser.close()

        # --- tilt permission refused
        browser, page, api, posts, errors = new_page(pw, width, "denied")
        open_grade(page)
        page.evaluate("localStorage.removeItem('gradeLevelGuide')")
        page.get_by_test_id("open-camera").click()
        page.wait_for_selector("[data-testid=guided-camera]")
        page.get_by_role("switch", name="Level guide").click()
        page.wait_for_selector("[data-testid=tilt-note]")
        ok("not allowed" in page.get_by_test_id("tilt-note").inner_text(), f"[{name}] refused motion: says so")
        page.wait_for_selector("[data-shutter]:not([disabled])", timeout=8000)
        ok(not page.get_by_role("switch", name="Level guide").is_checked() and page.locator("[data-shutter]").is_enabled(), f"[{name}] refused motion: camera still usable")
        browser.close()
        # --- no tilt sensor at all
        browser, page, api, posts, errors = new_page(pw, width, "missing")
        open_grade(page)
        page.evaluate("localStorage.removeItem('gradeLevelGuide')")
        page.get_by_test_id("open-camera").click()
        page.wait_for_selector("[data-testid=guided-camera]")
        page.get_by_role("switch", name="Level guide").click()
        page.wait_for_selector("[data-testid=tilt-note]")
        ok("does not have a tilt sensor" in page.get_by_test_id("tilt-note").inner_text(), f"[{name}] missing sensor: says so")
        page.wait_for_selector("[data-shutter]:not([disabled])", timeout=8000)
        ok(page.locator("[data-shutter]").is_enabled(), f"[{name}] missing sensor: camera still usable")
        browser.close()
        # --- camera refused
        browser, page, api, posts, errors = new_page(pw, width, None, camera=False)
        open_grade(page)
        page.get_by_test_id("open-camera").click()
        page.wait_for_selector("[data-testid=camera-message]")
        ok("blocked" in page.get_by_test_id("camera-message").inner_text(), f"[{name}] refused camera: clear message")
        ok(page.get_by_test_id("guided-camera").count() == 0 and page.locator("input[type=file]").count() == 1, f"[{name}] refused camera: choose-a-photo still works")
        browser.close()


with sync_playwright() as pw:
    pass
run(360, "360")
run(1280, "1280")
print("ALL PASSED" if not fails else f"FAILED {len(fails)}")
sys.exit(1 if fails else 0)
