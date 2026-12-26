# Find a local window and save an edit

Use the editor on a generated mineral pattern. You’ll find a patch that is available offline, mark the center of a small round gap and check the mark after a restart. **Set XY** fills in coordinates. **Go** loads the window.

The labels here describe an invented pattern. The editor uses its usual words *Ink* and *Background* for the two editable classes. No scan, real annotation, account or internet connection is needed to practice.

![The requested location needs three blocks. Set XY offers a position inside the generated cache.](../figures/generated-cache.png)

The picture shows a draft. The canvas still shows the opening window until you press **Go**. The three missing blocks are simulated. This exercise uses six generated blocks with no compression. The byte estimate in the standard editor is the raw block size here. It is not a download.

## Start

Use the project's Python 3.12 environment with the [pinned packages](../requirements.txt) and the separately supplied Ink Viewer core and notice. If the editor has not been prepared, see [Offline setup](../README.md#offline-setup). Keep the original LF line endings. Practice never fetches dependencies. On WSL use the Linux filesystem for the checkout, temporary files and practice workspace. Use one instance per workspace and choose a private, trusted folder.

Open a terminal in the project root, the folder containing `offline_practice`. Choose a **new** local folder for the first run. The example creates `my-practice` there.

```sh
python offline_practice/launch.py --workspace my-practice
```

Open the printed `127.0.0.1` address in a browser and leave the terminal running. Look for **Agate-Practice**, **Offline cache** and **Ready**. The first window starts at X 512, Y 256 and depth 0. Use a desktop pointer for the pixel exercise. A narrow browser keeps each image at full resolution, so you may need to scroll sideways within the work area and down to the readout.

## Find the local window

1. Type **640** in X and **384** in Y. Leave Depth at **0**. Pause before pressing Go. The estimate should report **3 missing CT objects**. A second line suggests an available window close to the one you requested.
2. Click **Set XY**. Check that the fields now show **X 640, Y 256**. The picture stays in place until you click **Go**.
3. Click **Go**. Check the loaded region at the bottom of the page for `[640, 1152) × [256, 768)` and `c 0`. The left and top endpoints are included. The right and bottom endpoints are excluded.
4. Try the **↓** button once. This deliberately asks for a missing window at **Y 512**. The editor reports the failure and keeps the previous picture. The fields return to **X 640, Y 256**. Go would now reload those restored coordinates. Check the loaded region again before editing.

## Mark the center

1. Keep **Overlay** checked. Under **CT & style A**, select **Ink** and a **7 px** brush.
2. Find the little round background island at the fork of the highlighted band in the left image. Move the pointer to its center. Under **Entry pixel**, look for **x 896, y 512**. These are pointer coordinates. Leave the window fields at 640 and 256.
3. Confirm **Original ink**, **Style A background** and **Current background**. Click once without dragging. Move the pointer away and back to the center. **Current ink** should now appear. The two starting labels stay unchanged. The smaller brush leaves a ring around the mark.
4. If you missed the spot, use **Undo** and try again before moving. Click **Save** and wait for confirmation. One centered click changes 29 pixels. The earlier failed-position reminder may stay visible until the next successful load.

## Reopen and check

Close the tab and press **Ctrl+C** in the terminal. Keep the workspace. From the same project root, run the same command again.

```sh
python offline_practice/launch.py --workspace my-practice
```

Open the newly printed address. The view resets to its starting position. Enter **X 640**, leave **Y 256** and **Depth 0**, then press **Go**. Hover over **x 896, y 512**. **Current ink** confirms your saved mark survived the restart. Close the tab and stop the server with **Ctrl+C** when finished.

## What to remember

- The trace index shows original label density. Every map jump in this exercise requires a missing block, even though the cache has 257 usable window origins.
- With the bounds known, you can skip the suggestion. Any integer X from 512 through 768 with Y fixed at 256 fits. The target pixel is already visible in the starting window. On a larger grid the closest available window might have no overlap with your requested area.
- Only this generated project belongs in the practice workspace. It contains six uncompressed, full-depth blocks, two generated label planes and an edit database. The missing byte estimate uses the stored size of the uncompressed blocks. Keep the directory intact and use the same software environment when reopening. A change to a generated input or an interrupted setup can prevent reopening. The launcher checks generated inputs on restart. It does not revalidate old exports. Preserve that folder and use a new name for a fresh exercise.
- **Export full grid** is optional. Its generated class image and paired masks go under `my-practice/edits/exports`. They describe the complete generated grid, even where a CT block is unavailable. Keep practice exports separate from real work.

For an optional local check without a browser, run `python -B -m unittest offline_practice.test_practice` from the project root. The check uses a temporary generated workspace.
