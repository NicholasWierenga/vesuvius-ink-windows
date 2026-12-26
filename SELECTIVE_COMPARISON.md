# What selective access changes

Use the [selective editor](SELECTIVE.md) to visit unplanned regions without preparing CT images first. A direct reader can match its transfer cost. A complete local copy needs no downloads and supports offline moves anywhere.

## Six entries served locally

With empty caches, the editor retrieved **100.68 MB** across six entries, compared with **838.11 MB** for complete copies. It used 103 of 836 stored CT blocks. Both totals include listings, metadata and both complete label images. They exclude network overhead, local editor traffic and exports. MB means one million bytes.

A script chose a distant region after opening the first, then a third after restart. The first jump went beyond the initial crop in all six cases. A persistent direct reader, a simulated file cache and a plan given all three locations in advance matched the editor’s total exactly. The local server replay did not test the Hugging Face client.

This version had no coverage hints. All 150 window reads, 18 saved changes and 12 full-grid exports agreed with a separate decoder and record of edits. All 36 attempts to change protected values left them intact. Offline replay added zero source bytes.

## One recorded route and its crop alternatives

The browser checks below reused copies of the same six-block cache on w035v. They are related observations on one entry. On the version without hints, the browser loaded **17 of 20** requested views offline. It refused three deliberate requests beyond the cached area.

We calculated the CT needed for the same 20 requests in order, including repeats across two sessions and four depths. Each compressed block counts once. The last column starts with six cached blocks. All other files are excluded.

| Preparation or reader | Requests covered | Blocks | CT bytes from empty | Extra CT bytes |
|---|---:|---:|---:|---:|
| Fixed six-block crop | 17/20 | 6 | 6,636,581 | 0 |
| Whole grid, earlier three depths | 16/20 | 90 | 89,885,325 | 83,248,744 |
| Whole grid, four requested depths | 20/20 | 90 | 89,885,325 | 83,248,744 |
| One planned rectangle | 20/20 | 12 | 13,002,676 | 6,366,095 |
| Two planned rectangles | 20/20 | 10 | 10,912,121 | 4,275,540 |
| Selective or direct reader with retrieval | 20/20 | 10 | 10,912,121 | 4,275,540 |

Each block spans all 21 depths. Two planned crops avoid two unused corner blocks but require a mapping back to the full grid. A script preparing individual windows as needed also ties the ten-block minimum.

Whole-plane and block-by-block reads using the same codec agreed exactly on all 20 CT windows. Both matched the 17 browser results. Only the local calculations cover the three refusals. The Ink Viewer comparison used in-memory catalog listings without testing its browser, edits or exports. We kept the destinations fixed because a failed move resets the fields. Repeating the same inputs with all moves successful would miss ten targets.

## Coverage and live checks

With and without `--coverage`, a separate offline browser check attempted 41 moves after startup. Both runs loaded eight views and refused 33, including all 25 map jumps. Hints agreed with the outcomes, an inventory lookup and the known cache bounds. Previewing made no extra requests. Arrows move immediately. Changed or damaged files can invalidate a hint.

The coverage test preceded the nearest-window suggestion and the expanded failure notice. Its build lacked the Linux cache diagnostic. The earlier six-entry and 20-target checks used the original module names. An earlier live check populated the six-block cache, opened two overlapping windows and exported without edits. Response bodies totaled **6.85 MB**, including redirects. After tightening cache and database checks we repeated the saved cases offline.

## Finding an available window between jumps

In the six-block cache, 257 window origins had full CT coverage, yet none of the 25 map jumps went there. We tried ten new destinations with a scripted browser using the same offline cache. The coverage-only baseline used the opening position, 256-pixel steps and typed estimates. The comparison added **Set XY** and required an explicit **Go**. Neither script knew the cache bounds. An independent inventory calculation gave the nearest admissible window. Each run included two already available targets.

| Same ten destinations | Typed field entries | Characters typed | Clicks including focus | Exact nearest positions |
|---|---:|---:|---:|---:|
| Search with coverage hints | 40 | 114 | 50 | 10/10 |
| Stage the suggested X and Y | 27 | 71 | 45 | 10/10 |

Both sessions made 18 page requests each, including 11 window loads from startup onward. The suggestion itself issued no request. On the four interior cases both paths used 19 clicks. A simple calculation that clamps the target to the known cached rectangle also found all ten positions. Neither script edited real data. The scripts test these interactions, without measuring human effort. The grading script initially expected disabled buttons to remain visible. The corrected display check used the same recorded run.

**Nearest does not mean overlapping.** For two distant targets the closest available window shared no pixels with the requested region. Check the displayed X, Y and depth before editing.

The nearest-window test used the standalone suggestion change. The final integration also extends the failed-location notice through decoding and drawing, clears stale display information on a failed render and suppresses suggestions during edit conflicts. We checked those failure paths separately on generated fixtures.

Visiting most of the available regions can approach the cost of a full copy. These checks do not compare speed, human effort or label quality. See [data credits and conditions](FULL_ENTRY.md#attribution-and-scope).
