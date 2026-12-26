"""Loopback companion to Ink Viewer's e2d88f0 annotation core."""
import argparse, csv, gzip, hashlib, json, os, secrets, sqlite3, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from uuid import uuid4
for key in ("BLOSC_NTHREADS","OPENBLAS_NUM_THREADS","OMP_NUM_THREADS","MKL_NUM_THREADS"):
    os.environ[key]="1"
import numpy as np
from viewport.reader import Viewport
from editing.edits import EditStore, StaleEdit

ROOT = Path(__file__).resolve().parent
REV = "f27362f14f7c93902555164d56b6c1e2131c994a"
CORE = ROOT / "upstream/ink-viewer/src/ink_viewer/web/js/etiquetar.js"
CORE_HASH = "268b1557cc6ef80a87b6ded892d57d170fab967605a19a65e8cf45f78d5590cd"
RECORDS = {
    "PHerc0306B/w074_retraced/w074_retraced": (0,"983d101cdc48f67af58571e4e4bb60a70f2d31dd07997c185f509e7472c2bde4",3584,2048),
    "PHerc0139/w040/w040v": (1,"ab003a7ab3c3bf76b0a269a56c4ac13915851fe084f86af06c8c47a91ad8fb06",2816,2304),
    "PHerc0500P2/20250919184431-0500P2-wrap04_0919/ec_0_1113394962_1_3": (2,"c0e05293fed5f2a55849e18aac36f5044c6779876e74489e07729111747f7463",0,0),
}
CREDIT = ("Vincent Lemonnier / VSkinox and original label authors, Herculaneum ink labels. "
          "G. Angelotti et al., Vesuvius Challenge – CT Scans of Herculaneum Papyri. "
          "CC BY-NC 4.0. https://creativecommons.org/licenses/by-nc/4.0/ "
          "https://huggingface.co/datasets/vincentl065/herculaneum-ink-labels/tree/" + REV)

def sha(b):
    return hashlib.sha256(b).hexdigest()


class VerifiedViewport(Viewport):
    """Validate each payload at the point of use, including on cold reopen."""
    def __init__(self, root, inventory):
        self.reference = inventory
        super().__init__(root, stored=None if not inventory else
                         {k.split('/')[-1] for k in inventory if k.startswith('layers.zarr/0.')})

    def _read(self, path, limit):
        data = super()._read(path, limit)
        if self.reference:
            rel = path.relative_to(self._root).as_posix()
            item = self.reference.get(rel)
            if not item or item["size"] != len(data):
                raise ValueError("Unexpected file or size in pinned source")
            if "lfs" in item:
                ok = sha(data) == item["lfs"]["oid"]
            else:
                ok = hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()==item["oid"]
            if not ok:
                raise ValueError("Pinned file did not verify")
        return data



