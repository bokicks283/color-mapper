# How ColorMask Mapper works

A guided tour of the ideas and the code. Read it top to bottom once, then use it as a map while reading the source. Every section names the file and function it explains.

> **Channels vs. groups.** The app and its docs say **channel** for "a set of colors that share one mask color". The code says **group** (`labels`, `group_slot`, `merge_groups`...) and so do project files (the `"groups"` key). Renaming the code would gain nothing and break every saved `.cmproj.json`, so the old word stays inside, and *slot* still means one of the 8 mask colors (R, G, B, C, M, Y, W, K).

---

## 1. The problem

The material reads one mask texture and shows one of 8 colors per pixel. Which color a pixel shows depends on which **corner of the RGB cube** that mask pixel sits on:

```
          G=1
           |   C (0,1,1) ---- W (1,1,1)
           |  /|             /|
           | / |            / |
     G (0,1,0) ---- Y (1,1,0) |
           |   B (0,0,1) -|- M (1,0,1)
           |  /           |  /
           | /            | /
     K (0,0,0) ---- R (1,0,0) ---- R=1
          /
        B=1
```

The `ColorMap` material function computes

```
out = Σ over the 8 corners:  weight(corner) × slotColor(corner)
weight = (r or 1-r) × (g or 1-g) × (b or 1-b)
```

using `r` where the corner's red is 1 and `1-r` where it is 0, and the same for g and b. This is **trilinear interpolation**. At a corner, one weight is 1 and the rest are 0, so you get exactly one slot color.

**Consequence 1:** the output mask must only contain the 8 exact corner colors. Every other value blends several slots.

**Consequence 2:** why there's no soft-edge mode. Halfway between R (1,0,0) and G (0,1,0) is (0.5, 0.5, 0). The weights there are R 25%, G 25%, Y 25% and K 25%, so the result includes yellow and black, not just red and green. Only pairs that differ in a single channel (like R and Y) blend cleanly.

The input, though, is a texture with thousands of colors. The tool has to decide **which original colors belong together** (at most 8 groups) and **which corner each group gets**, then remember each group's original color so the material can reproduce it.

---

## 2. Color spaces (`palette.py`)

| Space | Used for | Why |
|---|---|---|
| sRGB 0–255 | files, hex codes, color pickers | it's what images store |
| linear 0–1 | averaging colors, UE `LinearColor` | light adds linearly; sRGB is gamma-encoded |
| CIELAB | measuring "how different do two colors look" | equal distances ≈ equal perceived differences |

- **`srgb_to_linear` / `linear_to_srgb`**: the standard sRGB curve. sRGB 128 is only ~22% of the light of 255. That's why `representative_rgb` averages in *linear* space: black and white mixed 50/50 average to sRGB 188, not 128. A test checks this.
- **`srgb_to_lab`**: linear RGB → XYZ (a 3×3 matrix) → Lab (a cube root). In RGB, a dark-blue pair and a light-green pair the same numeric distance apart can look very different. In Lab they look about equally different, so clustering in Lab groups colors the way your eye would.

Numpy note: every function takes arrays of *any* shape ending in 3. `lin @ M.T` converts a million colors in one call. That's **vectorization**: the loop runs in compiled C inside numpy instead of in Python.

---

## 3. Unique colors and the inverse index (`core.py`, `ColorMaskProject.__init__`)

A 2048² texture has 4.2 million pixels but maybe 20,000 distinct colors. So the tool:

1. **Packs** each color into one integer: `0xRRGGBB` (`_pack_rgb`). Sorting integers is much faster than sorting rows.
2. Finds the distinct colors and, for every pixel, which one it uses (`_unique_colors`):
   - `colors`: the N distinct colors,
   - `inverse`: for each pixel, the index of its color in `colors` (stored as int32, half the memory of the default int64).

   Small images use `np.unique(packed, return_inverse=True)`, which sorts all pixels. Big ones (over a million pixels) use a **lookup table** instead: there are only 2²⁴ = 16.7 million possible RGB colors, so we tick each color that occurs in a yes/no table of that size, list the ticked ones (already in sorted order), and number them. A pixel's index is then just `table[pixel_color]`. No sort, and no pixel-sized temporaries besides the result.

Everything afterwards works on the N colors, not the millions of pixels. To produce an output image we only decide one output color per **unique color** (a lookup table, "LUT") and expand it with `lut[inverse]`:

