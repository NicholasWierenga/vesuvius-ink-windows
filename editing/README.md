# Original-grid annotations

The SQLite file belongs in a dedicated writable local directory outside the source dataset. The dataset reader supplies immutable original labels for every operation. The store never writes the source, makes HTTP requests, starts a server or pushes annotations.

## Integration

Use Python 3.10+ and NumPy. The tests also use Pillow. From the project root, run the generated-only checks with `python -B -m unittest -v editing.test_edits`. An additional compatibility test runs when the separate Ink Viewer checkout exists at `upstream/ink-viewer`.

```python
from editing.edits import EditStore, StaleEdit

# Derive these from the actual selected source on the server.
identity = dict(revision=dataset_commit, path=entry_path, entry=entry_name,
                style=style, label_sha256=label_digest,
                surface=reader.surface, depth=reader.depth)
store = EditStore(db_path, identity, reader.width, reader.height)
original = reader.labels(x, y, w, h)
classes, revision = store.read(c, x, y, original)
# The UI edits its own copy. Return that copy and the opened revision.
result = store.save(c, x, y, original, edited_classes, revision)
revision = result["revision"]
```

Use the original entry grid. Integer (x, y) starts at the top-left, with x increasing rightward and y downward. An array pixel at [j, i] is (x + i, y + j) on CT layer surface + c. Keep the complete source metadata, including any pre-existing orientation or segment offsets. These coordinates describe the supplied entry. They cannot establish a position in a CT scan.

Each window must be a two-dimensional uint8 array of at most 1,048,576 pixels. Check the CT offset, selected entry, dimensions and user permissions in the adapter. Read the original labels again when saving. Obtain the immutable source identity on the server and include the actual source revision, dataset path, style, original label digest and depth coordinates. A reused identity for changed labels or flipped grids invalidates the result.

The native binary API is `ink, supervision, revision = store.read_pair(c, x, y, original)` and `store.save_pair(c, x, y, original, ink, supervision, revision)`. Both masks contain only 0 and 255. The caller must supply both masks. Each save returns a fresh revision, the count of changed pixels, the count of protected pixels the request attempted to modify and the per-depth generation.

| Original label | Ink | Supervision | Editable |
| --- | --- | --- | --- |
| 0, reviewed background | 0 | 255 | Yes |
| 1, ink | 255 | 255 | Yes |
| 2, ignored | 0 | 0 | No |
| 255, outside papyrus | 0 | 0 | No |

Erasing original 0/1 removes supervision by storing class 2. These pixels can be repainted because their original class remains 0/1. New class 255 is rejected. Reopen after a protected attempt so the displayed mask reflects the accepted values. The native pair alone collapses ignore and outside. The original source or the four-class export preserves the difference.

## What a save guarantees

One transaction covers all intersecting 128 × 128 tiles. Only pixels inside the requested half-open rectangle can change. Unmodified pixels use a sentinel. Reverting the last change in a tile removes its row. Reopening merges the retained corrections over the same original input. Checksums detect damaged stored tile payloads. Revisions bind the supplied window to its origin, size, source, depth, original label bytes and generation. Any intervening change at the same source and depth invalidates the revision, even in a disjoint window. On `StaleEdit`, preserve unsaved work separately and reload before attempting a manual merge. Never silently retry a stale snapshot. The store keeps the current corrections. Keep separate backups for long-term history.

## Export and verification

`store.export(c, reader.labels, new_directory, metadata, window=(x, y, w, h), revision=revision)` returns relative filenames for the four-class PNG, two native binary PNGs and the matching run JSON. Pass the full-grid metadata for that entry and depth from Ink Viewer, including the native mesh identity, source directory, dataset path, dataset revision, source credits, usage conditions and relevant provenance. The pair uses the original orientation, a unique pair ID unless supplied, and matching embedded run metadata. Do not feed the four-class PNG to a binary-mask importer. Keep the exports local and subject to the source terms.

The interactive method checks the loaded revision inside the same read transaction as all tile reads, before creating the destination. On a stale view, reload and explicitly retry. A later concurrent commit cannot enter this snapshot. Omitting both optional arguments asks for the latest saved state without tying it to an open window. Reserve this form for noninteractive use.

The method reads a single database snapshot in full-width strips of at most 1,048,576 pixels. It writes only to a new output directory, with the JSON sidecar last. Treat an incomplete set as interrupted and retry into a fresh location. Mask bounds are 64 Mi pixels and 64 MiB per PNG. Exporting holds a read transaction and may delay concurrent saves. A fully unsupervised pair can be preserved locally, but the native server rejects a save without supervised pixels.

The tests use synthesized labels and independent dense-grid comparisons. They check exact overlap, protected classes, off-window invariance, clean reopening, rollback, stale windows, corner pixels, malformed masks, multi-strip PNG round trips and source isolation. On Windows the upstream HTTP server imports Unix-only fcntl, so the compatibility test runs the three pure validation functions unchanged from the local source checkout. This tests the native data format. It does not establish a browser or server workflow, handwriting quality or the correctness of a particular human mark.
