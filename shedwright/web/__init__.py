"""Builds the 3D pages and drives a local Edge or Chrome to turn them into images, PDF and video."""
import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.parse
from html import escape
from pathlib import Path

from .. import plans
from ..frame import STEPS

HERE = Path(__file__).parent


def _read(name):
    return (HERE / name).read_text(encoding="utf-8")


def _json(data):
    return json.dumps(data, separators=(",", ":")).replace("</", "<\\/")


def payload(shed, checks, cuts=None):
    """The model as the 3D pages need it, in mm."""
    import math

    from ..geom import AXIS, PLANES, ccw

    count = {}
    for m in shed.members:
        count[m.mark] = count.get(m.mark, 0) + 1
    members = []
    for m in shed.members:
        axis = [0.0, 0.0, 0.0]
        if m.along or m.role in ("floor deck", "roof deck"):
            axis[AXIS[m.axis] if m.along else 0] = 1.0
        else:
            ia, ib = PLANES[m.axis]
            axis[ia], axis[ib] = math.cos(m.angle), math.sin(m.angle)
        members.append({
            "k": m.mark, "r": m.role, "s": m.step, "a": m.axis, "m": m.material, "w": m.wall, "S": m.section,
            "L": round(m.length, 1), "n": count[m.mark], "l": round(m.lo, 2), "h": round(m.hi, 2),
            "p": [[[round(a, 2), round(b, 2)] for a, b in ccw(p)] for p in m.parts],
            "e": [[[round(v, 2) for v in q] for q in e] for e in m.outline()],
            "c": [round(v) for v in m.centroid], "d": [round(v, 4) for v in axis]})
    top = max(m.box[1][2] for m in shed.members)
    return {"name": shed.spec["name"], "size": [shed.W, shed.D, top], "steps": STEPS, "members": members,
            "checks": checks.results, "cuts": cuts.summary() if cuts else None}


def viewer(shed, checks, cuts=None):
    return (_read("viewer.html").replace("__TITLE__", escape(shed.spec["name"]))
            .replace("__ENGINE__", _read("engine.js")).replace("__DATA__", _json(payload(shed, checks, cuts))))


def film(final, draft=None):
    """final and draft are (shed, checks, cuts) triples; cuts may be None for the draft."""
    shed, checks, cuts = final
    said = {}
    if draft:
        before = {r["title"]: r for r in draft[1].results if r["status"] == "fail"}
        after = {r["title"]: r for r in checks.results}
        paths = {"rafter": ("roof", "rafter"), "joist": ("floor", "joist"), "stud": ("walls", "stud")}
        for title, was in before.items():
            now, key = after.get(title), was["id"]
            if now is None:
                continue
            if key in paths:
                a, b = paths[key]
                old, new = draft[0].spec[a][b], shed.spec[a][b]
                said[title] = [f"{old} timber: {was['ratio'] * 100:.0f}% of the limit",
                               f"{old} to {new}: {now['ratio'] * 100:.0f}% of the limit"]
            elif key == "anchors":
                old, new = draft[0].spec["floor"]["anchors"], shed.spec["floor"]["anchors"]
                said[title] = [f"{old} anchors, needs {was['fix']['value']}", f"{old} to {new} anchors"]
            elif key == "racking":
                said[title] = [f"{was['ratio'] * 100:.0f}% of the limit", f"Openings moved: {now['ratio'] * 100:.0f}% of the limit"]
    bars = [{"stock": b["stock"], "cuts": [[round(c[0]), c[1]] for c in b["cuts"]]}
            for name in ("45x145", "45x95", "45x170", "45x195") for b in cuts.bars.get(name, [])]
    bars.sort(key=lambda b: (-len({m for _, m in b["cuts"]}), -b["stock"]))
    ns = lambda s: s.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" font-family="Segoe UI, sans-serif" ', 1).replace("mm\"", "0\"", 2)
    data = {"prompt": shed.spec["prompt"] or shed.spec["name"], "pairs": checks.pairs, "said": said,
            "final": payload(shed, checks, cuts), "draft": payload(draft[0], draft[1]) if draft else None,
            "bars": bars[:12],
            "sheets": [ns(plans.floor_plan(shed, 200, 130)), ns(plans.roof_plan(shed, 200, 130)),
                       ns(plans.wall_frame(shed, "front", 200, 130))]}
    return (_read("film.html").replace("__ENGINE__", _read("engine.js")).replace("__MP4__", _read("mp4.js"))
            .replace("__DATA__", _json(data)))


# --- browser ----------------------------------------------------------------------------------

def find_browser():
    names = [os.environ.get("SHEDWRIGHT_BROWSER")]
    for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        if root:
            names += [rf"{root}\Google\Chrome\Application\chrome.exe", rf"{root}\Microsoft\Edge\Application\msedge.exe"]
    names += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    names += [shutil.which(n) for n in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge")]
    for name in names:
        if name and Path(name).exists():
            return name
    raise RuntimeError("Images, PDF and video need Chrome or Edge. Set SHEDWRIGHT_BROWSER to its path.")


def _launch(*args):
    home = tempfile.mkdtemp(prefix="shedwright-")
    return home, subprocess.Popen(
        [find_browser(), "--headless=new", f"--user-data-dir={home}", "--no-first-run", "--no-default-browser-check",
         "--disable-extensions", "--mute-audio", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _close(home, proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
    for _ in range(10):
        shutil.rmtree(home, ignore_errors=True)
        if not Path(home).exists():
            break
        time.sleep(0.3)


def pdf(html_path, pdf_path):
    pdf_path = Path(pdf_path).resolve()
    pdf_path.unlink(missing_ok=True)
    home, proc = _launch("--no-pdf-header-footer", f"--print-to-pdf={pdf_path}", Path(html_path).resolve().as_uri())
    try:
        proc.wait(90)
        for _ in range(50):
            if pdf_path.exists() and pdf_path.stat().st_size:
                return pdf_path
            time.sleep(0.2)
        raise RuntimeError("the browser did not write the PDF")
    finally:
        _close(home, proc)


def shoot(page, out, job, timeout=900, log=None):
    """Serve the film page on localhost, let the browser render it, and save what it posts back."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    allowed = {job.get("hero"), job.get("video"), *(f"still-{t:.1f}.png" for t in job.get("stills", []))}
    done, state = threading.Event(), {"error": None, "files": []}

    class Handler(http.server.BaseHTTPRequestHandler):
        def reply(self, body=b"", kind="text/plain"):
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/":
                return self.reply(page.encode("utf-8"), "text/html; charset=utf-8")
            if self.path.startswith("/progress/") and log:
                log(f"  {self.path[10:]}%")
            self.reply()
            if self.path == "/done":
                done.set()

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            name = self.path.rsplit("/", 1)[-1]
            if self.path == "/error":
                state["error"] = body.decode("utf-8", "replace")
                done.set()
            elif name in allowed:
                (out / name).write_bytes(body)
                state["files"].append(out / name)
            self.reply()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/#{urllib.parse.quote(json.dumps(job))}"
    home, proc = _launch("--window-size=1920,1080", "--use-angle=default", "--enable-gpu", url)
    try:
        if not done.wait(timeout if job.get("video") else min(timeout, 90)):
            raise RuntimeError("the browser did not finish rendering")
        if state["error"]:
            raise RuntimeError(state["error"])
        return state["files"]
    finally:
        _close(home, proc)
        server.shutdown()
