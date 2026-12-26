# Offline full-entry mode

Use the entire entry grid at native pixel resolution, jump between distant regions, then save and reopen edits in the same state folder. Exports are complete entry masks for the active depth. Working in a limited window keeps the decoded CT cache bounded. **The first verification of each session reads every required file**, and both full PNGs are decoded. Use immutable local inputs. A preplanned crop remains a smaller option when the work is confined to one region.

## Get started

Set up Python and the editor core using the [quick start](README.md#quick-start). Complete the installation once. The full-entry reader is included. If the dataset is already local, keep the input directory layout below and skip the optional download step.

### Optional input preparation

Use only data you are permitted to use. Review the [source conditions](https://scrollprize.org/data), [dataset card](https://huggingface.co/datasets/vincentl065/herculaneum-ink-labels/blob/f27362f14f7c93902555164d56b6c1e2131c994a/README.md) and attribution below. The offline `panel.py` command reads local files only. The [optional selective launcher](SELECTIVE.md) can request missing blocks when explicitly run with `--remote`.

With an optional [Hugging Face CLI](https://huggingface.co/docs/huggingface_hub/en/guides/cli), this example previews only the selected files for w035v. Run it from the project root with an empty destination. The command contacts Hugging Face to check metadata.

```sh
hf download vincentl065/herculaneum-ink-labels --repo-type dataset --revision f27362f14f7c93902555164d56b6c1e2131c994a --local-dir inputs --include "PHerc0139/w035/w035v/provenance.json" --include "PHerc0139/w035/w035v/labels/style_A.png" --include "PHerc0139/w035/w035v/labels/origin_label.png" --include "PHerc0139/w035/w035v/layers.zarr/*" --dry-run
```

Check the list. At this revision the selected subset contains 95 files totaling 90,058,430 bytes. The CLI can round this to 90.1M. Remove `--dry-run` only if the list matches and you want those files. Keep the CLI cache at the download root, outside the entry. An existing complete copy may have extra styles or a preview. Copy the specified subset into a clean folder without altering the original.

### Open the verified copy

```text
python -B -m unittest -v test_full_source
python -B panel.py --entry "inputs/PHerc0139/w035/w035v" --state "private/session-w035v" --full-revision f27362f14f7c93902555164d56b6c1e2131c994a
```

Open the printed local address. Use a new private state directory outside the dataset and upstream checkout. Reuse that state directory to reopen. The existing editor workflow and its export control remain available. With no `--full-revision`, the earlier three-record and generated-fixture paths remain in effect.

For a repeatable [offline check](CHECK_FULL.md), use the same entry in a disposable state. The checker compares a complete plane with direct decoding and can verify exporting and undoing a single change.

## Input contract

Supply one exact entry directory at [dataset revision f27362f14f7c93902555164d56b6c1e2131c994a](https://huggingface.co/datasets/vincentl065/herculaneum-ink-labels/tree/f27362f14f7c93902555164d56b6c1e2131c994a), preserving its last three path components. Include only `provenance.json`, `labels/style_A.png`, `labels/origin_label.png`, `layers.zarr/.zarray`, `layers.zarr/.zattrs` and **every published CT chunk** under `layers.zarr`. Keep the original bytes, names and line endings. Use ordinary files with no links, ancillary styles, previews, cache files or inventory sidecars inside the entry. Preserve ancillary files in the original dataset.

| Supported entry suffix | Stored CT objects | Stored surface | Source render surface |
|---|---:|---:|---:|
| PHerc0306B/w074_retraced/w074_retraced | 562 | 10 | 20 |
| PHerc0139/w040/w040v | 539 | 11 | 14 |
| PHerc0500P2/ir_500P2front/ir_500P2front | 97 | 11 | 14 |
| PHerc0139/w041/w041 | 255 | 11 | 14 |
| PHerc0500P2/0500P2_20250825181859v/0500P2_20250825181859v | 147 | 11 | 14 |
| PHerc0139/w035/w035v | 90 | 11 | 14 |
| PHerc0139/w039/w039v | 55 | 11 | 14 |
| PHerc0139/w030/w030v | 192 | 11 | 14 |

Each local file contributes its exact dataset-relative path, size, digest algorithm and content identifier to one ordered manifest. The verifier compares a SHA-256 digest of that manifest with a pinned value. Small CT objects under 100,000 bytes at this revision are Git blobs. The rest are LFS objects. The PNGs are LFS regardless of size. The three headers use Git blob IDs. These rules are specific to this release. No upstream directory response is bundled or hashed as raw API text. The reader may supply zero for a missing grid cell only after authenticating the complete set of stored keys and its fill metadata. A failed lookup for an expected file is an error. Never edit, move or replace input files during a session. Close and restart after any change.

## Coordinates, edits and native masks

The entry grid uses zero-based x right, y down. A depth offset c is relative to the stored surface in the table. Add c to the listed surface indices. These are layer and render indices, not raw CT z. Keep published orientation, including the already reversed w074 rows. w074 and both PHerc0500P2 entries have unknown segment offsets. Where a translation exists, it applies to the displayed segment position only. Output masks stay on the original entry grid. Native filenames use the entry basename, even when it differs from the source segment. Both identities are retained. In this labeling format the upstream field `malla_sha256` identifies a dataset path. It cannot establish the identity of a physical mesh or the exact source revision by itself.

The original reference is read-only. Style A is a processed, potentially model-assisted mask. Review the original label alongside CT, edit only Style A ink or background, save and navigate. Reopen before exporting if a revision conflict occurred. Each depth has its own state. An export contains classes, ink, supervision and a metadata sidecar. Ink is 255 at class 1 only. Supervision is 255 at classes 0 and 1. Class 2 (unjudged or ignored) and 255 (outside) both map to unsupervised. Retain the class PNG to preserve the distinction. Original protected classes remain fixed.

## What we verified

A separate, fixed software check used the six added entries. Both earlier large entries passed inventory and reader loading in this mode. Their [previous editing comparison](RESULTS.md) used the original mode with a different startup cost. The six new entries had already appeared in a limited test of two overlapping windows each. These results verify broader coverage of those entries.

| Entry | Surface positions | Stored blocks | Sparse gaps | Surface windows | Changed pixel-depth pairs |
|---|---:|---:|---:|---:|---:|
| `ir_500P2front` | 6,553,600 | 97 | 3 | 25 | 3 |
| `w041` | 15,728,500 | 255 | 0 | 72 | 3 |
| `0500P2_20250825181859v` | 9,120,098 | 147 | 7 | 42 | 3 |
| `w035v` | 5,456,490 | 90 | 0 | 25 | 3 |
| `w039v` | 3,210,240 | 55 | 0 | 18 | 3 |
| `w030v` | 11,194,734 | 192 | 0 | 48 | 3 |

We compared the 230 surface windows with independent dense decoding, including padded edges and all ten authenticated gaps. These windows cover 51,263,662 distinct surface positions, including 48,904,366 outside the earlier window pairs. A separate nonaligned window was checked at all 21 depths. This does not imply complete volume coverage at every depth.

The test flipped two existing labels at the surface and erased one label at the next depth per entry. Each change was an arbitrary test of persistence. Reopening in a new process preserved all 18 changes. All 36 attempts to alter protected values left those values unchanged. The panel also rejected 72 stale or invalid requests. Across twelve full exports the class images, ink masks and supervision masks matched the expected result at all 102,527,324 positions per output type. The upstream pair validator accepted all twelve. This checks the validator separately from the interactive upstream server.

A dense local reader produced the same values. A prepared crop can be a better choice for a small, known region. These tests do not establish improved ink labels, reduced human effort, a speed advantage or independent adoption. The companion resumes its own edits. It cannot import a previously edited native pair into a new session.

### Browser check on the same six entries

We started a private local server and headless Edge twice per entry with separate browser storage. The first session made 18 changes across all six entries. The second used the saved state and exported both edited depths. Each run used the actual editor canvas and controls at 1:1 scale. No scan images accompany this report.

- At 192 checkpoints the three 512 × 512 RGBA buffers matched direct decoding and independently applied display colors. These views sampled 13,273,308 distinct CT positions at offsets −11, −1, 0, +1 and +9. Buffer checks do not measure final screen composition.
- All 24 clicks on protected cells left the labels intact. Each of the 18 edits persisted across a restart. All 12 exports agreed at all 102,527,324 positions per output type, including untouched cells.
- These were scripted checks of the same grid positions as the export exercise. The two comparisons share data and should be counted once. No human annotator took part. The server under test here was the companion.

## Attribution and scope

Vincent Lemonnier / VSkinox and the [original label authors](https://huggingface.co/datasets/vincentl065/herculaneum-ink-labels/blob/f27362f14f7c93902555164d56b6c1e2131c994a/README.md), G. Angelotti et al. and [Vesuvius Challenge CT scans](https://scrollprize.org/data#how-to-cite). The w074 source prize image is credited to Liam Warner and Nicola Bodill. Other sources include an infrared photograph registered to CT, an official tracing and regions corrected by hand. [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) applies to the dataset. Obtain inputs separately for permitted noncommercial use. Retain attribution, notices and a record of edits. Our tests kept real data and derivatives private. For any pre-2025 Diamond Light Source Fragments 1–6 material, also consult the [fragment-specific credits](https://scrollprize.org/data#how-to-cite) for EduceLab, the University of Kentucky and Parsons et al. Input access, publication of text and any prize or commercial use require their own review. No data or operator results are distributed by this module.
