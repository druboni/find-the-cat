"""Bake a skinned glTF character into static posed meshes.

Panda3D's skinning pipeline mangles these rigs, so instead of shipping the
armature we evaluate the deformed mesh at N frames of an action and export
each as a plain static mesh. The game then flipbooks them.

IMPORTANT: after running this, re-run tools/gamma_fix_glb.py on the output
directory. This script always writes fresh (uncorrected) glTF material
colors, so any previously gamma-fixed poses in that directory lose the fix
the moment they're regenerated - gamma_fix_glb.py is idempotent per-file, so
it's safe to just run it on the whole folder every time.
"""
import bpy
import sys
import os

argv = sys.argv[sys.argv.index("--") + 1:]
src, out_dir = argv[0], argv[1]
WALK_FRAMES = int(argv[2]) if len(argv) > 2 else 12
RUN_FRAMES = int(argv[3]) if len(argv) > 3 else 12
os.makedirs(out_dir, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)

armature = next((o for o in bpy.data.objects if o.type == 'ARMATURE'), None)
# the packs ship a flat "blob shadow" icosphere alongside the body; drop it
meshes = [o for o in bpy.data.objects
          if o.type == 'MESH' and 'icosphere' not in o.name.lower()]
print('ARMATURE:', armature.name if armature else None)
print('MESHES:', [m.name for m in meshes])
print('ACTIONS:', [a.name for a in bpy.data.actions])


def bake_frame(frame, out_name):
    bpy.context.scene.frame_set(frame)
    bpy.context.view_layer.update()

    depsgraph = bpy.context.evaluated_depsgraph_get()
    made = []
    for src_obj in meshes:
        eval_obj = src_obj.evaluated_get(depsgraph)
        new_mesh = bpy.data.meshes.new_from_object(eval_obj)
        # new_from_object gives coords in local space; bake the world transform in
        new_mesh.transform(src_obj.matrix_world)
        new_obj = bpy.data.objects.new(f'{src_obj.name}_baked', new_mesh)
        bpy.context.scene.collection.objects.link(new_obj)
        made.append(new_obj)

    bpy.ops.object.select_all(action='DESELECT')
    for o in made:
        o.select_set(True)
    bpy.context.view_layer.objects.active = made[0]

    out_path = os.path.join(out_dir, out_name + '.glb')
    bpy.ops.export_scene.gltf(filepath=out_path, export_format='GLB',
                              use_selection=True)

    for o in made:
        m = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.meshes.remove(m)
    print('BAKED', out_name, '->', os.path.basename(out_path))


def set_action(substr):
    act = next((a for a in bpy.data.actions if substr.lower() in a.name.lower()), None)
    if not act:
        print('NO ACTION matching', substr)
        return None
    if not armature.animation_data:
        armature.animation_data_create()
    armature.animation_data.action = act
    # Blender 4.4+ requires an explicit slot assignment for the action to evaluate
    try:
        slots = getattr(act, 'slots', None)
        if slots:
            armature.animation_data.action_slot = slots[0]
    except Exception as e:
        print('slot assign skipped:', e)
    print('ACTION', act.name, 'range', act.frame_range[:])
    return act


def bake_cycle(substr, prefix, n):
    """Sample n evenly spaced frames across one loop of an action.

    The final frame of a looping cycle duplicates the first, so we sample the
    half-open range [start, end) - otherwise the flipbook stutters on the seam.
    """
    act = set_action(substr)
    if not act:
        return
    start, end = act.frame_range
    span = end - start
    for i in range(n):
        bake_frame(int(round(start + span * i / n)), f'{prefix}_{i}')


# idle: single representative pose
act = set_action('idle')
if act:
    bake_frame(int(act.frame_range[0]), 'idle')

bake_cycle('walk', 'walk', WALK_FRAMES)
bake_cycle('run', 'run', RUN_FRAMES)

# celebrate: a single frame from the jump action, taken partway up - arms
# thrown overhead mid-air, used for the "found the cat" reunion moment
act = set_action('jump')
if act:
    start, end = act.frame_range
    bake_frame(int(round(start + (end - start) * 0.3)), 'celebrate')

print('DONE')
