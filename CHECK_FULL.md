# Check one complete entry offline

Use this example with an authorized, immutable local entry matching the [full-entry input contract](FULL_ENTRY.md). Keep the dataset and temporary derivatives private and follow the attribution and noncommercial use terms there.

Run from the directory containing `panel.py` in an environment with [the pinned packages](requirements.txt). Replace the example paths with your own. Choose an existing, private, writable scratch folder outside the dataset. If omitted, scratch defaults to the current directory. The check has no download step and needs no browser, editor checkout or account.

```sh
python -B check_full.py --entry inputs/PHerc0139/w035/w035v --scratch private --original-only
python -B check_full.py --entry inputs/PHerc0139/w035/w035v --scratch private
```

Both commands verify the complete pinned file inventory, including stored CT chunks. They visit the entire surface at depth offset zero using 512 × 512 windows, shifting the last window inward at each edge. Every view must match a direct CT decode, the source Style A mask and the original label. The direct reader bypasses the window cache and shares the verified inventory and NumCodecs library with the panel.

- **Original only** checks an unmodified export without calling save.
- **Default** flips the first editable Style A pixel found in window order, reopens the temporary database with a new reader in the same Python process, and checks the edited export. It then restores the original pixel and checks a second full export. The change is a diagnostic, never a proposed annotation. If no pixel is editable, use `--original-only`.

For each export the check reads the source identity and depth from the sidecar and compares all three PNGs at every entry pixel. Classes must match exactly. Ink is 255 only for class 1. Supervision is 255 only for classes 0 and 1. The other binary values must be zero.

Success prints JSON with the unique surface pixel count, verified exports and `source_reverified` after a final inventory check. A failed comparison exits with an error. Each run creates a new temporary subdirectory and removes its database and images on normal exit or a handled error. After a forced interruption, check the private scratch directory for a leftover `ink-check-*` folder.

## Scope

This is a new single-entry example. The [six-entry test](FULL_ENTRY.md#what-we-verified) used a separate protocol. This example covers one surface, one process and at most one edit. It does not repeat the multi-depth trials, independent decoder implementation, fresh-process restart or external mask validation.
