# Choosing a workflow for large annotations

**For unscripted navigation, local windows let you edit at full resolution without preparing CT images first.** If you already know the regions, a reusable crop can be smaller. If you need to inspect an entire plane repeatedly, preparing a full catalog lets the original viewer work directly.

We exercised [Ink Windows at fb678530](https://github.com/NicholasWierenga/vesuvius-ink-windows/tree/fb678530bf59bcbfd7edddfad7b9c68cfb0b3923) and the [original Ink Viewer at e2d88f0d](https://github.com/LimeGS/ink-viewer/tree/e2d88f0d312a1aa3ab8020926ca0302295798395). The companion used **directory inventories** on local files. The [new offline mode](FULL_ENTRY.md) adds a complete file verification at every startup. The byte counts below exclude that new step.

## The exercise

Both entries from the [original comparison](RESULTS.md) were used again, with different locations fixed before the run. Each method knew the target positions. We opened three depths, edited two, crossed an overlapping window, visited a distant area, closed the project, reopened it and reversed the edits. All edits were software tests on existing, supervised Style A cells. There was no attempt to improve the underlying labels.

| Entry | Native grid | Surface changes | Changes at offset +1 | Differences after restoring both depths |
|---|---:|---:|---:|---:|
| PHerc. 306B · w074 retraced | 7,780 × 4,900 | 16 | 8 | 0 |
| PHerc. 139 · w040v | 6,299 × 5,440 | 16 | 8 | 0 |

All four workflows produced the intended edits and preserved the rest of both grids, including the protected classes. Each workflow had eight full-grid checks across two entries, two depths and two states. The resulting 289,554,240 checks per workflow cover 72,388,560 distinct grid positions. The original viewer saves binary pairs. We used the immutable source classes to reconstruct ignored and outside pixels for that comparison. The pair alone cannot distinguish them.

## What each approach needed

| Method | Compressed CT blocks read across both entries | Prepared CT images |
|---|---:|---:|
| Companion, two browser sessions | 43.84 MB | None |
| Script using two planned regions | 21.92 MB once | 2.28 MB |
| Original viewer with full catalog | 1,127.23 MB once | 116.82 MB |
| Full-array script | Reused that catalog | Same files |

MB means one million bytes. These are logical reads from the local source. They exclude browser requests, annotations and exports. One companion session read the same blocks as preparing the crops. The companion read them again after restart. A separate HTTP-only verification added another 21.92 MB. The full catalog prepared three complete CT planes per entry, so the native editor could move anywhere on those planes. The prepared script could reopen the planned regions without reading more source blocks.

All four workflows allowed the scripted operator to proceed without manually transferring edits or reconciling coordinates. We tested stale saves and locked cells on the companion only. Both stale saves were refused. This comparison cannot establish human time savings, more accurate labels or a universal memory advantage. The jobs had different operating system boundaries, preparation costs and restart counts.

## Moving results between tools

- The original viewer's matching local label server accepted the exported masks at both depths on both entries. A fresh server returned all eight PNGs unchanged, with the corresponding pair identifiers.
- The prepared graphical catalog imported both w074 pairs after confirmation about missing grid information. The saved pixels agreed. Saving created new identifiers and provenance.
- The w040v graphical import check stopped at the server readiness check, before the browser opened. Its result remains unknown. Editing that catalog directly did work.
- The companion reopens edits from its own local database. It cannot start a project from a pair edited elsewhere.

For repeatable local checks, see [one-entry verification](CHECK_FULL.md), the [generated example](README.md#quick-start) and the [data credits and conditions](README.md#attribution-and-data-boundaries). The comparison used private local sessions. This repository contains no real images, trial exports or browser recordings.