class Panel:
    def __init__(self, entry, state, *, full_revision=None):
        full = None
        if full_revision is not None:
            from full_source import load_local
            if full_revision != REV:
                raise ValueError("Expected the pinned ink-labels revision")
            full = load_local(entry, full_revision)
        root = Path(entry).resolve(strict=True)
        self.state = Path(state).resolve()
        if self.state.is_relative_to(root.parents[2]) or self.state.is_relative_to(ROOT/"upstream"):
            raise ValueError("Keep the edit folder separate from the dataset and checkout")
        path = "/".join(root.parts[-3:])
        sample, segment, name = path.split("/")
        self.credit = "Generated fixture only"
        self.start = [0, 0]
        index = {}
        if full is not None:
            index, self.start, extra_credit = full
            self.credit = CREDIT + extra_credit
        elif path in RECORDS:
            i, expected, x, y = RECORDS[path]
            self.start = [x, y]
            raw = (ROOT/f"evidence/files{i}.json").read_bytes()
            if sha(raw) != expected:
                raise ValueError("Pinned inventory mismatch")
            index = {r["path"].removeprefix(path+"/"):r for r in json.loads(raw)}
            self.credit = CREDIT
            if i == 0:
                self.credit += " Source prize image by Liam Warner & Nicola Bodill. Published rows already reversed."
        else:
            with (root.parents[2]/"entries.csv").open(encoding="utf-8-sig",newline="") as stream:
                if not any(r["path"] == path and r["family"] == "synthetic" and
                           r["sonar_exam"].lower()=="false" for r in csv.DictReader(stream)):
                    raise ValueError("Only pinned records and generated non-exam fixtures are supported")
        v = self.v = VerifiedViewport(root,index)
        self.box = min(512,v.width), min(512,v.height)
        self.position = None
        if index:
            prov = json.loads(v._read(root/"provenance.json",1<<20))
            if prov["sonar_exam_region"] is not False or prov["size_hw"] != [v.height,v.width]:
                raise ValueError("Record eligibility or shape mismatch")
            self.position = prov["position_in_segment_yxhw"]
        v.labels(0,0,1,1)
        v.origin(0,0,1,1)
        ident = {"revision":REV if index else "synthetic", "path":path, "style":"A",
                 "entry":name,"surface":v.surface, "depth":v.depth, "source_layers_start":v.layer_start,
                 "segment_yxhw":self.position,
                 "labels_sha256":index["labels/style_A.png"]["lfs"]["oid"] if index else
                 sha(v._read(root/"labels/style_A.png",64<<20))}
        self.state.mkdir(parents=True, exist_ok=True)
        self.store = EditStore(self.state/"edits.sqlite3",ident,v.width,v.height)
        self.info = dict(lamina=name,segmento=name,base=f"{sample}/segments/{name}",rollo=sample,
                         scroll=sample,cara="unknown",run_id="inklabels_"+name,
                         directorio_fuente=f"{sample}/segments/{name}/ink-detection",
                         malla_sha256=sha(("ink-labels:"+path).encode()),
                         orientacion=dict(correccion=[0,0,0],clase="SIN_CORRECCION"),
                         origen="ink-labels dataset style A",dataset_path=path,
                         source_grid=ident,attribution=self.credit,um_per_px=v.um_per_px)
        if full is not None:
            # Native segmento is the entry basename. Keep its source separately.
            self.info.update(source_segment=segment, um_por_px=v.um_per_px)
        self.density = None

    def config(self):
        v = self.v
        return dict(width=v.width,height=v.height,wh=self.box,entry=self.info["lamina"],
                    path=self.info["dataset_path"],surface=v.surface,layerStart=v.layer_start,
                    position=self.position,credit=self.credit,start=self.start,pitch=v.um_per_px)

    def marks(self):
        """Each cell is an exact count, never a resized CT or resampled label."""
        if self.density is None:
            v = self.v
            self.density = [[int((v.origin(x,y,min(512,v.width-x),min(512,v.height-y))==1).sum())
                             for x in range(0,v.width,512)] for y in range(0,v.height,512)]
        return self.density

    def check(self,x,y,c):
        w,h = self.box
        if any(type(a) is not int for a in (x,y,c)) or not (
            0<=x<=self.v.width-w and 0<=y<=self.v.height-h and 0<=self.v.surface+c<21):
            raise ValueError("Unreachable entry coordinate or depth")
        return x,y,w,h

    def window(self,x,y,c):
        rect = self.check(x,y,c)
        v = self.v
        ct = v.ct(c,*rect)
        base = v.labels(*rect)
        origin = v.origin(*rect)
        current, rev = self.store.read(c,x,y,base)
        return rev, b"".join(a.tobytes() for a in (ct,base,origin,current))

    def save(self,x,y,c,rev,data):
        rect = self.check(x,y,c)
        base = self.v.labels(*rect)
        classes = np.frombuffer(data,np.uint8).reshape(base.shape)
        return self.store.save(c,x,y,base,classes,rev)

    def export(self,x,y,c,rev):
        rect = self.check(x,y,c)
        folder = self.state/"exports"/(self.info["lamina"]+f"_c{c:+03d}_"+uuid4().hex[:12])
        files = self.store.export(c,self.v.labels,folder,dict(self.info,
            layer=self.v.surface+c,render_layer=None if self.v.layer_start is None else
            self.v.layer_start+self.v.surface+c),window=rect,revision=rev)
        return dict(directory="exports/"+folder.name,files=files)