```
labels   : color  -> group        (N,)
group_slot: group -> slot         (G,)
mask = SLOT_RGB[group_slot][labels][inverse].reshape(H, W, 3)
```

Two array lookups replace a per-pixel loop. See `_render`.

### Loading any image (`image_to_rgba8`, `from_file`)
Everything is turned into 8-bit RGBA first. `Image.convert("RGBA")` handles most modes (RGB, palette with transparency, grayscale, CMYK), but two kinds go wrong silently: Pillow **clips** 16-bit grayscale to 0-255, so most of the image turns white, and float images stored as 0..1 come out nearly black. `image_to_rgba8` scales those to 8 bits itself (`/257` for 16-bit, `×255` for 0..1 floats). 16-bit RGB files are already reduced to 8 bits by Pillow when it opens them.

Pillow also refuses images over about 179 megapixels (and warns above 89). It's a guard against "decompression bomb" files from the internet. `from_file` lifts that limit just while it opens the user's own texture, then puts it back.

### Any resolution: keeping memory flat
An 8192² texture has 67 million pixels, and every full-size int64 array of it is 537 MB. Version 0.2 made several of those at once and peaked at about **11 GB** on a busy 8k texture. The fixes:

- `_pack_rgb` builds the packed colors one channel at a time with in-place `<<=` and `|=`, instead of first making a uint32 copy of all three channels.
- The lookup-table unique (above) and an int32 `inverse`.
- Everything about **neighboring pixels** (section 4) walks the image in **bands of rows**, about `ROW_CHUNK_PIXELS` = 4 million pixels each (`_iter_neighbor_pairs`, a generator). Each band's pairs are counted and thrown away, so the temporary arrays stay around 100 MB whatever the image size. One extra row is included below each band so the vertical pairs between two bands aren't missed.
- `_render` fills the output RGBA array in place instead of gluing an RGB and an alpha array together.

Measured on synthetic textures (`load` = open + unique colors; `group` = auto-group; `stats` = fidelity numbers + both renders):

| Image | Colors | 0.2: time / peak RAM | now: time / peak RAM |
|---|---|---|---|
| 8192², wood-like | 86 | 10 s / — | 4.7 s / 1.7 GB |
| 8192², noisy | 49,536 | 36.5 s / 10.9 GB | 15 s / 1.7 GB |
| 16384×4096, noisy | 50,688 | 35 s / — | 15 s / 1.7 GB |
| 14000×13000 (182 MP) | 88 | refused by Pillow | 12 s / 4.5 GB |

### Alpha (`_update_counts`)
`counts[i]` = how many **counted** pixels use color `i`. A pixel counts if `alpha >= alpha_threshold`, or always when `ignore_alpha` is on. Colors used only by transparent pixels get weight 0: they don't steer the grouping, but they're still assigned to their nearest group, so mip-maps near transparent edges stay sensible. With `ignore_alpha`, the output's alpha is forced to 255.

---

## 4. Grouping: detail-aware merging (`touch_aware_merge`)

### 4a. Why "similar colors together" isn't enough
Version 0.1 grouped colors with k-means (section 4b), which only asks **how similar two colors are**. Take a wood-plank texture: 76 browns, all on a line from dark (Lab L 30) to light (L 45). k-means cut that line into 8 bands. The light planks' 14 grain shades fell into one band, became one flat color, and the grain disappeared. Two other slots went on tiny hue differences that nobody can see.

The lesson: **detail is a property of neighboring pixels.** Grain, borders and scratches are colors that are similar but sit right next to each other. Two colors that never touch (the same tone in two far-apart planks, say) can share a slot without anyone noticing.

### 4b. Touch counts (`_iter_neighbor_pairs`, `_compact_pairs`, `_touch_matrix`)
For every pixel we look at its right and lower neighbor; that visits each neighboring pair once. If the two colors differ (and both pixels count), the pair `(a, b)` is a place where the image has detail. The pixels are walked band by band (section 3), and the pairs are counted with the packing trick from `_pack_rgb`: encode `(a, b)` as one integer, then count with `np.bincount`.

- **Few colors** (up to `COMPACT_PAIRS_MAX_COLORS` = 2048, which is most textures): there are at most N² pairs, so each band is counted straight into an N×N table. The non-zero entries become three arrays `a, b, count` ("color a touches color b `count` times"), built once and cached. Grouping and the fidelity numbers then work on this small list. The pixels are never walked again.
- **Many colors** (noisy, photo-sourced textures): the pair list could have tens of millions of entries, so it isn't stored. `_touch_matrix` re-walks the bands and counts straight into the small cluster-level matrix the merge needs (see "Big images" below), and `fidelity_report` adds up its numbers band by band.

