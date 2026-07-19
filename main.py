import random

from ursina import (
    Ursina, Entity, Text, Sky, DirectionalLight, AmbientLight,
    color, held_keys, mouse, time, destroy, camera, window, Vec3,
    raycast, scene
)
from ursina.collider import BoxCollider
from panda3d.core import TransparencyAttrib

ROOM = 8            # interior size of each room (units)
WALL_H = 3.5
WALL_T = 0.3
DOOR_W = 2.4
GRID_W = 3
GRID_H = 3
PLAYER_SPEED = 2.8         # brisk walking pace
PLAYER_SPRINT_SPEED = 6.0  # hold shift
SEARCH_RANGE = 2.6

PLAYER_HEIGHT = 1.7
# Panda3D mangles this pack's skinned rigs, so the gait cycles ship as
# pre-baked static poses that we flipbook instead.
PLAYER_POSE_DIR = 'assets/characters/player'
WALK_FRAME_COUNT = 12
RUN_FRAME_COUNT = 12

# Cycles are advanced by distance travelled, not by a timer, so the feet stay
# planted at any speed. Each value is how far one full cycle carries you -
# tuned by eye until the feet stop sliding.
WALK_CYCLE_DIST = 1.8
RUN_CYCLE_DIST = 2.9
# below this speed use the walk cycle, above it use the run cycle
RUN_THRESHOLD = 4.0

CAT_MODEL = 'assets/characters/cat.glb'
CAT_SCALE = 0.5

TEX_FLOOR_WOOD = 'assets/textures/floor_wood.jpg'
TEX_FLOOR_TILE = 'assets/textures/floor_tile.jpg'
TEX_WALL = 'assets/textures/wall_plaster.jpg'


app = Ursina()
window.title = 'Find the Cat'

Sky()
AmbientLight(color=color.rgba(0.35, 0.35, 0.35, 1))
sun = DirectionalLight()
sun.color = color.rgba(0.55, 0.55, 0.55, 1)
sun.look_at(Vec3(1, -1, 1))

house_entities = []
furniture = []
cat = None
game_over = False


