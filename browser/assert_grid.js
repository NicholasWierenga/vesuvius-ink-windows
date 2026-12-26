// Read-only oracle for the generated fixture and actual rendered canvases.
// No production imports. Input coordinates are half-open and in source pixels.
({x, y, c, edits, full}) => {
  const w = 512, h = 512;
  const pixels = id => {
    const node = document.getElementById(id);
    if (!node || node.width !== w || node.height !== h)
      throw new Error(id + " has wrong dimensions: " + [node?.width, node?.height]);
    return node.getContext("2d").getImageData(0, 0, w, h).data;
  };
  const ct = full && pixels("ct"), origin = full && pixels("origin"), mask = pixels("mask");
  const changes = new Map(edits.map(([u,v,label]) => [v*4097+u,label]));
  const mismatches = {ct:0, mask:0, origin:0}, first = {};
  function mismatch(channel, u, v, expected, actual) {
    mismatches[channel]++;
    if (!first[channel]) first[channel] = {u, v, expected, actual};
  }
  const originPalette = {0:255,1:60,2:25,255:0}; // 0/1 swapped on the origin fixture
  for (let j=0; j<h; j++) for (let i=0; i<w; i++) {
    const u = x+i, v = y+j, q = 4*(w*j+i), a = u%256, b = v%256;
    const base = (u<7 || v<7 || u>=4090 || v>=3904 || (208<=a && a<224)) ? 255 :
        (128<=a && a<208) ? 2 : (64<=a && a<128) || (100<=b && b<106) ? 1 : 0;
    const label = (c === 0 ? changes.get(v*4097+u) : undefined) ?? base;
    const ink = mask[q+3] < 128 ? 2 : mask[q+1] > mask[q] ? 1 : 0;
    if (ink !== (label === 255 ? 2 : label)) mismatch("mask",u,v,label,ink);
    if (!full) continue;
    const gray = (u + 3*v + 17*(10+c) + 11*Math.floor(u/256) + 13*Math.floor(v/256)) % 256;
    if (ct[q] !== gray || ct[q+1] !== gray || ct[q+2] !== gray || ct[q+3] !== 255)
      mismatch("ct",u,v,gray,Array.from(ct.slice(q,q+4)));
    const ref = originPalette[base];
    if (origin[q] !== ref || origin[q+1] !== ref || origin[q+2] !== ref || origin[q+3] !== 255)
      mismatch("origin",u,v,ref,Array.from(origin.slice(q,q+4)));
  }
  return {mismatches,first};
}
