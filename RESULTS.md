# Two full-size edits, from CT window to exported masks

**Four scripted changes were the only differences across 72,388,560 label positions.** Each full-size entry exceeded the pinned local Ink Viewer CT limit. We opened both through a separate local editor that uses the original annotation core. It reads 512 × 512 windows from the original grid. The same correction appears in the next overlapping window without an extraction or merge step.

An operator can also prepare a combined crop and reinsert it correctly. That control tied on CT bytes before reopening and produced an equally accurate final mask. This experiment measured file handling and exactness. It did not measure expert time, better handwriting labels or reading success.

## What the existing software did

The [local source](https://github.com/LimeGS/ink-viewer/blob/e2d88f0d312a1aa3ab8020926ca0302295798395/src/ink_viewer/server/fuente_etiquetas.py#L230-L282) limits the size of an entire CT stack. The [static reader](https://github.com/LimeGS/ink-viewer/blob/e2d88f0d312a1aa3ab8020926ca0302295798395/static/raster-worker.js#L46-L78) also has a chunk limit. We left those limits intact.

- Running the original CLI under Ubuntu 24.04 with WSL2 and Python 3.12.3, both large records returned HTTP 400 on the CT path before it read a chunk. The static code rejected planned grids of 620 and 550 chunks. We tested the pinned code locally. No request was made to a production editing service.
- A supported 512 × 512 positive control, `ec_0_1113394962_1_3` on PHerc. 500 P2, matched at three depths and in its two training masks. The active style contained 7,171 ink pixels and 177,781 background pixels.
- The local viewer can still handle mask pairs. After export, its original server accepted both full-size pairs. A fresh process returned the same PNG bytes and matching pair metadata. That checks persistence. It does not demonstrate native CT navigation at every depth.

## The fixed exercise

The [dataset revision](https://huggingface.co/datasets/vincentl065/herculaneum-ink-labels/blob/f27362f14f7c93902555164d56b6c1e2131c994a/README.md) and two large, non-exam reference entries were fixed before opening their test pixels. Both store 21 planes. Entry coordinates are zero-based X, Y. The original tracing is read-only. Only previously supervised Style A pixels can be changed.

| Entry | Width × height | Stored surface plane | First window A | Neighbor B |
|---|---:|---:|---:|---:|
| PHerc. 306B · `w074_retraced` | 7,780 × 4,900 | 10 | 3,584, 2,048 | 3,840, 2,048 |
| PHerc. 139 · `w040v` | 6,299 × 5,440 | 11 | 2,816, 2,304 | 3,072, 2,304 |

We visited A at the surface, one plane below and one above, then B at the surface and a window at the bottom right. We restarted the local application with an empty CT cache and revisited A. At A and B we flipped the first eligible pixel in the right half in row order. This places the first change inside the overlap and the second outside A. These arbitrary changes are test operations and should never be used as training corrections.

| Outcome | PHerc. 306B | PHerc. 139 |
|---|---:|---:|
| CT positions requested across six visits | 1,572,864 | 1,572,864 |
| CT differences from independent decoding | 0 | 0 |
| Full grid positions | 38,122,000 | 34,266,560 |
| Changed as planned | 2 | 2 |
| Unexpected changes, including protected positions | 0 | 0 |
| Ink or supervision mask differences | 0 | 0 |

We checked the two windows against direct source-block decoding, the original raster, an independent full-grid edit and the current training-pair convention. The reference marks do not always coincide with Style A. No local address was inferred from a raw scan. For w074, the already reversed entry rows stay in their published order. The stored surface plane is 10, and upstream range listings may not offer the same offsets. For w040v the supplied segment offset is X 1,490 and Y 586.

## What it cost to read

[Aggregate measurements](measurements.csv) list CT payload and process working set in bytes. The local source files had been acquired and verified before measurement. These numbers describe compressed bytes read by the software. They exclude network acquisition, labels, filesystem caching and HTTP protocol overhead.

| CT payload, MiB | PHerc. 306B | PHerc. 139 |
|---|---:|---:|
| Windows through the fifth visit | 11.03 | 11.76 |
| Preplanned combined crop | 11.03 | 11.76 |
| Windows including cold reopen | 15.21 | 15.85 |
| Streaming three complete planes in one batch | 542.43 | 532.58 |
| Supplemental sweep of all windows and depths | 570.18 | 558.72 |

Manual, separately edited crops did not see one another’s edits until reinsertion. A manually planned union of the two nearby windows did. Both alternatives could produce correct full-size training masks. A hypothetical full-stack allocation also fit on the test machine. The practical benefit here is navigating among arbitrary regions of a large grid while the edits remain in one coordinate system.

On Windows, the original loopback test’s process peak through export, including its client but excluding the browser and independent validator, was 142.8 and 134.2 MiB. Preparing and merging a combined crop peaked at 297.9 and 272.0 MiB in the tested scripts. Whole-stack controls reached 843.2 and 762.3 MiB. The approaches performed different work. These are single observations with no claim about universal memory use or speed.

In a separate full traversal, all 303 trace-index positions across the two records and all 21 depths matched a block-based reference, covering 1,520,159,760 distinct CT positions. Overlap at clipped edges caused **more** payload reads than a single sequential scan. Prefer a sequential pass for whole-volume work.

## Reproduce the local comparison

Install the dependencies as in the [setup guide](README.md). The following checks use already authorized, immutable local entries. Run them in the project directory, replacing `LOCAL` with the path to the pinned dataset root. Choose new state paths outside that root. The metadata commands request only the named directory listings.

```sh
python -B prepare_sources.py --metadata w074_retraced
python -B check_windows.py --entry LOCAL/PHerc0306B/w074_retraced/w074_retraced --state work/check-306
python -B prepare_sources.py --metadata w040v
python -B check_windows.py --entry LOCAL/PHerc0139/w040/w040v --state work/check-139
```

[check_windows.py](check_windows.py) repeats the six visits through the Python interface, verifies CT samples against independently assembled blocks and compares all three exported rasters with a dense reference. It skips the timing harness and the separate native server. The [generated practice case](README.md#quick-start) also works with `--entry practice/PHercDemo/Fibers/PracticeInk`. Use a fresh `--state` path for testing. A test state contains deliberately incorrect marks.

## Reliability and limits

The original two-record run preceded a fix for overlapping export requests from separate editor processes. The revised code checked the existing private edits again and reproduced the same three decoded rasters on each record. A separate test interleaved two processes. An export carrying the old revision failed before writing files. The release was also exercised from fresh states on both entries. That initial browser exercise used generated data. A [separate workflow comparison](WORKFLOWS.md) exercised both real entries in the browser.

The tool preserves all four classes. The two binary outputs alone cannot distinguish an ignored location from one outside the sheet. A stale tab cannot silently publish a later revision. If a load fails, verify the active entry and depth before continuing. Save important work before switching tabs, replacing inputs or shutting down. Keep the four-class output and immutable source.

See [credits and conditions](README.md#attribution-and-data-boundaries). No actual marks, CT images, predictions, edited datasets or claims of adoption accompany this report.
