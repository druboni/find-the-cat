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
runtime. It writes `idle.glb` plus `walk_0.glb` … `walk_7.glb`.

```bash
blender --background --python tools/bake_poses.py -- <character.glb> <out_dir>
```

To swap in a different character, download another CC0 rig (e.g. from
[Quaternius](https://quaternius.com/)) and re-run this against
`assets/characters/player/`. The game reads whatever poses are in that folder;
adjust `WALK_FRAME_COUNT` in `main.py` if you bake a different frame count.

Note the script skips any mesh named `Icosphere` — those packs bundle a flat
blob-shadow mesh alongside the body that you almost certainly don't want baked in.