### 4c. The merge loop
It's bottom-up ("agglomerative") clustering:

1. Every color starts as its own pile.
2. The cost of merging piles A and B is

   ```
   cost = distance × (touch + λ × accuracy_weight)
   ```

   - `distance` = how different they look (Lab ΔE between the pile averages).
   - `touch × distance` = the **contrast we'd erase**: every A|B neighbor pair becomes same|same.
   - `accuracy_weight = 2·wA·wB / (wA + wB)` (w = pixel counts). Times `distance`, it's exactly how much total color error the merge adds, because both piles get pulled to their shared average.
   - `λ` is `detail_balance`. Both terms count "pixels × ΔE", so λ = 1 weighs them equally. Lower favors detail; higher favors accurate colors and behaves like plain color clustering.
3. Merge the cheapest pair, recompute only the merged pile's row of costs, and repeat until k piles are left.

The cost table is built in one go with broadcasting (`means[rows[:, None]] - means[rows[None, :]]`). After each merge only one row and column change, so a merge step is one `argmin` over the table plus one row update.

**Big images.** A photo can have 20,000+ colors, and 20,000² pairs is far too many. `_detail_aware_labels` first squeezes the colors into 256 tiny clusters with k-means (`PRE_REDUCE_COLORS`), adds their touch counts together into a 256×256 matrix, and runs the merge from there. 256 clusters are far finer than anything visible, so the pre-reduce doesn't erase detail itself.

**Caching.** The pre-reduce depends only on the colors, their pixel counts and the seed, not on `k` or `detail_balance`. So it's computed once and kept in `self._pre_reduce`. The touch matrix (`self._touch_cache`), the compact pair list (`self._pairs_cache`) and the grouping-independent half of the fidelity numbers (`self._fidelity_base`) are cached the same way. All of them are cleared in `_update_counts` when the alpha settings change which pixels count. That's why dragging the GUI's Detail slider re-groups a big image in about 0.04 s after the first 1.5 s.

**Measured on the wood texture:**

| | Color error (mean ΔE) | Detail kept |
|---|---|---|
| k-means (0.1) | 0.61 | 57% |
| detail-aware | 0.50 | 85% |

### 4d. Measuring it (`fidelity_report`)
The CLI, the GUI status bar and `_colors.json` all report:
- **color error**: per-pixel ΔE between original and reconstruction (mean, and the value 95% of pixels stay under). Below ~1 is invisible.
- **detail kept**: of the neighbor pairs that differ in the original, the share that still differ.
- **contrast kept**: total neighbor ΔE after ÷ before.

### 4e. Weighted k-means (`weighted_kmeans`)
Still used for the big-image pre-reduce and for **split**.

**k-means** splits points into k clusters:

1. pick k starting centers,
2. assign each point to its nearest center,
3. move each center to the average of its points,
4. repeat 2–3 until nothing changes.

Two refinements:
- **Weights.** Our points are unique colors, so a color used by 100,000 pixels must matter more than one used by 3. Each color counts `counts[i]` times in the averages (`np.bincount(labels, weights=...)` computes all weighted sums at once).
- **k-means++ seeding.** Each new starting center is picked with probability proportional to its squared distance from the existing centers. Spread-out starts avoid most bad results. A fixed `seed` makes every run reproducible.

Labels are renumbered so group 0 is the largest (`_relabel_by_weight`).

`_sq_dists` uses **broadcasting**: `(N,1,3) - (1,K,3)` → `(N,K,3)` computes every point-minus-center difference without a loop. It's used for small jobs like k-means++ seeding.

`_nearest` (assign every point to its nearest center) needs to be faster, because the big-image pre-reduce sorts 20,000+ colors into 256 clusters dozens of times. It expands the squared distance as `|p−c|² = |p|² − 2·p·c + |c|²`. `|p|²` is the same for every center, so it can't change which one is nearest and is dropped. What's left is one **matrix multiply** (`points @ centers.T`), which numpy hands to BLAS, an optimized math library. This cut grouping on a 21k-color image from 3.9 s to 1.5 s. It runs in chunks so memory stays small on huge images.

---

## 5. Choosing slots (`assign_slots`)

