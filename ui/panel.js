/* Private window adapter. The native mask canvas, class decoder, modes, history
   and grayscale encoder come from the pinned Ink Viewer etiquetar.js asset. */
(async function () {
  "use strict";
  const by=id=>document.getElementById(id);
  const state=(s,t)=>{ document.body.dataset.state=s; by("status").textContent=t;
    by("recover").hidden=s!=="conflict"; };
  const config=await (await fetch("/config")).json();
  const [w,h]=config.wh, n=w*h, fmt=v=>v.toLocaleString("en-US");
  const labels={0:"background",1:"ink",2:"ignore",255:"outside"};
  const maxX=config.width-w, maxY=config.height-h;
  const clamp=(n,max)=>Math.max(0,Math.min(n,max));
  let block=false,unsaved=false,conflict=false,stroke=null,view=null,rev,base,orig,scan;
  const coordinates=["x","y","c"];
  const matchesView=()=>!!view && coordinates.every(k=>{
    const value=String(by(k).value).trim();
    return value!=="" && Number(value)===view[k];
  });
  const canEdit=()=>matchesView() && !block && !conflict && !stroke;
  window.annotationImageReady=canEdit;
  canonicalMaskModePromise=Promise.resolve(true); // Never restore the legacy, crop-local browser draft.
  autoguardar=()=>{unsaved=true;state("dirty","Unsaved changes · moving saves");};
  const encoded=v=>new URLSearchParams(v).toString();
  const api=async (url,body)=>{
    const headers={"X-Panel":config.token};
    if(body!==undefined) headers["X-Revision"]=rev;
    const r=await fetch(url,{method:body===undefined?"GET":"POST",headers,body});
    if(!r.ok){
      if(r.status===409) conflict=true;
      throw new Error((await r.json()).error||"Local request failed");
    }
    return r;
  };
  const controls=()=>{for(const id of coordinates) by(id).value=view[id];};
  function requireLoaded(){
    if(!view)throw new Error("No window loaded. Press Go to retry.");
    if(!matchesView())throw new Error("Coordinates changed. Restored the loaded view. Press Go after entering new coordinates.");
  }
  for(const k of coordinates) by(k).oninput=()=>{
    if(!view||block||conflict)return;
    if(!matchesView())state(unsaved?"dirty":"pending","Press Go to load these coordinates. The current canvas has not moved.");
    else state(unsaved?"dirty":"ready",unsaved?"Unsaved changes":"Ready · original grid");
  };
  const writePlane=(id,a,palette)=>{
    const ctx=by(id).getContext("2d",{willReadFrequently:true});
    const im=ctx.createImageData(w,h);
    for(let i=0;i<n;i++){
      const g=palette?palette[a[i]]:a[i];
      im.data[4*i]=im.data[4*i+1]=im.data[4*i+2]=g;
      im.data[4*i+3]=255;
    }
    ctx.putImageData(im,0,0);
  };
  function drawMask(a){
    const gray=mctx.createImageData(w,h);
    for(let i=0;i<n;i++){
      const v=a[i]===1?255:a[i]===0?0:128;
      gray.data[4*i]=gray.data[4*i+1]=gray.data[4*i+2]=v;
      gray.data[4*i+3]=255;
    }
    const out=decodificarPixelesMascara(gray);
    mctx.putImageData(new ImageData(out.data,w,h),0,0);
  }
  const save=async ()=>{
    if(!view)throw new Error("No window loaded. Press Go to retry.");
    if(!unsaved) return "No unsaved changes";
    const pixels=grisCanvas().getContext("2d").getImageData(0,0,w,h).data;
    const classes=base.slice();
    for(let i=0;i<n;i++) if(base[i]<2)
      classes[i]=pixels[4*i]===255?1:pixels[4*i]===0?0:2;
    const result=await (await api("/save?"+encoded(view),classes)).json();
    if(!result.revision || !Number.isInteger(result.changed))throw new Error("No valid save confirmation");
    rev=result.revision;
    unsaved=false;
    return "Saved · "+fmt(result.changed)+" pixels changed";
  };
  function highlight(){
    for(const b of by("map").children){
      const x=+b.dataset.x,y=+b.dataset.y;
      b.classList.toggle("here",x<view.x+w && x+512>view.x && y<view.y+h && y+512>view.y);
    }
  }
  const load=async(x,y,c)=>{
    const next={x,y,c}, layer=config.surface+c;
    const r=await api("/window?"+encoded(next));
    const a=new Uint8Array(await r.arrayBuffer());
    if(a.length!==4*n || !r.headers.get("X-Revision"))throw new Error("Incomplete window");
    const backup=conflict&&unsaved ? mctx.getImageData(0,0,w,h) : null;
    try{
      await iniciarMascara({nombre:config.entry+"|"+encoded(next),w,h,um_px:config.pitch},by("mask"));
      scan=a.subarray(0,n);base=a.subarray(n,2*n);orig=a.subarray(2*n,3*n);
      writePlane("ct",scan); writePlane("origin",orig,{0:60,1:255,2:25,255:0});
      drawMask(a.subarray(3*n));
    }catch(error){
      // A rendering failure must never leave an old revision on a blank editable mask.
      if(!conflict){view=null;rev=null;}
      if(backup)mctx.putImageData(backup,0,0);
      throw error;
    }
    rev=r.headers.get("X-Revision");view=next;controls();highlight();
    by("pixel").textContent="Move over the CT"; by("cross").hidden=true;
    by("layer").textContent="Layer "+layer+" / 20"+(config.layerStart==null?"":"   ·   Render "+(config.layerStart+layer));
    by("markCount").textContent=fmt(orig.reduce((s,v)=>s+Number(v===1),0))+" original ink pixels";
    by("region").textContent="Entry  ["+x+", "+(x+w)+") × ["+y+", "+(y+h)+")  ·  c "+c;
    return "Ready · original grid";
  };
  const action=async(fn,recovering=false)=>{
    if(block||stroke||(conflict&&!recovering)) return;
    for(const k of coordinates)by(k).disabled=true;
    block=true; state("loading","Working locally…");
    try{state("ready",await fn());}
    catch(e){if(view)controls();state(conflict?"conflict":"error",e.message+(unsaved?" · unsaved edits retained":""));}
    finally{block=false;for(const k of coordinates)by(k).disabled=false;}
  };
  const move=(x,y,c)=>action(async()=>{
    if(view&&unsaved)await save();
    return load(x,y,c);
  });
  const shift=(dx,dy,dc)=>{if(view)move(clamp(view.x+dx,maxX),clamp(view.y+dy,maxY),
                   clamp(config.surface+view.c+dc,20)-config.surface);};
  by("nav").onsubmit=e=>{e.preventDefault();move(...["x","y","c"].map(k=>by(k).valueAsNumber));};
  for(const [id,args] of Object.entries({left:[-256,0,0],right:[256,0,0],up:[0,-256,0],
      down:[0,256,0],prev:[0,0,-1],next:[0,0,1]})) by(id).onclick=()=>shift(...args);
  by("surf").onclick=()=>{if(view)move(view.x,view.y,0);};
  by("save").onclick=()=>action(async()=>{requireLoaded();return save();});
  by("recover").onclick=()=>{
    if(!conflict||block||!view||!confirm("Discard this tab’s unsaved edits and load the saved version?"))return;
    return action(async()=>{
      // Do not clear the draft guard or allow writes until a complete reload succeeds.
      const message=await load(view.x,view.y,view.c);
      conflict=false;
      unsaved=false;
      return message;
    },true);
  };
  by("export").onclick=()=>action(async()=>{
    requireLoaded();
    await save();
    const out=await (await api("/export?"+encoded(view),new Uint8Array())).json();
    return "Saved to "+out.directory;
  });
  window.addEventListener("beforeunload",e=>{if(unsaved){e.preventDefault();e.returnValue=true;}});
  by("show").onchange=()=>by("mask").classList.toggle("clear",!by("show").checked);
  setModo("tinta");

  const canvas=by("mask");
  function point(e){
    const r=canvas.getBoundingClientRect();
    return [Math.floor((e.clientX-r.left)*w/r.width),Math.floor((e.clientY-r.top)*h/r.height)];
  }
  function inspect(x,y){
    if(!canEdit()||x<0||y<0||x>=w||y>=h)return;
    const i=y*w+x, u=view.x+x,v=view.y+y,pos=config.position;
    const px=mctx.getImageData(x,y,1,1).data;
    const edited=base[i]===255?255:px[3]<128?2:px[1]>px[0]?1:0;
    by("pixel").textContent=[
      "x "+u+"   y "+v+"   CT "+scan[i],
      pos?"Segment "+(pos[1]+u)+", "+(pos[0]+v):"Segment offset unknown",
      "Original "+(orig[i]===2?"unjudged":labels[orig[i]]),"Style A "+labels[base[i]]+(base[i]>1?" · locked":""),
      "Current "+labels[edited]].join("\n");
    const cross=by("cross");
    cross.style.left=(x+.5)+"px"; cross.style.top=(y+.5)+"px";cross.hidden=false;
  }
  function stamp(x,y){
    const s=stroke;
    const r=s.r;
    mctx.fillStyle="rgb("+(s.mode==="tinta"?COLOR.tinta:COLOR.no).join(",")+")";
    for(let j=Math.max(0,y-r);j<=Math.min(h-1,y+r);j++)
      for(let i=Math.max(0,x-r);i<=Math.min(w-1,x+r);i++){
        if((i-x)**2+(j-y)**2>r*r || base[j*w+i]>=2)continue;
        if(s.mode==="borrar")mctx.clearRect(i,j,1,1);
        else mctx.fillRect(i,j,1,1);
        marcarBBox(i+.5,j+.5,.5);
      }
  }
  canvas.onpointerdown=e=>{
    if(e.button!==0||!canEdit()||stroke||!by("show").checked)return;
    const [x,y]=point(e);
    canvas.setPointerCapture(e.pointerId);
    stroke={id:e.pointerId,x,y,mode:modo,r:(Number(by("size").value)-1)/2};
    prepararUndo();bbox=null;stamp(x,y);inspect(x,y);
  };
  canvas.onpointermove=e=>{
    const [x,y]=point(e),s=stroke;
    if(s && s.id===e.pointerId){
      // Discrete brush centres only. No antialiasing, resampling or label blending.
      const steps=Math.max(Math.abs(x-s.x),Math.abs(y-s.y));
      for(let j=1;j<=steps;j++) stamp(Math.round(s.x+(x-s.x)*j/steps),Math.round(s.y+(y-s.y)*j/steps));
      s.x=x;s.y=y;
    }
    inspect(x,y);
  };
  canvas.onpointerleave=()=>{by("cross").hidden=true;};
  canvas.onpointerup=canvas.onlostpointercapture=canvas.onpointercancel=e=>{
    if(!stroke||stroke.id!==e.pointerId)return;
    stroke=null;
    if(bbox){redoS=[];guardarUndo();autoguardar();}
    else{previo=null;state(unsaved?"dirty":"ready","Locked · original style A ignore or outside");}
  };
  document.addEventListener("keydown",e=>{
    if(e.target.matches("input,select")||stroke)return;
    const id=e.ctrlKey||e.metaKey?{s:"save",z:e.shiftKey?"redo":"undo",y:"redo"}[e.key.toLowerCase()]:
      {ArrowLeft:"left",ArrowRight:"right",ArrowUp:"up",ArrowDown:"down","[":"prev","]":"next"}[e.key];
    if(id){e.preventDefault();by(id).click();}
  });
  by("record").textContent=config.entry;
  by("shape").textContent=config.path.split("/")[0]+"   ·   "+fmt(config.width)+" × "+fmt(config.height)+
    "   ·   "+(config.pitch?config.pitch+" µm   ·   ":"")+"1:1";
  by("credit").textContent=config.credit;
  by("x").max=maxX;by("y").max=maxY;by("c").min=-config.surface;by("c").max=20-config.surface;
  const values=await (await api("/marks")).json();
  const peak=Math.max(1,...values.flat()),map=by("map");
  map.style.gridTemplateColumns="repeat("+values[0].length+", 1fr)";
  values.forEach((row,j)=>row.forEach((count,i)=>{
    const b=document.createElement("button");
    b.className="d"+Math.ceil(5*Math.sqrt(count/peak));
    b.dataset.x=i*512;b.dataset.y=j*512;
    b.title="x "+i*512+", y "+j*512+" · "+fmt(count)+" original ink pixels";
    b.setAttribute("aria-label",b.title);
    b.onclick=()=>move(Math.min(maxX,i*512),Math.min(maxY,j*512),view?.c??0);
    map.appendChild(b);
  }));
  for(const [i,k] of ["x","y"].entries()) by(k).value=config.start[i];
  by("c").value=0;
  await move(...config.start,0);
})().catch(e=>{document.body.dataset.state="error";document.getElementById("status").textContent=e.message;});
