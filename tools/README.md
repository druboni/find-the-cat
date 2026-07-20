# Asset pipeline scripts

Both scripts run inside headless Blender. They are not needed to *play* the
game — the converted assets are already committed — but they document exactly
how those assets were produced, and let you regenerate them from new sources.

## `convert_fbx_to_glb.py`

The furniture pack ships as FBX, which Panda3D cannot load. This batch-converts
a directory tree of `.fbx` to `.glb`, preserving the folder structure.

```bash
blender --background --python tools/convert_fbx_to_glb.py -- <src_dir> <out_dir>
```

## `bake_poses.py`

The Quaternius characters ship rigged and animated, but Panda3D's skinning
pipeline mangles these rigs — the mesh renders as exploded triangles under both
`panda3d-gltf` and `gltf2bam`.

This works around it by evaluating the deformed mesh at N frames of an action
and exporting each frame as a plain static mesh, which the game flipbooks at
runtime. It writes `idle.glb`, `walk_0..N.glb`, `run_0..N.glb`, and
`celebrate.glb` (a single frame from the jump action, arms thrown up - shown
during the "found the cat" reveal).

```bash
# defaults to 12 walk frames and 12 run frames
blender --background --python tools/bake_poses.py -- <character.glb> <out_dir>

# or specify frame counts explicitly
blender --background --python tools/bake_poses.py -- <character.glb> <out_dir> 12 12
```

Frames are sampled across the half-open range `[start, end)` — the last frame of
a looping cycle duplicates the first, so including both would stutter on the seam.

To swap in a different character, download another CC0 rig (e.g. from
[Quaternius](https://quaternius.com/)) and re-run this against
`assets/characters/player/`. The game reads whatever poses are in that folder;
adjust `WALK_FRAME_COUNT` / `RUN_FRAME_COUNT` in `main.py` if you bake a
different frame count.

If the new character has a different stride length, tune `WALK_CYCLE_DIST` and
`RUN_CYCLE_DIST` in `main.py` — those control how far one full cycle carries the
character, which is what keeps the feet from sliding.

Note the script skips any mesh named `Icosphere` — those packs bundle a flat
blob-shadow mesh alongside the body that you almost certainly don't want baked in.

## `gamma_fix_glb.py`

Blender exports material colors in linear space; Ursina's fixed-function
renderer (no `simplepbr`) displays them raw, so mid-tones read as near-black.
This bakes an sRGB encode into `baseColorFactor` so colors look right without a
different rendering pipeline. Run it on any `.glb` that looks unexpectedly dark.

```bash
python tools/gamma_fix_glb.py <file-or-dir> [...]
```

Idempotent — each fixed file is tagged in `asset.extras`, so re-running is a
no-op. Currently applied to the baked character poses only; furniture and the
cat weren't dark enough in testing to need it (the cat uses an image texture
rather than a flat color, which isn't affected the same way).

## Debug hooks in `main.py`

A few env vars only take effect when set, so they're invisible in normal play.
Mainly useful for verifying rendering inside the **packaged exe**, whose window
can't otherwise be inspected or screenshotted externally.

```bash
# screenshot the menu 3s after launch, then quit
FTC_SHOT=out.png FTC_QUIT=1 ./FindTheCat.exe

# click Play, take a few steps, then screenshot actual gameplay
FTC_SHOT=out.png FTC_SHOT_DELAY=4.5 FTC_AUTOPLAY=1 FTC_QUIT=1 ./FindTheCat.exe
```
