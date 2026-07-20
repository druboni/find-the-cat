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
room_props = []            # (x, z, radius) of every placed prop, for spawn checks
current_room_types = {}    # (col, row) -> room type name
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

# Each room type furnishes itself from its own catalogue so the house reads like
# a real home rather than a random prop dump.
#   required - one model is picked from each group and is guaranteed to appear
#   optional - large pieces added if there is wall space left
#   surface  - small props that get placed ON TOP of a counter/table if one exists
#   floor    - small props that stand against a wall on the floor
# Everything in required/optional is searchable; the small props are set dressing.
ROOM_TYPES = {
    'bedroom': {
        'wet': False, 'label': 'Bedroom',
        'required': [['Beds/Bed Double', 'Beds/Bed Single', 'Beds/Bunk Bed',
                      'Beds/Triple Bunk Bed']],
        'optional': ['Drawers/Drawer A', 'Drawers/Drawer B', 'Shelves/Shelf A',
                     'Shelves/Shelf B', 'Shelves/Shelf C', 'Shelves/Shelf D',
                     'Tables/Desk', 'Tables/Table A'],
        'surface': ['Lights/Lamp A', 'Lights/Lamp B', 'Miscellaneous/Alarm Clock',
                    'Miscellaneous/Books A', 'Miscellaneous/Books B'],
        'floor': ['Miscellaneous/Plant A', 'Chairs/Chair A', 'Lights/Lamp C',
                  'Miscellaneous/Bin'],
    },
    'living': {
        'wet': False, 'label': 'Living room',
        'required': [['Sofas/Sofa A', 'Sofas/Sofa B', 'Sofas/Sofa C', 'Sofas/Sofa D']],
        'optional': ['Shelves/Shelf C', 'Shelves/Shelf D', 'Shelves/Shelf E',
                     'Tables/Table A', 'Tables/Table B', 'Tables/Rounded Table A',
                     'Drawers/Drawer B'],
        'surface': ['Electronics/TV A', 'Electronics/TV B', 'Miscellaneous/Vase',
                    'Miscellaneous/Globe', 'Miscellaneous/Bowl',
                    'Miscellaneous/Speaker'],
        'floor': ['Miscellaneous/Plant A', 'Miscellaneous/Plant B',
                  'Chairs/Chair B', 'Chairs/Chair C', 'Lights/Lamp A'],
    },
    'kitchen': {
        'wet': True, 'label': 'Kitchen',
        'required': [['Kitchen/Fridge A', 'Kitchen/Fridge B'],
                     ['Kitchen/Oven', 'Kitchen/Cupboard Sink'],
                     ['Kitchen/Cupboard A', 'Kitchen/Cupboard B', 'Kitchen/Cupboard C']],
        'optional': ['Kitchen/Cupboard D', 'Kitchen/Cupboard E', 'Kitchen/Cupboard F',
                     'Kitchen/Dishwasher', 'Kitchen/Washing Machine',
                     'Tables/Table C', 'Tables/Table D'],
        'surface': ['Kitchen/Microwave', 'Kitchen/Toaster', 'Kitchen/Kettle',
                    'Kitchen/Blender', 'Kitchen/Knife Block', 'Kitchen/Kitchen Roll',
                    'Miscellaneous/Pot', 'Miscellaneous/Pan', 'Miscellaneous/Bowl',
                    'Miscellaneous/Plate', 'Miscellaneous/Mug'],
        'floor': ['Chairs/Chair D', 'Chairs/Chair E', 'Miscellaneous/Bin'],
    },
    'bathroom': {
        'wet': True, 'label': 'Bathroom',
        'required': [['Bathroom/Toilet'],
                     ['Bathroom/Bath', 'Bathroom/Shower'],
                     ['Bathroom/Sink']],
        'optional': ['Drawers/Drawer A', 'Drawers/Drawer B', 'Shelves/Wall Shelf A',
                     'Shelves/Wall Shelf B', 'Shelves/Shelf C',
                     'Kitchen/Cupboard A', 'Kitchen/Washing Machine'],
        'surface': ['Bathroom/Toilet Rolls', 'Miscellaneous/Bowl',
                    'Miscellaneous/Mug', 'Miscellaneous/Plant B'],
        'floor': ['Miscellaneous/Bin', 'Bathroom/Towel Holder',
                  'Bathroom/Toilet Roll Holder', 'Miscellaneous/Plant B',
                  'Miscellaneous/Broom', 'Miscellaneous/Hoover'],
    },
    'study': {
        'wet': False, 'label': 'Study',
        'required': [['Tables/Desk']],
        'optional': ['Shelves/Shelf A', 'Shelves/Shelf B', 'Shelves/Shelf C',
                     'Drawers/Drawer A', 'Sofas/Sofa C'],
        'surface': ['Electronics/Pc', 'Electronics/Monitor', 'Electronics/Keyboard',
                    'Electronics/Laptop', 'Miscellaneous/Books A',
                    'Miscellaneous/Books B', 'Miscellaneous/Globe', 'Lights/Lamp C'],
        'floor': ['Chairs/Chair A', 'Miscellaneous/Plant A', 'Miscellaneous/Bin'],
    },
}

