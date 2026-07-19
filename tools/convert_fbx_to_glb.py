import bpy
import sys
import os
import glob

argv = sys.argv
argv = argv[argv.index("--") + 1:]
src_dir, dst_dir = argv[0], argv[1]

fbx_files = sorted(glob.glob(os.path.join(src_dir, "**", "*.fbx"), recursive=True))
print(f"Found {len(fbx_files)} fbx files")

ok = 0
failed = []
for fbx_path in fbx_files:
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=fbx_path)
        rel = os.path.relpath(fbx_path, src_dir)
        out_path = os.path.join(dst_dir, os.path.splitext(rel)[0] + ".glb")
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        bpy.ops.export_scene.gltf(filepath=out_path, export_format='GLB')
        print(f"OK: {rel}")
        ok += 1
    except Exception as e:
        print(f"FAIL: {fbx_path} -> {e}")
        failed.append(fbx_path)

print(f"Done. {ok}/{len(fbx_files)} converted.")
if failed:
    print("Failures:")
    for f in failed:
        print(" ", f)