Each group gets a distinct corner. We want reddish groups on R, dark groups on K and so on, which makes the mask readable. This is the **assignment problem**. With at most 8 groups and 8 slots there are at most 8! = 40,320 ways to assign them, so we build them all with `itertools.permutations`, score each with fancy indexing (`cost[np.arange(g), perms].sum(axis=1)`), and take the cheapest.

Which slot a group lands on doesn't change the final look in UE, because you paste the original color into that slot's parameter. The user can change any assignment in the GUI.

---

## 6. Editing (`set_slot`, `merge_groups`, `split_group`, `move_color`, `new_group_from_colors`)

All edits only change `labels` and `group_slot`:
- **merge**: relabel group A's colors to B, then delete A.
- **split**: run k-means with k=2 on the group's colors only. The new group takes the free slot nearest its color.
- **move**: relabel one color. If its old group is now empty, it's removed.
- **remove a group** (`_remove_group`): pop its slot and shift higher labels down by one, so labels stay `0..G-1`.

The GUI's **undo** saves `snapshot()` (a copy of both arrays) before each edit.

---

## 7. Export and projects

- `colors_report()` builds one entry per slot: parameter name, sRGB hex, linear floats, coverage, and every original color in the group. It also includes a `"fidelity"` block (section 4d), which `colors_text()` prints as a `Fidelity:` line at the top of the .txt.
- **File types** (`save_image`, `IMAGE_FORMATS`): the mask and reconstruction are written as PNG, TGA, BMP or TIFF, chosen by `Settings.image_format` (CLI `--format`). All are lossless. Lossy JPG/WEBP are left out on purpose: they blur the hard slot edges into in-between colors, which the trilinear material reads as other slots.
  - TGA and BMP are written as 24-bit RGB when every pixel is opaque (the most compatible form), TGA as 32-bit RGBA otherwise. TGA is uncompressed unless `tga_rle=True`. TIFF uses lossless LZW.
  - Pillow writes BMP without alpha, so `export()` refuses BMP for a mask with transparent pixels *before* writing any file, rather than silently making them opaque.
  - The reports name the mask file (`"mask_file"` in the JSON, a `Mask:` line in the .txt).
- `project_dict()` saves the *mapping* as `slot → list of hex colors`, plus the settings (including `detail_balance` and `image_format`).
  - Projects saved by 0.1.x have no `detail_balance`, and ones saved by 0.2.x no `image_format`. `apply_project()` only passes the settings it knows to `Settings(...)`, so missing ones get their defaults (1.0 and `"png"`). The saved groups are applied exactly as stored, so old projects give the same mask.
  - `apply_project()` re-applies it, matching exact colors with a binary search (`np.searchsorted` on the packed integers).
  - Colors that aren't in the saved mapping go to the group of the nearest saved color in Lab.
  - That's how one hand-tuned mapping can batch-process texture variants.

---

## 8. The front-ends