# pieces flat/large enough on top to stand something on
SURFACE_KEYWORDS = ('Table', 'Desk', 'Cupboard', 'Drawer', 'Shelf', 'Washing Machine',
                    'Dishwasher')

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


WALL_GAP = 0.08        # breathing room between a piece and the wall behind it
CORNER_MARGIN = 0.3    # keep pieces from jamming into corners
DOOR_CLEARANCE = 0.5   # extra space either side of a doorway


def model_dims(name):
    """(size, min_corner) of a model in world units at FURNITURE_SCALE."""
    e = Entity(model=f'{FURNITURE_MODEL_DIR}/{name}.glb', enabled=False)
    b = e.model.get_tight_bounds() if e.model else None
    mn, size = (b[0], b[1] - b[0]) if b else (Vec3(0, 0, 0), Vec3(1, 1, 1))
    destroy(e)
    return size * FURNITURE_SCALE, mn * FURNITURE_SCALE


def place_model(name, x, z, rot=0.0, y_base=0.0, collider='box'):
    """Place a model standing on y_base, rotated so its front (-Z) faces `rot`."""
    e = Entity(model=f'{FURNITURE_MODEL_DIR}/{name}.glb')
    b = e.model.get_tight_bounds() if e.model else None
    mn = b[0] if b else Vec3(0, 0, 0)
    e.scale = FURNITURE_SCALE
    e.rotation_y = rot
    e.position = (x, y_base - mn.y * FURNITURE_SCALE, z)
    if collider:
        e.collider = collider
    return e


def free_spans(c, r, v_edges, h_edges):
    """Per-wall free intervals along each wall, with doorways carved out.

    Returns {wall: [(lo, hi), ...]} in local along-wall coordinates 0..ROOM.
    Models face -Z at rotation 0, so each wall's rotation points the piece's
    front into the room.
    """
    doors = {
        'north': h_edges.get((c, r), False),
        'south': h_edges.get((c, r - 1), False),
        'east': v_edges.get((c, r), False),
        'west': v_edges.get((c - 1, r), False),
    }
    spans = {}
    for wall, has_door in doors.items():
        lo, hi = CORNER_MARGIN, ROOM - CORNER_MARGIN
        if has_door:
            d0 = (ROOM - DOOR_W) / 2 - DOOR_CLEARANCE
            d1 = (ROOM + DOOR_W) / 2 + DOOR_CLEARANCE
            spans[wall] = [s for s in ((lo, d0), (d1, hi)) if s[1] - s[0] > 0.4]
        else:
            spans[wall] = [(lo, hi)]
    return spans


WALL_ROT = {'north': 0, 'south': 180, 'east': 90, 'west': 270}


def wall_position(wall, c, r, along, depth):
    """World (x, z) for a piece of given depth sitting `along` a wall."""
    x0, z0 = c * ROOM, r * ROOM
    off = depth / 2 + WALL_GAP
    if wall == 'north':
        return x0 + along, z0 + ROOM - off
    if wall == 'south':
        return x0 + along, z0 + off
    if wall == 'east':
        return x0 + ROOM - off, z0 + along
    return x0 + off, z0 + along


def take_span(spans, width):
    """Reserve `width` along some wall. Returns (wall, centre) or None."""
    options = [(w, s) for w, ss in spans.items() for s in ss
               if s[1] - s[0] >= width + 0.15]
    if not options:
        return None
    wall, (lo, hi) = random.choice(options)
    centre = random.uniform(lo + width / 2, hi - width / 2)
    # split the interval around what we just consumed
    spans[wall].remove((lo, hi))
    a, b = (lo, centre - width / 2 - 0.1), (centre + width / 2 + 0.1, hi)
    spans[wall] += [s for s in (a, b) if s[1] - s[0] > 0.4]
    return wall, centre


def add_against_wall(name, c, r, spans, searchable):
    """Place one piece flat against a free stretch of wall."""
    size, _ = model_dims(name)
    slot = take_span(spans, size.x)       # x is the span along the wall
    if slot is None:
        return None
    wall, along = slot
    x, z = wall_position(wall, c, r, along, size.z)
    e = place_model(name, x, z, rot=WALL_ROT[wall])
    e.footprint = max(size.x, size.z)
    e.top_y = size.y
    e.is_surface = any(k in name for k in SURFACE_KEYWORDS)
    house_entities.append(e)
    room_props.append((x, z, e.footprint / 2))
    if searchable:
        e.is_hiding_spot = True
        e.has_cat = False
        e.searched = False
        furniture.append(e)
    return e


