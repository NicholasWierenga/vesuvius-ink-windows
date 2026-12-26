"""Synthetic-only, finite Playwright acceptance test. Requires Edge, two Python envs."""
import argparse
import contextlib
import datetime as dt
import json
import os
from pathlib import Path
import queue
import re
import socket
import subprocess
import tempfile
import threading
from urllib.parse import urlsplit

from fixture import H, REL, W, hash_tree
from job import group_budget

HERE = Path(__file__).resolve().parent
PANEL = HERE.parent / "panel.py"
SCRIPT = (HERE / "assert_grid.js").read_text(encoding="utf8")
A, B, C = (1792, 1536), (2048, 1536), (W-512,H-512)
edge = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
# Every item is an absolute, zero-based source-coordinate pixel.
P, Q, R, S = (2048,1768,1), (2132,1570,0), (2098,1671,2), (2366,1749,1)


@contextlib.contextmanager
def serve(python, base):
    # The Windows venv redirector can outlive or be terminated separately
    # from its interpreter. Closing stdin stops the server in that interpreter.
    wrapper = """
from panel import Panel, server_for
import sys, threading
with server_for(Panel(*sys.argv[1:])) as srv:
    t = threading.Thread(target=srv.serve_forever)
    t.start()
    print("http://127.0.0.1:%d/" % srv.server_port, flush=True)
    try:
        sys.stdin.readline()
    finally:
        srv.shutdown()
        t.join()
"""
    addr = None
    cmd = [python,"-B","-u","-c",wrapper,str(base/"synthetic"/REL),str(base/"state")]
    with (base/"server.log").open("a",encoding="utf8") as log:
        p = subprocess.Popen(cmd, cwd=HERE.parent, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=log, text=True)
        try:
            incoming = queue.Queue()
            threading.Thread(target=lambda: incoming.put(p.stdout.readline().strip()), daemon=True).start()
            addr = incoming.get(timeout=30)
            assert re.fullmatch(r"http://127\.0\.0\.1:\d+/?", addr), ("unexpected startup",addr)
            yield addr.rstrip("/")
        finally:
            p.stdin.close()
            code = p.wait(timeout=15)
            p.stdout.close()
            assert code == 0, ("Server exit status", code)
            if addr:
                with socket.socket() as probe:
                    probe.settimeout(0.4)
                    assert probe.connect_ex(("127.0.0.1",urlsplit(addr).port)) != 0, "Panel still listening"


