"""Generate a fictional, layered mineral field for a mask-editing exercise.

Coordinates are zero-based (x, y). Raster indices are [y, x]. The artificial
depth stack is illustrative. It carries no physical calibration or text.
All arrays are synthesized locally using NumPy and fixed random seeds.
"""
import numpy as np

PATTERN_VERSION = 1
WIDTH, HEIGHT, DEPTH, TILE, SURFACE = 2048, 1536, 21, 256, 10
TARGET = (896, 512)
TARGET_RADIUS_SQUARED = 90  # 19 pixels across, 293 pixels total
LOCKED = (1056, 403)  # Outside (255), in the dark inclusion
LOCKED_IGNORE = (840, 454)  # Ignore (2), above the main seam

# Interpolated value noise. The tables extend far beyond the field of view.
_LATTICE = np.random.Generator(np.random.PCG64(682719)).uniform(
    -1, 1, (512, 512)).astype(np.float32)
_LATTICE.flags.writeable = False


def _noise(x, y, k):
    """A globally addressed smooth scalar field, independent of block order."""
    i, j = np.floor(x).astype(np.int32), np.floor(y).astype(np.int32)
    t = x - i.astype(np.float32)
    s = y - j.astype(np.float32)
    t = t*t*(3-2*t)
    s = s*s*(3-2*s)
    i, j = (i+81*k)&511, (j+133*k)&511
    a = _LATTICE[j,i]
    b = _LATTICE[j,(i+1)&511]
    c = _LATTICE[(j+1)&511,i]
    d = _LATTICE[(j+1)&511,(i+1)&511]
    return (a+t*(b-a))*(1-s)+(c+t*(d-c))*s


def _sqr(a):
    return a*a


def _belt(v, span):
    return np.exp(-_sqr(v/span))


def _geometry(row, col):
    y, x = np.indices((TILE,TILE), dtype=np.float32)
    x += col*TILE-TARGET[0]
    y += row*TILE-TARGET[1]
    r2 = x*x + y*y
    tuck = 1-np.exp(-r2/2600)
    # Rotate then buckle the strata, with distinct deformation scales.
    t = .913*x-.408*y
    n = .408*x+.913*y
    field = _noise(t/105,n/100,1)
    warp = _noise(t/53,n/58,2)
    ripple = _noise(t/20,n/15,3)
    dust = _noise(t/5,n/6,4)
    u = t + (27*warp + 14*np.sin(n/59) + 3*ripple)*tuck
    v = n + 32*np.sin(t/107) + 26*(np.cos(t/72)-1) + 4*np.sin(t/23)
    v += (29*field + 12*warp + 3.4*ripple + .9*dust)*tuck

    # Main band with two uneven tapering branches. We keep a broad section
    # near the training target and let the band thin to a vein at the sides.
    width = 11+12*_belt(t,71)+3.5*np.sin(u/32)+(3.3*ripple+1.5*dust)*tuck
    d = np.abs(v)-width
    branch = .5+.5*np.tanh((u-68)/53)
    fork = branch*(79+24*np.sin(u/72)+12*warp)
    d = np.minimum(d, np.abs(v-fork) - (2+5*branch+1.8*ripple))
    back = .5-.5*np.tanh((u+113)/62)
    d = np.minimum(d, np.abs(v+back*(81+16*field+21*np.sin(u/45))) - (1+5*back+dust))
    # Distant seams differ in spacing and width.
    d = np.minimum(d, np.abs(v+176+29*np.sin(u/102)+12*field) - (2.9+1.2*warp))
    d = np.minimum(d, np.abs(v-199-40*np.sin(u/147)-13*warp) - (4+2*ripple))
    # Satellite veins outside the main formation.
    phase = v+19*np.sin(u/88+v/75)+16*field
    outer = np.abs((phase+118)%236-118)
    d = np.minimum(d, np.maximum(outer-6-4*warp,295-np.abs(v)))
    # Eroded edge of a small dark geode and outer edges of the sheet.
    hole = np.hypot((x-160)*.85,(y+109)*1.18)-15+1.5*dust+3*ripple
    border = np.minimum(HEIGHT/2-np.abs(y+TARGET[1]-HEIGHT/2),
                        WIDTH/2-np.abs(x+TARGET[0]-WIDTH/2))
    edge = np.minimum(hole, border-17+7*warp+2*dust)
    return r2, u, v, d, edge, field, warp, ripple, dust


