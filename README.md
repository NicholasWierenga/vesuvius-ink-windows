# Edit large ink masks in local windows

Review the CT and original label side by side. Edit the style A mask at full pixel resolution, move to a neighboring area, and reopen the same corrected labels in either window. A trace index counts original ink pixels in each 512 × 512 cell. Clicking a cell takes you there. At the edges the viewport shifts inward to keep its full dimensions.

This local companion page uses the original [Ink Viewer annotation core](https://github.com/LimeGS/ink-viewer/blob/e2d88f0d312a1aa3ab8020926ca0302295798395/src/ink_viewer/web/js/etiquetar.js) for mask setup, class decoding, mode controls, undo, redo and grayscale export. It adds integer brush stamps, local CT windows and persistent full-grid edits. It leaves the upstream gallery, server and safety limits unchanged. No GPU, account, model or public listener is needed.

**[Eight large entries can open offline](FULL_ENTRY.md), or [fetch blocks on demand](SELECTIVE.md).** Add [`--coverage`](SELECTIVE.md#check-ct-coverage-before-moving) to the selective command for an estimate of the blocks needed before you move. The companion also supports the original small control. A saved correction can be resumed in the same local state. Importing earlier work from another editor is outside this workflow.

**Both original test entries opened at native resolution.** The unmodified local viewer declined these CT stacks on its direct label route. Its graphical editor worked with three prepared planes per entry. Four controlled edits were the only changes across 72,388,560 positions in the two full label grids. A planned manual crop could reach the same result. Here overlapping views share one editable grid, so a correction appears in the next window without a crop export or reimport. [Four workflows compared](WORKFLOWS.md) · [Original comparison](RESULTS.md) · [Full-entry checks](FULL_ENTRY.md#what-we-verified)

![Generated practice grid shown in Edge with editable labels, their original reference and a map for choosing an area](figures/generated-workspace.png)

*Generated exercise. The pattern contains no scan data or writing. This is an independent companion, with no endorsement from the original authors.*

## Quick start

In a fresh Python 3.12 environment, run these commands in this directory.

```sh
python -m pip install -r requirements.txt
python -B prepare_sources.py --fetch-editor
python -B generate_example.py practice
python -B panel.py --entry practice/PHercDemo/Fibers/PracticeInk --state practice-edits
```

The setup command requests just the pinned Ink Viewer editing module and its MIT license from GitHub. It checks both digests before installation. The generated exercise needs roughly 50 MiB on disk. For offline installation use the alternative below. The editor runs on this computer at the printed loopback address.

1. In the left pane find X 312, Y 252 at depth 0. Compare the small break in the green curve with the continuous white mark on the right.
2. Choose **Ink**, keep the brush at 1 px, and click the center of that break. Move right by one window. The same entry position now lies 56 pixels from the left edge.
3. Save, close the tab and stop the server with Ctrl+C. Repeat just the final command to reopen the edited grid. **Export full grid** writes the original-size class map, ink mask, supervision mask and accompanying metadata in a new subdirectory of `practice-edits/exports`.

Use a different state folder for each dataset and revision, including regenerated examples. Keep the four-class output or immutable original source. The two binary masks alone lose the distinction between ignored and outside pixels.

## Try the partial-cache exercise

After preparing the editor, run this command in the project root.

```sh
python -B offline_practice/launch.py --workspace my-practice
```

Open the printed address. In this generated example, all the map shortcuts need missing blocks. [Follow the practice guide](offline_practice/README.md) to find a window with **Set XY**, try a missing region, save a correction and check it after a restart. You can practice without acquiring any data. On WSL, use Linux storage for the project, temporary files and workspace.

## Offline setup

Use an existing Python 3.12 environment with the packages in [requirements.txt](requirements.txt). Tests used CPython 3.12.16. Setup and runtime assume a local writable project copy and an immutable dataset. The CLI writes only to explicitly selected locations. Use `-B` to disable Python bytecode files.

Obtain [Ink Viewer at e2d88f0d](https://github.com/LimeGS/ink-viewer/tree/e2d88f0d312a1aa3ab8020926ca0302295798395) separately with original LF line endings. Use a source archive or a checkout without automatic CRLF conversion. Supply the folder containing the upstream LICENSE and src directory.

```text
python -B prepare_sources.py --viewer PATH_TO_CHECKOUT
```

This offline command checks the bytes of the upstream JavaScript and MIT license before copying them under `upstream/ink-viewer/`. An existing checkout at that exact project location can be used directly. The Windows panel has no dependency on the upstream POSIX server. No upstream code, data or working inventories accompany the source package.

## Open a local entry

```text
python -B panel.py --entry DATASET/SCROLL/SEGMENT/ENTRY --state WORK/edits
```

Supply the entry directory that contains the Zarr array. Put the state folder outside the dataset root. Open the printed 127.0.0.1 URL in a private browser window. Save before closing. Ctrl+C stops the local server. Reuse the same entry and state folder to continue. Keep the original files, local edits, screenshots and exports private.

- X and Y are zero-based entry columns and rows. Go uses the upper-left pixel. Arrow buttons move by 256 pixels. The trace index uses counts, never a resampled CT image.
- Depth is an offset from the stored surface. The readout also gives the stored layer and source render layer when recorded. A render coordinate alone cannot establish raw scan XYZ. The original orientation is preserved.
- Green marks ink. Red marks reviewed background. Ignore and outside remain locked. Erase changes a supervised pixel to ignore. You can repaint a pixel you erased. The original label is a read-only reference. It can differ from style A.
- Edits are separate by source identity, style and depth. Moving saves changes first. Undo and redo cover the active window. A stale save stops with a conflict. Preserve any edits you still need before discarding that tab's changes. There is no automatic merge or history after a reload.
- **Export full grid** writes a new subfolder under the state folder's `exports/`. It contains an 8-bit four-class PNG, two binary PNGs with matching embedded run metadata, and a run JSON. Keep the source and `edits.sqlite3` together as your editable project. The exported pair alone cannot distinguish unjudged from outside.

| Source class | Meaning | Ink PNG | Supervision PNG |
|---|---|---:|---:|
| 0 | reviewed background | 0 | 255 |
| 1 | ink | 255 | 255 |
| 2 | ignore | 0 | 0 |
| 255 | outside | 0 | 0 |

Press Go after editing a coordinate. Save and Export refuse unsubmitted coordinates and restore the loaded values. A failed conflict reload keeps the stale draft locked and offers another retry. If the initial read fails, use Go to retry. A successful save remains committed even if the following export fails. The full grid comes from a single checked snapshot. A later commit enters a future export. Ignore incomplete folders.

Exact canvas checks were performed on desktop Edge. Avoid configurations that deliberately alter canvas pixel readback.

Use the matching `*_inklabels.png` and `*_supervision_mask.png` for Ink Viewer's explicit PNG pair import on the same full grid and depth. Do not open the four-class PNG as a tri-state mask. The upstream server can save and return the pair even when the upstream CT route refuses the stack. The companion does not post edits to another process. Ink Viewer can refuse a save if no supervised pixels remain. The tested mask round trip checks the entry grid and recorded depth tag. It does not guarantee that upstream CT navigation offers every depth, especially for `w074_retraced`. See [storage semantics](editing/README.md).

## Supported sources

Generated fixtures require a row in `DATASET/entries.csv` with `path=SCROLL/SEGMENT/ENTRY`, `family=synthetic` and `sonar_exam=False`. Supply co-registered grayscale 8-bit PNGs under `labels/style_A.png` and `labels/origin_label.png`. The Zarr v2 directory `layers.zarr/` holds 21 C-order uint8 planes with full-depth blocks, raw or Blosc-compressed, and `surface_layer_in_this_array` in .zattrs. Use 256 × 256 spatial chunks and a grid at least 512 pixels across each axis. A missing synthetic file is an error. Do not mark real data synthetic.

### On-demand and cached access

If you do not have a complete local copy, the [optional selective launcher](SELECTIVE.md) can retrieve verified blocks as you move across any of the eight large grids. It requires an explicit `--remote` or `--cached` choice. Online requests may reveal which areas you view. The original editor and the practice example remain local.

### Eight full local entries

For complete local records, [open a verified entry offline](FULL_ENTRY.md). This mode accepts eight large reference entries from a single pinned revision. It reads every required file when the panel starts, then accesses individual windows. It includes both large entries from the original exercise and six more. Use a separate state folder for each source and editing mode.

```text
python -B panel.py --entry inputs/PHerc0139/w035/w035v --state private/session-w035v --full-revision f27362f14f7c93902555164d56b6c1e2131c994a
```

### Three entries with a directory inventory

Without `--full-revision`, the real-source adapter accepts the original three non-exam reference entries in [the public catalog](https://huggingface.co/datasets/vincentl065/herculaneum-ink-labels/blob/f27362f14f7c93902555164d56b6c1e2131c994a/entries.csv). Use only a separate, authorized local copy at that revision. Review the [dataset card](https://huggingface.co/datasets/vincentl065/herculaneum-ink-labels/blob/f27362f14f7c93902555164d56b6c1e2131c994a/README.md) and [source conditions](https://scrollprize.org/data) first. Keep the original layout including provenance.json. The default `panel.py` command uses local inputs only. For a permitted local copy, request one record's public directory metadata explicitly.

```text
python -B prepare_sources.py --metadata w074_retraced
```

The other recognized entry names are `w040v` and `ec_0_1113394962_1_3`. This optional command contacts Hugging Face for the three public directory listings of the specified record. It stores only a verified inventory under `evidence/`. Changes in serialized upstream metadata can invalidate the pin. The panel checks payloads at read time. It uses fill only for storage keys known absent in the verified inventory. Never bypass a mismatch. Generated fixtures skip this step.

The CT cache is limited to 32 MiB of decoded blocks. Each request checks the decoded CT budget and preserves the native grid. The two grayscale label PNGs require complete decodes, bounded to 64 Mi pixels each. One process serves one entry. Broad surveys can favor a single whole-plane pass. A preplanned combined crop also preserves nearby overlap at a similar CT read cost. Windows are most useful for jumping among traced regions without extracting catalogs and merging them back.

## Generated checks

```sh
python -B -m unittest -v viewport.test_reader editing.test_edits editing.test_export_snapshot
python -B -m unittest -v test_full_source
```

The first command in the lightweight setup passes 22 tests and skips one optional integration test. All 23 ran with a complete, trusted, unmodified LF checkout at `upstream/ink-viewer/`. The optional check pins the upstream validator module before calling its three pure validation functions. The first command does not start Ink Viewer. The second command tests the full-entry file checks on generated data. Some platforms skip the link tests if creating links is unavailable.

The separate regression fixture in [browser/fixture.py](browser/fixture.py) deliberately omits a chunk. The failure is supposed to appear in the UI. Use [generate_example.py](generate_example.py) for normal practice.

The optional browser test is Windows-specific. It needs Edge in its standard installation location, Playwright for Python, and an interpreter with the panel dependencies. Use a disposable source copy. Run `python -B browser/run.py --science ABSOLUTE_PYTHON_EXE --budget-mib 1536`. It starts temporary loopback servers, runs the generated fixture only, and writes a synthetic screenshot and report under browser. It binds the test process group to logical processor 1. Never substitute a real entry in the browser harness.

## Attribution and data boundaries

The external Ink Viewer dependency is by Leonel Wainer and Paulo Sergio Camillo, copyright 2026, [MIT license](https://github.com/LimeGS/ink-viewer/blob/e2d88f0d312a1aa3ab8020926ca0302295798395/LICENSE). Retain the notice with any copy of their code. No font is bundled.

Herculaneum ink labels are credited to Vincent Lemonnier / VSkinox and the original label authors. The w074 retracing derives from the [PHerc. 306B prize image](https://github.com/SirProdigle/pherc0306b-first-letters#licence-credits-and-citation) by Liam Warner and Nicola Bodill. Credit G. Angelotti et al., *Vesuvius Challenge – CT Scans of Herculaneum Papyri*, Vesuvius Challenge. Follow [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/), the published [citation guide](https://scrollprize.org/data#how-to-cite), and any applicable [disclosure restrictions](https://scrollprize.org/faq). Edits are local adaptations. No redistribution rights for third-party material are granted by this source package.

Original software and synthetic fixtures are available under the [MIT license](LICENSE). Developed and tested with OpenAI Codex. Neither upstream code nor reference data are distributed here. Do not upload source material, personal edits, screenshots of real data or private logs.