class Trial:
    def __init__(self):
        self.result = {"actions": {}, "http": {}, "checks": [], "blocked": 0, "errors": []}
        self.edits, self.phase = [], "open"

    def new_page(self, context, url):
        page = context.new_page()
        page.set_default_timeout(15000)
        page.on("pageerror", lambda err: self.result["errors"].append(str(err)[:150]))
        def allow(route):
            if route.request.url.startswith(url + "/"):
                route.continue_()
            else:
                self.result["blocked"] += 1
                route.abort()
        page.route("**/*", allow)
        # Capture status and entity sizes, never request/response bodies or headers.
        phases = {}
        page.on("request", lambda r: phases.setdefault(r, self.phase))
        def finished(req):
            phase = phases.pop(req)
            size = req.sizes()
            res = req.response()
            response_bytes = int(res.headers["content-length"])
            if response_bytes != size["responseBodySize"]:
                self.result.setdefault("size_discrepancies", []).append(
                    [phase,urlsplit(req.url).path,response_bytes,size["responseBodySize"]])
            record = self.result["http"].setdefault(phase,[])
            record.append([req.method, urlsplit(req.url).path, res.status,
                           size["requestBodySize"], response_bytes])
        page.on("requestfinished", finished)
        page.goto(url+"/", wait_until="domcontentloaded")
        self.state(page,"ready")
        return page

    def stats(self, page, phase):
        # Harness-only requests use Playwright's APIRequestContext so they stay
        # outside the UI transfer and click totals. Never record session tokens.
        url = page.url.rstrip("/")
        client = page.context.request
        config = client.get(url+"/config",max_redirects=0)
        assert config.ok, config.status
        response = client.get(url+"/stats", max_redirects=0, headers={
            "X-Panel": config.json()["token"], "Origin":url, "Referer":url+"/"})
        assert response.ok, response.status
        stats = response.json()
        self.result.setdefault("stats",{})[phase] = {
            key:value for key,value in stats.items() if isinstance(value,int)
        }
        assert stats["cached_bytes"] <= stats["cache_limit"] <= 32*1024*1024
        assert stats["origin_decodes"] == stats["labels_decodes"] == 1
        return stats

    def count(self, item):
        self.result["actions"].setdefault(self.phase,[]).append(item)

    def click(self, page, selector):
        page.locator("#"+selector).click()
        self.count(selector)

    def state(self, page, *states):
        try:
            page.wait_for_function("s => s.includes(document.body.dataset.state)",arg=list(states))
        except Exception as err:
            raise AssertionError((self.phase, states, page.locator("body").get_attribute("data-state"),
                                  page.locator("#status").inner_text())) from err

    def grid(self, page, pos=A, c=0, *, full=True, overrides=None):
        data = dict(x=pos[0], y=pos[1], c=c, full=full,
                    edits=self.edits if overrides is None else overrides)
        check = page.evaluate(SCRIPT, data)
        assert not any(check["mismatches"].values()), (self.phase, data, check)
        self.result["checks"].append([self.phase,*pos,c,"ct+origin+mask" if full else "mask"])

    def submit(self, page, pos, c):
        for sel,value in zip("xyc",[*pos,c]):
            field = page.locator("#"+sel)
            if field.input_value() != str(value):
                self.click(page,sel)
                field.press("Control+a")
                field.press_sequentially(str(value))
                assert field.input_value() == str(value), (sel,field.input_value(),value)
                self.count("keys:"+str(value))
        self.click(page, "go")

    def go(self, page, pos, c):
        self.submit(page,pos,c)
        self.state(page, "ready")
        self.grid(page,pos,c)

    def pixel(self, page, item, pos=A):
        x, y = item[:2]
        canvas = page.locator("#mask")
        canvas.scroll_into_view_if_needed()
        box = canvas.bounding_box()
        dx, dy = x - pos[0], y - pos[1]
        assert box and 0<=dx<512 and 0<=dy<512
        # Pointer through actual CSS layout, no script dispatch or injected edit.
        page.mouse.click(box["x"] + (dx+.5)*box["width"]/512, box["y"] + (dy+.5)*box["height"]/512)
        self.count(f"pixel({x},{y})")

    def mark(self, page, item, pos=A):
        self.pixel(page,item,pos)
        self.state(page, "dirty")
        self.edits.append(item)
        self.grid(page,pos,full=False)

    def session(self, ctx, url):
        p = self.new_page(ctx,url)
        self.grid(p,(0,0))
        self.stats(p,"open")
        self.phase="navigate_a"
        self.go(p,A,0)
        stage = p.locator("#mask").bounding_box()
        assert stage["width"] == stage["height"] == 512
        p.mouse.move(stage["x"]+291.5, stage["y"]+209.5)
        assert p.locator("#credit").inner_text() == "Generated fixture only"
        try:
            p.locator("#cross").wait_for(state="visible", timeout=3000)
        finally:
            p.screenshot(path=HERE/"generated.png",full_page=True)
            self.result["pixel_readout"] = p.locator("#pixel").inner_text()
            print("Pointer check", stage, self.result["pixel_readout"])
        reference = p.locator("#origin").bounding_box()
        assert stage == p.locator("#ct").bounding_box()
        assert stage["y"] == reference["y"] and stage["x"]+512 <= reference["x"]
        cross = p.locator("#cross").bounding_box()
        assert abs(cross["x"]+cross["width"]/2-reference["x"]-291.5) < 0.1
        assert abs(cross["y"]+cross["height"]/2-reference["y"]-209.5) < 0.1
        assert "x 2083 y 1745 CT 230" in " ".join(self.result["pixel_readout"].split())
        assert p.locator("#markCount").inner_text().startswith("96,000")
        self.result["stage"] = stage
        self.result["origin"] = reference
        cold=self.stats(p,"cold_a")
        self.phase="depth"
        for selector, c in (("prev",-1),("surf",0),("next",1)):
            self.click(p,selector)
            self.state(p,"ready")
            self.grid(p,A,c)
        for c in (-10,10,0):
            self.go(p,A,c)
        warm=self.stats(p,"warm_a")
        assert warm["ct_bytes"] == cold["ct_bytes"]
        assert warm["ct_hits"] >= cold["ct_hits"]+24
        self.phase="stale_open"
        old = self.new_page(ctx,url)
        self.go(old,A,0)
        self.phase="protected"
        self.click(p,"mTinta")
        for xy in [(2208,1698),(2263,1672)]:  # labels 2,255
            self.pixel(p,xy)
            self.grid(p,full=False)
        self.phase="edit_a"
        self.mark(p,P)
        self.phase="undo_redo"
        self.click(p,"undo")
        self.grid(p,full=False,overrides=[])
        self.click(p,"redo")
        self.grid(p,full=False)
        self.phase="edit_a"
        self.click(p,"mNo")
        self.mark(p,Q)
        self.click(p,"mBorrar")
        self.mark(p,R)
        self.click(p,"save")
        self.state(p,"ready")
        self.grid(p)
        self.phase="stale_reject"
        self.click(old,"mTinta")
        self.pixel(old,(2057,1632))
        self.state(old,"dirty")
        self.click(old,"save")
        self.state(old,"conflict")
        self.result["stale_status"] = old.locator("#status").inner_text()[:180]
        self.phase="stale_recovery"
        old.once("dialog",lambda dlg: dlg.accept())
        self.click(old,"recover")
        self.state(old,"ready")
        self.grid(old)
        old.close()
        self.phase="edit_b"
        self.click(p,"right")
        self.state(p,"ready")
        self.grid(p,B)
        self.click(p,"mTinta")
        self.mark(p,S,B)
        self.click(p,"left")  # must auto-save B before navigation
        self.state(p,"ready")
        self.grid(p)
        self.stats(p,"return_to_a")
        self.phase="depth_isolation"
        self.go(p,A,1)
        self.go(p,A,0)
        self.phase="far_corner"
        self.go(p,C,0)
        self.stats(p,"far_corner")
        p.close()

    def reopen(self, ctx, url):
        self.phase="cold_reopen"
        p = self.new_page(ctx,url)
        self.go(p,A,0)
        self.click(p,"right")
        self.state(p,"ready")
        self.grid(p,B)
        self.stats(p,"cold_reopen")
        self.phase="export"
        self.click(p,"export")
        self.state(p,"ready")
        self.grid(p,B)
        self.stats(p,"after_export")
        self.phase="missing_chunk"
        self.submit(p,(768,512),0)
        self.state(p,"error")
        self.result["missing_status"] = p.locator("#status").inner_text()[:180]
        assert tuple(int(p.locator("#"+sel).input_value()) for sel in "xyc") == (*B,0)
        self.grid(p,B)
        self.phase="missing_recovery"
        self.go(p,B,0)
        p.close()