def _masks(g):
    r2, _, _, d, edge, _, warp, _, dust = g
    origin = np.full(d.shape,2,dtype=np.uint8)
    origin[d<8+2*warp+1.6*dust]=0
    origin[d<=0]=1
    origin[edge<=0]=255
    working = origin.copy()
    working[r2 <= TARGET_RADIUS_SQUARED] = 0
    return working, origin


def planes():
    """Return (working, reference) as uint8 arrays of shape (1536, 2048).

    Background is 0, the highlighted mineral is 1, ignored areas are 2 and
    outside is 255. The only difference is the practice disk at TARGET.
    """
    working = np.empty((HEIGHT, WIDTH), np.uint8)
    reference = np.empty_like(working)
    for j in range(HEIGHT//TILE):
        for i in range(WIDTH//TILE):
            area = np.s_[j*TILE:(j+1)*TILE, i*TILE:(i+1)*TILE]
            working[area], reference[area] = _masks(_geometry(j, i))
    return working, reference


def block(row, col):
    """Return a contiguous uint8 (21, 256, 256) stack in z, y, x order.

    Rows run from 0 to 5 and columns from 0 to 7. Layer 10 is the surface.
    """
    if not (isinstance(row, (int, np.integer)) and isinstance(col, (int, np.integer))):
        raise TypeError("Block row and column must be integers")
    row, col = int(row), int(col)
    if not (0 <= row < HEIGHT // TILE and 0 <= col < WIDTH // TILE):
        raise IndexError("Block outside the practice field")
    g = _geometry(row, col)
    _, u, v, d, edge, field, warp, ripple, dust = g
    # Finer laminations roll and fan out beside the dark inclusions.
    track = v+7.3*_noise(u/71,v/27,6)+2.4*_noise(u/21,v/15,7)
    track += .82*_noise(u/12,v/5,8)+.35*dust
    inner = _noise(u/38,track/1.55,9)
    ridges = _noise(u/68,track/5.2,10)
    fibre = _noise(u/13,track/.81,11)
    chalk = _noise(u/6+field,v/4,12)
    phase = track/3.1+1.4*ridges+.55*inner
    well = _belt(d-6,7)
    rim = _belt(d,1.8)
    mineral = np.clip(.5-d/8,0,1)
    tones = 99+31*field+23*warp+12*ripple+7*dust+7*chalk
    tones += 24*ridges+17*inner+8*fibre
    tones += 28*_belt(edge-5,2.1)-27*_belt(edge-10,4.2)
    center = .95*field+.55*warp+.4*ripple
    out = np.empty((DEPTH, TILE, TILE), np.uint8)
    rng = np.random.Generator(np.random.PCG64(18531 + row*101 + col*7))
    for z in range(DEPTH):
        q = z - SURFACE - center
        k = phase + q*.31
        light=tones+12*np.sin(k)+7*np.cos(k*2.3)+18*np.sin(.36*k+.6*ripple)
        light += (81*mineral+45*rim-46*well)*_belt(q,3.1)
        light += 15*np.sin(track/19+q*.53)*_belt(q+4,4)
        light += 12*np.cos(u/14+v/19-q*.52)*_belt(q-5,3.3)
        light += 6*rng.standard_normal(d.shape,dtype=np.float32)
        out[z] = np.where(edge <= 0, 0, np.clip(light, 2, 254)).astype(np.uint8)
    return out