class UnionFind:
    def __init__(self, n):
        self.parent = list(range(n))

    def find(self, a):
        while self.parent[a] != a:
            self.parent[a] = self.parent[self.parent[a]]
            a = self.parent[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        self.parent[ra] = rb
        return True


def room_index(c, r):
    return r * GRID_W + c


def generate_doors():
    v_edges = {}
    h_edges = {}
    edges = []
    for r in range(GRID_H):
        for c in range(GRID_W - 1):
            edges.append(('v', c, r))
    for r in range(GRID_H - 1):
        for c in range(GRID_W):
            edges.append(('h', c, r))

    random.shuffle(edges)
    uf = UnionFind(GRID_W * GRID_H)

    for kind, c, r in edges:
        if kind == 'v':
            a, b = room_index(c, r), room_index(c + 1, r)
        else:
            a, b = room_index(c, r), room_index(c, r + 1)
        if uf.union(a, b):
            if kind == 'v':
                v_edges[(c, r)] = True
            else:
                h_edges[(c, r)] = True

    # extra doors for loops so the house feels less like a maze
    for kind, c, r in edges:
        if kind == 'v' and (c, r) not in v_edges and random.random() < 0.35:
            v_edges[(c, r)] = True
        if kind == 'h' and (c, r) not in h_edges and random.random() < 0.35:
            h_edges[(c, r)] = True

    for r in range(GRID_H):
        for c in range(GRID_W - 1):
            v_edges.setdefault((c, r), False)
    for r in range(GRID_H - 1):
        for c in range(GRID_W):
            h_edges.setdefault((c, r), False)

    return v_edges, h_edges


def make_wall(pos, scale):
    # Tile the plaster to a consistent real-world size on every wall length.
    # Deliberately coarse - denser tiling makes the repeat pattern obvious.
    tex_scale = (max(scale[0], scale[2]) / 4, scale[1] / 3.5)
    e = Entity(model='cube', color=color.rgb32(235, 228, 214), position=pos,
               scale=scale, collider='box', unlit=True,
               texture=TEX_WALL, texture_scale=tex_scale)
    house_entities.append(e)
    return e


def build_vertical_wall(c, r, has_door):
    x = (c + 1) * ROOM
    z0 = r * ROOM
    z1 = (r + 1) * ROOM
    zc = (z0 + z1) / 2
    if not has_door:
        make_wall((x, WALL_H / 2, zc), (WALL_T, WALL_H, ROOM))
    else:
        seg = (ROOM - DOOR_W) / 2
        make_wall((x, WALL_H / 2, z0 + seg / 2), (WALL_T, WALL_H, seg))
        make_wall((x, WALL_H / 2, z1 - seg / 2), (WALL_T, WALL_H, seg))


def build_horizontal_wall(c, r, has_door):
    z = (r + 1) * ROOM
    x0 = c * ROOM
    x1 = (c + 1) * ROOM
    xc = (x0 + x1) / 2
    if not has_door:
        make_wall((xc, WALL_H / 2, z), (ROOM, WALL_H, WALL_T))
    else:
        seg = (ROOM - DOOR_W) / 2
        make_wall((x0 + seg / 2, WALL_H / 2, z), (seg, WALL_H, WALL_T))
        make_wall((x1 - seg / 2, WALL_H / 2, z), (seg, WALL_H, WALL_T))


FURNITURE_SCALE = 0.2
FURNITURE_MODEL_DIR = 'assets/furniture'

# each room type gets its own furniture so the house reads like a real home.
# 'hiding' pieces are searchable; 'decor' is set dressing.
ROOM_TYPES = {
    'bedroom': {
        'wet': False,
        'hiding': ['Beds/Bed Double', 'Beds/Bed Single', 'Beds/Bunk Bed',
                   'Beds/Triple Bunk Bed', 'Drawers/Drawer A', 'Drawers/Drawer B',
                   'Shelves/Shelf A', 'Shelves/Shelf B', 'Tables/Desk'],
        'decor': ['Lights/Lamp A', 'Lights/Lamp B', 'Lights/Lamp C',
                  'Miscellaneous/Books A', 'Miscellaneous/Books B',
                  'Miscellaneous/Alarm Clock', 'Chairs/Chair A', 'Miscellaneous/Plant A'],
    },
    'living': {
        'wet': False,
        'hiding': ['Sofas/Sofa A', 'Sofas/Sofa B', 'Sofas/Sofa C', 'Sofas/Sofa D',
                   'Shelves/Shelf C', 'Shelves/Shelf D', 'Shelves/Shelf E',
                   'Tables/Table A', 'Tables/Table B', 'Tables/Rounded Table A',
                   'Drawers/Drawer B'],
        'decor': ['Electronics/TV A', 'Electronics/TV B', 'Miscellaneous/Plant A',
                  'Miscellaneous/Plant B', 'Miscellaneous/Vase', 'Miscellaneous/Globe',
                  'Miscellaneous/Clock', 'Chairs/Chair B', 'Chairs/Chair C',
                  'Lights/Lamp A', 'Miscellaneous/Speaker'],
    },
    'kitchen': {
        'wet': True,
        'hiding': ['Kitchen/Cupboard A', 'Kitchen/Cupboard B', 'Kitchen/Cupboard C',
                   'Kitchen/Cupboard D', 'Kitchen/Cupboard E', 'Kitchen/Cupboard F',
                   'Kitchen/Cupboard Sink', 'Kitchen/Fridge A', 'Kitchen/Fridge B',
                   'Kitchen/Oven', 'Kitchen/Dishwasher', 'Kitchen/Washing Machine',
                   'Tables/Table C', 'Tables/Table D'],
        'decor': ['Kitchen/Microwave', 'Kitchen/Toaster', 'Kitchen/Kettle',
                  'Kitchen/Blender', 'Kitchen/Knife Block', 'Kitchen/Kitchen Roll',
                  'Chairs/Chair D', 'Chairs/Chair E', 'Miscellaneous/Pot',
                  'Miscellaneous/Pan', 'Miscellaneous/Bowl'],
    },
    'bathroom': {
        'wet': True,
        'hiding': ['Bathroom/Bath', 'Bathroom/Shower', 'Bathroom/Sink',
                   'Bathroom/Toilet', 'Shelves/Wall Shelf A', 'Drawers/Drawer B'],
        'decor': ['Bathroom/Toilet Rolls', 'Bathroom/Toilet Roll Holder',
                  'Bathroom/Towel Holder', 'Miscellaneous/Mirror A',
                  'Miscellaneous/Mirror B', 'Miscellaneous/Bin',
                  'Miscellaneous/Plant B'],
    },
    'study': {
        'wet': False,
        'hiding': ['Tables/Desk', 'Shelves/Shelf A', 'Shelves/Shelf B',
                   'Shelves/Shelf C', 'Drawers/Drawer A', 'Sofas/Sofa C'],
        'decor': ['Electronics/Pc', 'Electronics/Monitor', 'Electronics/Keyboard',
                  'Electronics/Laptop', 'Miscellaneous/Books A', 'Miscellaneous/Books B',
                  'Miscellaneous/Globe', 'Chairs/Chair A', 'Lights/Lamp C'],
    },
}

CARPET_MODELS = ['Carpets/Carpet A', 'Carpets/Carpet B', 'Carpets/Carpet C']


def assign_room_types():
    # always exactly one kitchen and one bathroom; the rest are living space
    cells = [(c, r) for r in range(GRID_H) for c in range(GRID_W)]
    random.shuffle(cells)
    styles = {}
    styles[cells[0]] = 'kitchen'
    styles[cells[1]] = 'bathroom'
    for cell in cells[2:]:
        styles[cell] = random.choice(['bedroom', 'living', 'living', 'study'])
    return styles


def place_model(name, x, z, collider='box'):
    path = f'{FURNITURE_MODEL_DIR}/{name}.glb'
    e = Entity(model=path)
    bounds = e.model.get_tight_bounds() if e.model else None
    if bounds:
        mn, mx = bounds
        size = mx - mn
    else:
        mn, size = Vec3(0, 0, 0), Vec3(1, 1, 1)
    e.scale = FURNITURE_SCALE
    e.rotation_y = random.choice([0, 90, 180, 270])
    e.position = (x, -mn.y * FURNITURE_SCALE, z)
    if collider:
        e.collider = collider
    footprint = max(size.x, size.z) * FURNITURE_SCALE
    return e, footprint


def build_furniture(c, r, room_type):
    spec = ROOM_TYPES[room_type]
    room_x = c * ROOM
    room_z = r * ROOM
    count = random.randint(2, 3)
    used_spots = []
    attempts = 0
    placed = 0
    while placed < count and attempts < 20:
        attempts += 1
        gx = random.uniform(room_x + 1.8, room_x + ROOM - 1.8)
        gz = random.uniform(room_z + 1.8, room_z + ROOM - 1.8)
        model_name = random.choice(spec['hiding'])
        e, footprint = place_model(model_name, gx, gz)
        if any((gx - ux) ** 2 + (gz - uz) ** 2 < (footprint / 2 + uf / 2 + 0.5) ** 2
               for ux, uz, uf in used_spots):
            destroy(e)
            continue
        used_spots.append((gx, gz, footprint))
        e.is_hiding_spot = True
        e.has_cat = False
        e.searched = False
        e.footprint = footprint
        house_entities.append(e)
        furniture.append(e)
        placed += 1

    for _ in range(random.randint(1, 3)):
        attempts = 0
        while attempts < 10:
            attempts += 1
            gx = random.uniform(room_x + 1.2, room_x + ROOM - 1.2)
            gz = random.uniform(room_z + 1.2, room_z + ROOM - 1.2)
            model_name = random.choice(spec['decor'])
            e, footprint = place_model(model_name, gx, gz)
            if any((gx - ux) ** 2 + (gz - uz) ** 2 < (footprint / 2 + uf / 2 + 0.4) ** 2
                   for ux, uz, uf in used_spots):
                destroy(e)
                continue
            used_spots.append((gx, gz, footprint))
            house_entities.append(e)
            break

    if not spec['wet']:
        carpet_name = random.choice(CARPET_MODELS)
        carpet, _ = place_model(carpet_name, room_x + ROOM / 2, room_z + ROOM / 2, collider=None)
        carpet.y += 0.02
        house_entities.append(carpet)


def build_house():
    global cat, game_over
    for e in house_entities:
        destroy(e)
    house_entities.clear()
    furniture.clear()
    if cat:
        destroy(cat)
        cat = None
    game_over = False

    v_edges, h_edges = generate_doors()
    room_types = assign_room_types()

    # single slab carries the collision; per-room quads on top carry the look
    floor = Entity(model='cube', color=color.rgb32(120, 110, 100),
                    position=(GRID_W * ROOM / 2, -0.15, GRID_H * ROOM / 2),
                    scale=(GRID_W * ROOM, 0.3, GRID_H * ROOM), collider='box', unlit=True)
    house_entities.append(floor)

    for r in range(GRID_H):
        for c in range(GRID_W):
            wet_room = ROOM_TYPES[room_types[(c, r)]]['wet']
            tex = TEX_FLOOR_TILE if wet_room else TEX_FLOOR_WOOD
            tint = color.rgb32(225, 225, 228) if wet_room else color.rgb32(215, 195, 165)
            panel = Entity(
                model='plane', texture=tex, texture_scale=(3, 3), color=tint, unlit=True,
                position=(c * ROOM + ROOM / 2, 0.001, r * ROOM + ROOM / 2),
                scale=(ROOM, 1, ROOM))
            house_entities.append(panel)

    for r in range(GRID_H):
        make_wall((0, WALL_H / 2, r * ROOM + ROOM / 2), (WALL_T, WALL_H, ROOM))
        make_wall((GRID_W * ROOM, WALL_H / 2, r * ROOM + ROOM / 2), (WALL_T, WALL_H, ROOM))
    for c in range(GRID_W):
        make_wall((c * ROOM + ROOM / 2, WALL_H / 2, 0), (ROOM, WALL_H, WALL_T))
        make_wall((c * ROOM + ROOM / 2, WALL_H / 2, GRID_H * ROOM), (ROOM, WALL_H, WALL_T))

    for r in range(GRID_H):
        for c in range(GRID_W - 1):
            build_vertical_wall(c, r, v_edges[(c, r)])
    for r in range(GRID_H - 1):
        for c in range(GRID_W):
            build_horizontal_wall(c, r, h_edges[(c, r)])

    for r in range(GRID_H):
        for c in range(GRID_W):
            build_furniture(c, r, room_types[(c, r)])

    hiding_spot = random.choice(furniture)
    hiding_spot.has_cat = True
    # unlit keeps the cat's black-and-white markings crisp instead of
    # washing them out to grey under the room lighting
    cat = Entity(model=CAT_MODEL, scale=CAT_SCALE,
                 position=(hiding_spot.x, 0.02, hiding_spot.z),
                 rotation_y=random.uniform(0, 360),
                 enabled=False, unlit=True)
    house_entities.append(cat)

    player.position = (ROOM / 2, PLAYER_Y, ROOM / 2)
    player.rotation_y = 0
    camera_pivot.rotation_y = 0
    message.text = ''
    hint_text.text = ''
    status_text.text = 'Rooms: %d   Furniture: %d' % (GRID_W * GRID_H, len(furniture))


PLAYER_Y = 0.9   # half of collider height, so feet rest on the floor

# invisible box drives collision; a swapped stack of baked poses is the visual
player = Entity(position=(ROOM / 2, PLAYER_Y, ROOM / 2))
# Lifted and shortened so the box never touches the floor slab: a collider
# whose base sits exactly on y=0 reports a hit every frame and blocks all
# movement, since the floor's top face is also at y=0.
player.collider = BoxCollider(player, center=Vec3(0, 0.12, 0), size=Vec3(0.6, 1.5, 0.6))


def make_pose(path, scale=None):
    """Load one baked pose, sized so the body is PLAYER_HEIGHT with feet on the floor."""
    e = Entity(parent=player, model=path, enabled=False, rotation_y=180)
    # Ursina defaults every model to dual-pass alpha, which makes the body's
    # overlapping geometry render see-through. These meshes are fully opaque.
    e.model.setTransparency(TransparencyAttrib.M_none)
    bounds = e.model.get_tight_bounds()
    mn, mx = bounds
    if scale is None:
        scale = PLAYER_HEIGHT / (mx - mn).y
    e.scale = scale
    e.y = -PLAYER_Y - mn.y * scale
    return e, scale


idle_pose, PLAYER_SCALE = make_pose(f'{PLAYER_POSE_DIR}/idle.glb')
walk_poses = [make_pose(f'{PLAYER_POSE_DIR}/walk_{i}.glb', PLAYER_SCALE)[0]
              for i in range(WALK_FRAME_COUNT)]
run_poses = [make_pose(f'{PLAYER_POSE_DIR}/run_{i}.glb', PLAYER_SCALE)[0]
             for i in range(RUN_FRAME_COUNT)]
idle_pose.enabled = True
visible_pose = idle_pose
gait_phase = 0.0   # 0..1 position within the current cycle

CAM_HEIGHT = 2.0
CAM_DIST = 4.5
CAM_MIN_DIST = 1.2

camera_pivot = Entity()
camera.parent = camera_pivot
camera.position = (0, CAM_HEIGHT, -CAM_DIST)
camera.rotation_x = 16
camera.fov = 80
mouse.locked = True


def update_camera():
    """Pull the camera in when a wall would otherwise sit between it and the player."""
    origin = camera_pivot.world_position + Vec3(0, CAM_HEIGHT, 0)
    back = -camera_pivot.forward
    hit = raycast(origin, back, distance=CAM_DIST, ignore=(player,), traverse_target=scene)
    dist = max(hit.distance - 0.35, CAM_MIN_DIST) if hit.hit else CAM_DIST
    camera.position = (0, CAM_HEIGHT, -dist)

instructions = Text(
    text='WASD move | Shift sprint | Mouse look | E search | R new house | Esc release mouse',
    position=(-0.62, 0.47), scale=0.8, background=True)
message = Text(text='', position=(-0.1, 0.0), scale=1.6, origin=(0, 0), color=color.yellow)
hint_text = Text(text='', position=(-0.62, -0.45), scale=1.1)
# CC BY 3.0 requires visible attribution for the cat model - see CREDITS.md
credit_text = Text(text='Cat model by madtrollstudio (CC BY 3.0)',
                   position=(-0.62, -0.485), scale=0.55, color=color.rgba(1, 1, 1, 0.55))
status_text = Text(text='', position=(0.3, 0.47), scale=0.8)


def nearest_hiding_spot():
    best = None
    best_d = SEARCH_RANGE
    for f in furniture:
        d = ((f.x - player.x) ** 2 + (f.z - player.z) ** 2) ** 0.5
        if d < best_d:
            best_d = d
            best = f
    return best


def input(key):
    global game_over
    if key == 'escape':
        mouse.locked = not mouse.locked
        return
    if key == 'r':
        build_house()
        return
    if key == 'e' and not game_over:
        spot = nearest_hiding_spot()
        if spot is None:
            message.text = 'Nothing to search nearby.'
            return
        if spot.searched:
            message.text = 'Already checked that.'
            return
        spot.searched = True
        spot.color = color.rgb32(120, 120, 120)
        if spot.has_cat:
            # the cat hides *inside* the furniture, so pop it out toward the
            # player on reveal — otherwise you'd never actually see it
            away = Vec3(player.x - spot.x, 0, player.z - spot.z)
            if away.length() < 0.01:
                away = Vec3(0, 0, 1)
            away = away.normalized() * (getattr(spot, 'footprint', 1.0) / 2 + 0.5)
            cat.position = (spot.x + away.x, 0.02, spot.z + away.z)
            cat.look_at(Vec3(player.x, 0.02, player.z))
            cat.enabled = True
            message.text = 'You found your cat!'
            message.color = color.lime
            game_over = True
            hint_text.text = ''
        else:
            message.text = 'Nothing here...'
            message.color = color.yellow


def show_pose(pose):
    global visible_pose
    if visible_pose is not pose:
        visible_pose.enabled = False
        pose.enabled = True
        visible_pose = pose


def update():
    if not game_over:
        camera_pivot.rotation_y += mouse.velocity[0] * 40
        move_dir = Vec3(held_keys['d'] - held_keys['a'], 0, held_keys['w'] - held_keys['s'])
        travelled = 0.0
        if move_dir.length() > 0:
            move_dir = move_dir.normalized()
            move = camera_pivot.right * move_dir.x + camera_pivot.forward * move_dir.z
            sprinting = held_keys['shift'] or held_keys['left shift']
            speed = PLAYER_SPRINT_SPEED if sprinting else PLAYER_SPEED
            original = player.position
            player.position += move * time.dt * speed
            player.look_at(player.position + move)
            hit = player.intersects()
            if hit.hit:
                player.position = original    # blocked, so no ground covered
            else:
                travelled = (player.position - original).length()

        global gait_phase
        if travelled > 0:
            # advance the cycle by ground covered, not by wall-clock time, so
            # the feet stay planted whatever the speed
            actual_speed = travelled / max(time.dt, 1e-6)
            if actual_speed >= RUN_THRESHOLD:
                poses, cycle_dist = run_poses, RUN_CYCLE_DIST
            else:
                poses, cycle_dist = walk_poses, WALK_CYCLE_DIST
            gait_phase = (gait_phase + travelled / cycle_dist) % 1.0
            show_pose(poses[int(gait_phase * len(poses)) % len(poses)])
        else:
            gait_phase = 0.0
            show_pose(idle_pose)

        camera_pivot.position = player.position
        update_camera()

        if cat:
            dist = ((cat.x - player.x) ** 2 + (cat.z - player.z) ** 2) ** 0.5
            if dist < 4:
                new_hint = 'meow... very close! (hot)'
            elif dist < 9:
                new_hint = 'you hear faint meowing (warm)'
            elif dist < 16:
                new_hint = 'quiet... (cool)'
            else:
                new_hint = 'no sign of the cat (cold)'
            if hint_text.text != new_hint:
                hint_text.text = new_hint
    else:
        hint_text.text = 'Press R to search a new house'


build_house()
app.run()