- **`cli.py`**: `argparse` turns the option definitions into parsing, validation and `--help`. `--alpha-threshold` and `--ignore-alpha` are a *mutually exclusive group*. `--detail-balance` sets `Settings.detail_balance`, `--format` sets `Settings.image_format` (`type=str.lower` makes `TGA` work too). After each image the CLI prints the fidelity line. `main(argv)` returns an exit code, and tests call it directly.
- **`ui/`**: the editor, built with **Qt** (PySide6). The window holds no copy of the data: every action calls a project method, then `MainWindow.refresh()` redraws from the project.
  - **`theme.py`**: the colors (`Palette`, light and dark) and sizes (`Metrics`, scaled by the UI-size and text-size preferences) become one **Qt stylesheet** (QSS, CSS-like). Widgets carry *dynamic properties* such as `pill="dark"` or `card="selected"`, and the stylesheet styles them by property. Changing a property needs `widgets.restyle()` so Qt re-reads the rules.
  - **`widgets.py`**: the reusable pieces: pills, `Stepper`, `LabeledSlider`, round `ColorDot`s, the enlarged `SwatchPreview`, the sideways-scrolling `SwatchTray`, and `FlowLayout`, which wraps the option pills onto a new line when a view is narrow.
  - **`viewport.py`**: each view is a `QGraphicsView` on a scene holding the image as a pixmap item (nearest-neighbor, so texels stay crisp when zoomed). Zooming is just the view's scale. `ViewSync` copies zoom and centre from whichever view moved to the others, so split views always show the same area. The views sit side by side in one `ViewportArea`; the divider lines are just its background showing through a 2-pixel gap. `CornerOverlay` (widgets.py) lies on top and paints the rounded corners, because Qt clips widgets to rectangles and its masks leave jagged edges.
  - **`channel_panel.py`**: one row per channel. The panel never edits the project itself; it emits *request signals* (`mergeRequested`, `moveColorRequested`...) and the main window performs them, so undo and refreshing live in one place. The panel sits in a `QSplitter`, so it can be dragged wider; the width is kept in the preferences. A card's height is added up from its parts (`Metrics.card_h`), so nothing is cut off at any UI or text size.
  - **`titlebar.py`**: the window draws its own title bar. The window keeps its normal Windows frame style and answers two Windows messages: `WM_NCCALCSIZE` ("my content covers the whole window", so there's no system title bar) and `WM_NCHITTEST` ("this spot is a resize edge / the title bar / the maximize button"). Windows then does the dragging, resizing and snapping itself. In the tests and on other systems the normal frame is used.
  - **`workers.py`**: opening, Auto Assign, export and drawing run on a thread pool (`JobRunner`). Qt widgets may only be touched on the main thread, so results come back through **signals**, which Qt delivers on the main thread. A render gets *copies* of the small arrays it needs, so you can keep editing while it runs; a render that's out of date when it finishes is thrown away and redone.
  - **`preferences.py`**: settings are stored with `QSettings` (the registry on Windows) and applied live.
  - The **Detail slider** reruns Auto Assign once when you let go, not on every pixel of movement. The status line shows `fidelity_text()`, so every edit shows what it cost in detail and accuracy.
- **`__main__.py`**: no arguments → editor, otherwise → CLI. The exe is built *windowed* (no console). When it's started from a terminal with arguments, it finds that terminal by walking up its parent processes (the one-file exe runs Python under a small launcher process) and attaches to it with `AttachConsole`, so the CLI output still shows up.

---

## 9. Packaging and updates

- **`pyproject.toml`**: the package metadata. `dependencies` = runtime only; the `[dev]` extra = pytest + PyInstaller. `project.scripts` / `gui-scripts` create the `colormask-mapper` commands on `pip install`.
- **`environment.yml`**: the conda dev env. numpy is pinned to **OpenBLAS** instead of Intel MKL. MKL makes the exe ~600 MB bigger, and its DLLs fail to load unless the env is activated.
- **`scripts/_conda.ps1`**: finds conda and does the PATH part of `conda activate` (`Enable-EnvPath`). Without it, PyInstaller can't find conda's DLLs (`<env>\Library\bin`) and the exe fails with *"DLL load failed"*.
- **`scripts/build_exe.ps1`**: a PyInstaller one-file **windowed** build. It bundles the fonts (`--add-data`) and excludes dev modules and tkinter.
- **`updater.py` + `scripts/release.ps1`**: releases are GitHub Releases tagged `vX.Y.Z`. The app fetches `api.github.com/repos/<repo>/releases/latest` in a background thread and compares versions as **tuples** (`(1,10,0) > (1,9,9)`, unlike strings). If a newer version exists, it offers the download page.

---

## 10. Tests (`tests/`)

- Tests use only synthetic images (`conftest.make_stripes`), so the repo never contains real game art.
- `conftest.py` fixtures are injected by name into the test functions.
- `test_detail.py` covers detail-aware grouping:
  - It builds images where the right answer is known: two near-identical greys striped together next to two blues that never touch. Grouping must keep the greys apart and let the blues share a slot.
  - A small helper (`old_kmeans_grouping`) reproduces the 0.1 algorithm, so tests can show that the new one keeps more detail.
  - It also checks the touch counts, the >256-color pre-reduce path, the fidelity numbers, and that old projects still load.
- `test_image_io.py` covers loading every image mode (16-bit, float, palette transparency...), images over Pillow's size limit, 1×1 and fully transparent images, and every export type round-tripping exactly. It also forces the memory-saving paths on small images (with `monkeypatch`, which swaps a module constant for one test) and checks that they give *exactly* the same groups and numbers as the simple paths.
- `test_ui_shell.py` and `test_ui_editor.py` drive the real Qt window with **pytest-qt** (the `qtbot` fixture). `conftest.py` sets `QT_QPA_PLATFORM=offscreen`, so no window appears. Jobs run on threads, so tests wait with `qtbot.waitUntil(...)` instead of checking right away.
- `updater.check_for_update(fetch=...)` takes the download function as a parameter. Tests pass a fake one, so they never touch the network. This technique is called *dependency injection*.

Run them with `pytest`, or `pytest -v` to list each test.
