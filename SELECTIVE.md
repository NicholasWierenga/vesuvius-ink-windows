# Selective access to large ink grids

Use [the local editor](README.md) with complete label files and just the CT blocks for windows you visit. The editor validates the blocks when it opens them. This is a separate command. It does not change how `panel.py` opens complete sources or practice data.

**Choose the access mode before starting.** In remote mode a server can see your network address, timing, selected entry and approximate viewing regions. Both label images are retrieved in full. Edits, state files and exports stay on your computer. If the dataset or your research setting requires offline access, use a verified local copy instead.

## Try a missing window offline

[Practice without a dataset](offline_practice/README.md) using a generated mineral pattern and a simulated inventory. The exercise uses this editor’s navigation, drawing, save and restart behavior. There is no network connection to a dataset, real annotation or authenticated sparse fill in the exercise.

![Generated exercise with six available blocks and a window suggestion.](figures/generated-cache.png)

## Setup

Use the [offline setup](README.md#offline-setup) if the packages and pinned editor are already available. The [online quick start](README.md#quick-start) requests dependencies and editor source over the network. The same pinned dependencies suffice. From the project root run these commands to inspect accepted IDs and check the selective reader with generated data and a loopback server.

```sh
python -B selective_panel.py --help
python -B -m unittest test_selective_catalog test_selective_cache test_selective_source test_selective_panel test_selective_coverage test_selective_transport
```

Use one empty or existing dedicated cache per entry. Keep the cache and state in two separate folders under an existing private parent **outside the project and dataset**. Use absolute local paths without links, aliases, junctions or `..`. Never nest one folder in the other. Use one writer at a time. Choose local storage outside cloud-sync folders. Example commands show Windows paths. On Linux substitute your own absolute local paths.

**WSL storage.** Keep the project, test temporary directory, cache and edit state on Linux storage such as your home directory in WSL. The selective cache needs a filesystem that can rename a file without replacing an existing destination. A WSL Windows mount under `/mnt/c` rejected that operation in testing. Native Windows and the WSL Linux filesystem worked. Keep any partly written files intact and choose a new empty folder on supported storage.

## Start with cached data

```sh
python -B selective_panel.py --entry PHerc0139/w035/w035v --cache "D:/private/cache-w035v" --state "D:/private/edits-w035v" --cached
```

This mode makes no upstream requests. It expects an existing selective cache with the manifest, headers, labels and any stored blocks required for the current view. An unopened region may be unavailable. Use the same edit folder to resume work. The command does not import arbitrary masks edited by another program.

## Check CT coverage before moving

Add `--coverage` to either selective command. Keep `--cached` for offline work. In `--remote` mode, opening or moving can still request data. Looking at a hint makes no requests.

Focus a **Trace index** cell with **Tab** or **Shift+Tab**, or point to it. Brightness still shows original ink density. The symbol estimates the window you would open. At a clipped edge, check the jump coordinates in the description. **Enter** opens that window. Arrow controls move immediately. Point to an arrow to preview its destination from the loaded window.

- **● Appears local** means all required stored objects were listed locally or loaded successfully in this tab.
- **− Missing** gives the number of additional CT objects and their compressed payload bytes, excluding protocol overhead.
- **○ Sparse fill** means the authenticated catalog has no stored CT objects in this window. Mixed windows list their sparse blocks separately.

Edit **X** or **Y** to preview **Go**. Moving by one pixel can cross a 256-pixel boundary. All depths share the same blocks. If the request fails, the last failed coordinates remain visible until a successful load, even if the fields return to the previous view.

**Find a nearby cached view.** If every index jump looks unavailable, enter a valid target X and Y. The panel estimates the closest window origin with no missing blocks and at least one locally listed CT block. It can find positions between map jumps. Choose **Set XY** to stage those coordinates, check the depth, then **Go** to load. Wait for any current request to finish first. The estimate and **Set XY** make no requests and never load a region on their own. **Go** can save pending edits and can fetch blocks if remote access is enabled.

Distance is measured between the requested and suggested top-left pixel coordinates. Ties favor fewer sparse blocks and then more local blocks, followed by lower Y and X. A window made entirely of sparse fill is excluded from suggestions. **Check that the proposed window actually covers your target.** A nearest view can be far away and share no pixels with it. Write down the intended coordinates before replacing them. If the region you need is unavailable, keep the previous edits and arrange an authorized refill separately. A local file can still be damaged. A failed load keeps a separate message with the attempted coordinates. An unresolved save conflict prevents movement. Review your unsaved changes first. Recovery asks before discarding them.

These hints expose approximate local coverage to the local panel. They use the opening file list and successful loads, without checking file contents. Partial failures, other tabs and local changes can make them stale. Normal checks still apply. A damaged file can appear local and fail when used.

## Fetch missing data if authorized

Read the [data conditions and credits](FULL_ENTRY.md#attribution-and-scope) first. Only the [eight listed entries](FULL_ENTRY.md#input-contract) at the specified revision are accepted. For permitted online use change `--cached` to `--remote`. You can start with a new cache or continue one for the same entry.

In remote mode the launcher makes unauthenticated HTTPS requests to `huggingface.co` and can follow verified LFS redirects to `us.aws.cdn.hf.co`. It does not use your account token, authentication cookies or a custom endpoint. With an empty cache it requests three catalog pages, verifies the pinned inventory and loads provenance, the Zarr headers and both complete label PNGs. Opening the browser requests the initial window. Moving can retrieve additional whole blocks of 21 × 256 × 256 values. Keep enough space for the regions you intend to visit.

## Navigate, save and recover

Open the printed loopback address in a private browser window. Choose a trace-index cell or enter zero-based X, Y and a depth offset from the stored surface, then press **Go**. Edit Style A ink or background. The original label and source classes 2 and 255 stay protected. Moving saves first. **Export full grid** writes classes, ink, supervision and metadata for the current depth under the state's `exports/`. Keep the class PNG and SQLite state. Save before closing and stop the server with Ctrl+C.

**Check the loaded region after each move.** Trace brightness measures original ink. The separate symbols with `--coverage` estimate which CT blocks are local. A successful, verified read is the check that matters. When a move fails, the previous window may remain editable and the coordinate fields return to its location. Enter the intended target again before retrying. Pressing **Go** alone can reload the old region. A full-grid export can succeed even when some CT blocks have never been retrieved.

**Resume offline.** Record the loaded X, Y and depth, save and wait for confirmation. Stop the server. Reopen the same entry, cache and state using `--cached`. Visit the new address and check for the **Offline cache · local edits** banner. Each new page opens at the default view and depth 0. Enter your recorded location and depth, then check the loaded region and saved class before editing.

The launcher verifies cached blocks when it reads them. Only gaps in the authenticated inventory can supply zero fill. In offline mode a missing stored block is unavailable. Choose a known cached area. An incomplete initial window need not prevent a move to another cached area. Changed service headers or redirect formats can prevent remote use.

Open only an unused edit folder or a closed Ink Windows database. If a journal, WAL or shared-memory file remains, keep the entire folder together for recovery. Never remove these files to force a new session. The launcher refuses to initialize an existing empty database or to start in a folder with only prior exports.

If an alias, damaged file or interrupted `.part-*` write blocks opening, stop the panel and preserve the affected folder privately. Check the paths. Use a fresh cache for any separately authorized refill. Never rename a partial file into place or bypass validation.

The project's [MIT license](LICENSE) covers software. Follow the [source conditions and credits](FULL_ENTRY.md#attribution-and-scope) for permitted noncommercial data use under CC BY-NC 4.0. Credit Vincent Lemonnier / VSkinox, the original label authors, G. Angelotti et al. and the Vesuvius Challenge. Retain applicable fragment credits and credit Liam Warner and Nicola Bodill for w074. Preserve notices and a record of edits. Keep data, derivatives and logs private. The software license does not grant access to third-party data.


## How much is retrieved?

[Compare selective access, full copies and planned crops](SELECTIVE_COMPARISON.md) for the measured and modeled cases separately.

With an empty cache, the optional launcher can open a project before you know every region you’ll visit. In a local replay of three regions on each of six entries, it fetched **100.68 MB** of source response bodies. Preparing complete copies took **838.11 MB**. Both counts include directory listings, metadata and both full label images.

A planned selection, a direct block reader and a simulated per-file cache matched the launcher’s byte count. All 12 full-grid exports matched after edits and restart. Offline replay fetched nothing further. The comparison did not measure internet speed or the Hugging Face client. It tested the selective reader before the optional coverage display was added.

A separate live check on w035v opened two overlapping windows and exported the unchanged surface. Response bodies totaled 6.85 MB including redirects. Online requests can reveal which areas you view. Edits stay local.

The six cases replayed a local copy of the source service. We used 103 of the 836 stored CT objects. Reopening without a connection still reads the files on disk. The live check used a single source and an earlier startup check. After adding stricter cache and database checks, we repeated the saved cases offline. Service configuration and redirects can change.