def build_furniture(c, r, room_type, v_edges, h_edges):
    spec = ROOM_TYPES[room_type]
    spans = free_spans(c, r, v_edges, h_edges)
    placed = []

    # 1. guaranteed pieces - a bedroom always gets a bed, a bathroom a toilet
    for group in spec['required']:
        e = add_against_wall(random.choice(group), c, r, spans, True)
        if e:
            placed.append(e)

    # 2. fill remaining wall space with extras - rooms this size look bare
    #    with only the required pieces, so lean towards more
    extras = random.sample(spec['optional'], min(len(spec['optional']),
                                                 random.randint(3, 5)))
    for name in extras:
        e = add_against_wall(name, c, r, spans, True)
        if e:
            placed.append(e)

    # 3. small props go on top of counters and tables where possible
    surfaces = [e for e in placed if e.is_surface]
    random.shuffle(surfaces)
    for name in random.sample(spec['surface'],
                              min(len(spec['surface']), len(surfaces))):
        host = surfaces.pop()
        size, _ = model_dims(name)
        jitter = max(0.0, (host.footprint - size.x) / 2 - 0.1)
        e = place_model(name, host.x + random.uniform(-jitter, jitter),
                        host.z, rot=host.rotation_y, y_base=host.top_y,
                        collider=None)
        house_entities.append(e)

    # 4. floor-standing props against whatever wall is left
    for name in random.sample(spec['floor'], min(len(spec['floor']),
                                                 random.randint(2, 3))):
        add_against_wall(name, c, r, spans, False)

    if not spec['wet']:
        carpet_name = random.choice(CARPET_MODELS)
        carpet = place_model(carpet_name, c * ROOM + ROOM / 2,
                             r * ROOM + ROOM / 2, rot=random.choice([0, 90]),
                             collider=None)
        carpet.y += 0.02
        house_entities.append(carpet)


def build_house():
    global cat, game_over, current_room_types
    for e in house_entities:
        destroy(e)
    house_entities.clear()
    furniture.clear()
    room_props.clear()
    if cat:
        destroy(cat)
        cat = None
    game_over = False

    v_edges, h_edges = generate_doors()
    room_types = assign_room_types()
    current_room_types = room_types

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
            build_furniture(c, r, room_types[(c, r)], v_edges, h_edges)

    hiding_spot = random.choice(furniture)
    hiding_spot.has_cat = True
    # unlit keeps the cat's black-and-white markings crisp instead of
    # washing them out to grey under the room lighting
    cat = Entity(model=CAT_MODEL, scale=CAT_SCALE,
                 position=(hiding_spot.x, 0.02, hiding_spot.z),
                 rotation_y=random.uniform(0, 360),
                 enabled=False, unlit=True)
    house_entities.append(cat)

    player.position = find_spawn()
    player.rotation_y = 0
    camera_pivot.rotation_y = 0
    message.text = ''
    hint_text.text = ''
    status_text.text = 'Rooms: %d   Furniture: %d' % (GRID_W * GRID_H, len(furniture))


PLAYER_RADIUS = 0.45


def find_spawn():
    """Pick a standing spot that isn't inside any furniture.

    Room centres are normally clear now that furniture hugs the walls, but a
    big piece can still reach in, so every candidate is distance-checked
    against the props actually placed.
    """
    def clear(x, z):
        return all((x - px) ** 2 + (z - pz) ** 2 > (rad + PLAYER_RADIUS + 0.2) ** 2
                   for px, pz, rad in room_props)

    candidates = []
    for r in range(GRID_H):
        for c in range(GRID_W):
            cx, cz = c * ROOM + ROOM / 2, r * ROOM + ROOM / 2
            candidates.append((cx, cz))
            for dx, dz in ((-1.2, 0), (1.2, 0), (0, -1.2), (0, 1.2)):
                candidates.append((cx + dx, cz + dz))
    random.shuffle(candidates)

    for x, z in candidates:
        if clear(x, z):
            return (x, PLAYER_Y, z)
    # nothing was clear (shouldn't happen) - fall back to the emptiest spot
    best = max(candidates,
               key=lambda p: min(((p[0] - px) ** 2 + (p[1] - pz) ** 2
                                  for px, pz, _ in room_props), default=1e9))
    return (best[0], PLAYER_Y, best[1])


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
room_text = Text(text='', position=(-0.62, 0.42), scale=1.0, color=color.rgba(1, 1, 1, 0.75))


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

        # name the room you're standing in
        rc = int(player.x // ROOM)
        rr = int(player.z // ROOM)
        rtype = current_room_types.get((rc, rr))
        label = ROOM_TYPES[rtype]['label'] if rtype else ''
        if room_text.text != label:
            room_text.text = label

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