def server_for(panel):
    lock = threading.Lock()
    token = secrets.token_hex(20)
    core = CORE.read_bytes()
    if sha(core)!=CORE_HASH:
        raise ValueError("The Ink Viewer annotation core differs from e2d88f0")
    assets = {"/":("text/html; charset=utf-8",(ROOT/"ui/index.html").read_bytes()),
              "/panel.js":("text/javascript; charset=utf-8",(ROOT/"ui/panel.js").read_bytes()),
              "/panel.css":("text/css; charset=utf-8",(ROOT/"ui/panel.css").read_bytes()),
              "/etiquetar.js":("text/javascript; charset=utf-8",core),
              "/bootstrap.js":("text/javascript; charset=utf-8",b'window.ROLLO_CORTO="InkWindow";')}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def reply(self,data,kind="application/json",code=200,**headers):
            if not isinstance(data,bytes):
                data=json.dumps(data,ensure_ascii=True).encode()
            self.send_response(code)
            self.send_header("Content-Type",kind)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Security-Policy","default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
            self.send_header("X-Content-Type-Options","nosniff")
            for k,val in headers.items():
                self.send_header(k.replace("_","-"),str(val))
            self.end_headers()
            self.wfile.write(data)

        def dispatch(self):
            host=f"127.0.0.1:{self.server.server_port}"
            if self.headers.get("Host")!=host or self.headers.get("Origin","http://"+host)!="http://"+host:
                return self.reply({"error":"Local access only"},code=403)
            parsed=urlsplit(self.path)
            path=parsed.path
            post=self.command=="POST"
            if not post and path in assets:
                kind,data=assets[path]
                return self.reply(data,kind)
            if not post and path=="/config":
                return self.reply(dict(panel.config(),token=token))
            if self.headers.get("X-Panel")!=token:
                return self.reply({"error":"Reopen this local panel"},code=403)
            if not post and path=="/stats":
                return self.reply(panel.v.stats())
            if not post and path=="/marks":
                return self.reply(panel.marks())
            q=parse_qs(parsed.query,max_num_fields=4,strict_parsing=True)
            if set(q)!={"x","y","c"} or any(len(val)!=1 for val in q.values()):
                raise ValueError("Expected x, y and c")
            coords=[int(q[k][0]) for k in ("x","y","c")]
            if not post and path=="/window":
                rev,data=panel.window(*coords)
                return self.reply(gzip.compress(data,compresslevel=3,mtime=0),"application/octet-stream",
                                  X_Revision=rev,Content_Encoding="gzip")
            if post:
                rev=self.headers.get("X-Revision")
                length=int(self.headers.get("Content-Length","-1"))
                if path=="/save" and length==panel.box[0]*panel.box[1]:
                    return self.reply(panel.save(*coords,rev,self.rfile.read(length)))
                if path=="/export" and length==0:
                    return self.reply(panel.export(*coords,rev))
            return self.reply({"error":"Unexpected operation or size"},code=400)

        def do_GET(self):
            try:
                with lock:
                    self.dispatch()
            except StaleEdit as e:
                self.reply({"error":str(e)},code=409)
            except FileNotFoundError:
                self.reply({"error":"A required source file is missing. No fill was substituted."},code=422)
            except (ValueError,RuntimeError,sqlite3.Error,OSError) as e:
                self.reply({"error":str(e) if isinstance(e,ValueError) else "Read or save failed. Inspect the local source and state."},code=422)
        do_POST=do_GET
    return ThreadingHTTPServer(("127.0.0.1",0),Handler)


def main():
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("--entry",type=Path,required=True)
    args.add_argument("--state",type=Path,required=True)
    args.add_argument("--full-revision", choices=[REV],
                      help="Verify a complete local reference entry offline before opening")
    opts=args.parse_args()
    with server_for(Panel(opts.entry,opts.state,full_revision=opts.full_revision)) as s:
        print(f"http://127.0.0.1:{s.server_port}/",flush=True)
        try:
            s.serve_forever()
        except KeyboardInterrupt:
            pass
if __name__=="__main__":
    main()