def run(python, base, trial):
    from playwright.sync_api import sync_playwright

    fixture_cmd = [python, "-B", str(HERE/"fixture.py"), str(base)]
    original = subprocess.check_output(fixture_cmd,text=True,timeout=35).strip()
    trial.result.update(source_sha256=original, shape=[21,H,W], surface=10, data="generated")
    with sync_playwright() as pw:
        for idx, action in enumerate((trial.session, trial.reopen)):
            with serve(python,base) as url:
                ctx = pw.chromium.launch_persistent_context(
                    user_data_dir=base/f"profile-{idx}", executable_path=str(edge),
                    headless=True, service_workers="block", viewport={"width":1520,"height":1030},
                    accept_downloads=False, args=[
                        "--disable-gpu", "--disable-gpu-compositing", "--disable-gpu-rasterization",
                        "--disable-background-networking", "--disable-sync", "--disable-component-update",
                        "--no-first-run", "--no-pings", "--disable-domain-reliability",
                        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
                    ])
                try:
                    trial.result["user_agent"] = ctx.pages[0].evaluate("navigator.userAgent")
                    action(ctx,url)
                finally:
                    ctx.close()
    assert hash_tree(base/"synthetic") == original, "Input files changed"
    trial.result["source_unchanged"] = True
    trial.result["edits"] = trial.edits
    trial.result["export"] = json.loads(subprocess.check_output(
        [*fixture_cmd,"--check",json.dumps(trial.edits)], text=True,timeout=35))
    http = trial.result["http"]
    actions = trial.result["actions"]
    trial.result["totals"] = {
        phase: {
            "pointer_clicks":sum(not item.startswith("keys:") for item in items),
            "numeric_entries":sum(item.startswith("keys:") for item in items),
            "request_bytes":sum(r[3] for r in http.get(phase, [])),
            "response_bytes":sum(r[4] for r in http.get(phase, []))
        }
        for phase in sorted(actions.keys() | http.keys()) for items in [actions.get(phase,[])]
    }
    assert trial.result["blocked"] == 0 and not trial.result["errors"], trial.result["errors"]
    problems = [(phase,r) for phase in http for r in http[phase] if r[2] >= 400]
    assert [(phase,r[2]) for phase,r in problems] == [("stale_reject",409),("missing_chunk",422)], problems
    trial.result["outcome"] = "passed"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--science", type=Path, required=True)
    parser.add_argument("--budget-mib",type=int,required=True)
    args = parser.parse_args()
    assert __debug__ and os.name=="nt" and edge.is_file() and PANEL.is_file()
    assert args.science.is_file()
    peak = group_budget(args.budget_mib)
    trial = Trial()
    for name in ("OPENBLAS_NUM_THREADS","OMP_NUM_THREADS","MKL_NUM_THREADS","NUMEXPR_NUM_THREADS",
                 "BLOSC_NTHREADS","VECLIB_MAXIMUM_THREADS","PYTHONDONTWRITEBYTECODE","PYTHONNOUSERSITE"):
        os.environ[name] = "1"
    with tempfile.TemporaryDirectory(prefix="generated-", dir=HERE) as folder:
        base = Path(folder)
        os.environ["TMP"] = os.environ["TEMP"] = os.environ["TMPDIR"] = folder
        tempfile.tempdir = folder
        try:
            run(args.science,base,trial)
        except BaseException:
            print("Failed phase:",trial.phase,trial.result["errors"],trial.result["actions"].get(trial.phase))
            if (base/"server.log").exists():
                print((base/"server.log").read_text(encoding="utf8",errors="replace")[-700:])
            print("Peak private committed bytes",peak())
            raise
        trial.result.update(peak_job_commit_bytes=peak(), limit_mib=args.budget_mib,
                            completed_utc=dt.datetime.now(dt.timezone.utc).isoformat())
    (HERE/"result.json").write_text(json.dumps(trial.result,indent=2)+"\n",encoding="utf8")
    print("PASS",trial.result["export"],"peak bytes",trial.result["peak_job_commit_bytes"])


if __name__ == "__main__":
    main()
