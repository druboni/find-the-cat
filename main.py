import math
import os
import sys
import json
import random
from pathlib import Path

from ursina import (
    Ursina, Entity, Text, Sky, DirectionalLight, AmbientLight, Audio,
    color, held_keys, mouse, time, destroy, camera, window, Vec3,
    raycast, scene, clamp, application, Button, Slider, curve, lerp
)
from ursina.collider import BoxCollider
from panda3d.core import TransparencyAttrib

# When frozen into a PyInstaller onefile exe, the bundled files are unpacked to
# sys._MEIPASS rather than sitting next to the exe. Point Ursina's asset loader
# there so 'assets/...' paths keep resolving.
if getattr(sys, 'frozen', False):
    application.asset_folder = Path(sys._MEIPASS)
    application.compressed_textures_folder = application.asset_folder / 'textures_compressed'
    # texture_importer builds its search list at import time, so it captured
    # the pre-override asset folder; models resolve lazily but textures would
    # silently fall back to untextured without this rebuild.
    from ursina import texture_importer
    texture_importer.folders = [
        application.compressed_textures_folder,
        application.asset_folder,
        application.internal_textures_folder,
    ]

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

# saved data (best time + options) lives next to the user's data, not the
# (possibly read-only) exe
SAVE_PATH = Path(os.environ.get('APPDATA', Path.home())) / 'FindTheCat' / 'save.json'

DEFAULT_SETTINGS = {
    'sensitivity': 1.0,    # mouse look multiplier
    'invert_y': False,
    'volume': 0.5,         # master audio volume
    'fullscreen': False,
    'hints': True,         # warm/cold text readout
    'house_size': 3,       # rooms per side
}


def load_data():
    try:
        return json.loads(SAVE_PATH.read_text())
    except Exception:
        return {}


def save_data(**fields):
    try:
        d = load_data()
        d.update(fields)
        SAVE_PATH.parent.mkdir(parents=True, exist_ok=True)
        SAVE_PATH.write_text(json.dumps(d))
    except Exception:
        pass


def load_best():
    return load_data().get('best_time')


def save_best(seconds):
    save_data(best_time=seconds)


settings = {**DEFAULT_SETTINGS, **load_data().get('settings', {})}


def save_settings():
    save_data(settings=settings)


def fmt_time(seconds):
    m, s = divmod(int(seconds), 60)
    return f'{m}:{s:02d}'


app = Ursina()
window.title = 'Find the Cat'

Sky()
# warm, soft interior light: higher ambient so shadowed sides stay readable,
# a gently warm directional key rather than a harsh white one
AmbientLight(color=color.rgba(0.5, 0.47, 0.42, 1))
sun = DirectionalLight()
sun.color = color.rgba(0.5, 0.47, 0.4, 1)
sun.look_at(Vec3(1, -1, 1))

house_entities = []
furniture = []
room_props = []            # (x, z, radius) of every placed prop, for spawn checks
current_room_types = {}    # (col, row) -> room type name
cat = None                # stays hidden until found - see win()
game_over = False
next_meow = 0.0            # wall-clock time of the cat's next meow

game_state = 'menu'       # 'menu' | 'options' | 'playing'
ceiling_entity = None     # hidden in the menu so the orbit camera sees inside
menu_orbit = 0.0          # angle of the menu backdrop camera
pause_started = 0.0       # when the current pause began, to keep the timer fair
start_time = 0.0          # when the current round began
finish_time = 0.0         # elapsed seconds when the cat was found
searches = 0              # how many pieces searched this round
best_time = None          # fastest find, persisted between runs

# how far a meow carries; the cat calls more often the closer you are
MEOW_MAX_DIST = 22.0
MEOW_FILES = ('assets/audio/meow', 'assets/audio/meow2')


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

    # ceiling: encloses the house and cozies it up. It carries a collider so the
    # third-person camera's wall-avoidance raycast pulls it back down whenever a
    # steep upward look would poke the camera through the roof. Kept globally so
    # the menu can hide it for its dollhouse orbit view.
    global ceiling_entity
    ceiling_entity = Entity(model='cube', color=color.rgb32(238, 232, 222), unlit=True,
                            collider='box',
                            position=(GRID_W * ROOM / 2, WALL_H + 0.15, GRID_H * ROOM / 2),
                            scale=(GRID_W * ROOM, 0.3, GRID_H * ROOM),
                            enabled=(game_state == 'playing'))
    house_entities.append(ceiling_entity)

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
    # completely hidden until found - win() reveals it with a pop animation.
    # unlit keeps the cat's black-and-white markings crisp instead of
    # washing them out to grey under the room lighting
    cat = Entity(model=CAT_MODEL, scale=0, position=(hiding_spot.x, 0.02, hiding_spot.z),
                 rotation_y=random.uniform(0, 360), enabled=False, unlit=True)
    house_entities.append(cat)

    global next_meow
    next_meow = time.time() + random.uniform(1.5, 3.0)

    player.position = find_spawn()
    player.rotation_y = 0
    camera_pivot.rotation_y = 0
    message.text = ''
    hint_text.text = ''
    status_text.text = 'Rooms: %d   Furniture: %d' % (GRID_W * GRID_H, len(furniture))

    global start_time, searches
    start_time = time.time()
    searches = 0
    for w in (win_panel, win_title, win_stats, win_best, win_prompt):
        w.enabled = False
    for w in GAMEPLAY_HUD:
        w.enabled = (game_state == 'playing')
    hint_text.enabled = settings['hints'] and game_state == 'playing'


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
celebrate_pose, _ = make_pose(f'{PLAYER_POSE_DIR}/celebrate.glb', PLAYER_SCALE)
idle_pose.enabled = True
visible_pose = idle_pose
gait_phase = 0.0   # 0..1 position within the current cycle

# the cat's leap into the player's arms on find - advanced per-frame in
# update() rather than via Entity.animate(), which proved unreliable for
# anything needing precise multi-stage control (see win()'s comment)
JUMP_DURATION = 0.55
JUMP_ARC_HEIGHT = 1.1
jump_active = False
jump_t = 0.0
jump_from = Vec3(0, 0, 0)
jump_to = Vec3(0, 0, 0)

CAM_DIST = 4.5
CAM_MIN_DIST = 1.0
CAM_TARGET_Y = 1.35     # look at roughly the player's upper body
CAM_PITCH_MIN = -32     # most you can tilt up
CAM_PITCH_MAX = 45      # most you can tilt down
cam_pitch = 14.0        # elevation of the camera; higher = looking down

# camera_pivot carries yaw only (movement basis reads from it); the 3D camera
# lives in world space and orbits the player using yaw + pitch
camera_pivot = Entity()
camera.parent = scene
camera.fov = 80
mouse.locked = False   # the game opens on the menu; play locks the cursor


def update_camera():
    """Orbit the player at yaw+pitch, pulling in when a wall (or ceiling) blocks.

    Orientation is set directly from yaw+pitch instead of look_at: Ursina's
    look_at measures "up" against the camera's own current up vector, so any
    tiny banking from a fast diagonal mouse move feeds into the next frame and
    compounds until the camera rolls right over. Explicit angles pin roll at 0.
    """
    target = player.world_position + Vec3(0, CAM_TARGET_Y, 0)
    yaw = math.radians(camera_pivot.rotation_y)
    pitch = math.radians(cam_pitch)
    # unit vector from the player out to where the camera should sit
    direction = Vec3(-math.sin(yaw) * math.cos(pitch),
                     math.sin(pitch),
                     -math.cos(yaw) * math.cos(pitch))
    hit = raycast(target, direction, distance=CAM_DIST,
                  ignore=(player,), traverse_target=scene)
    dist = max(hit.distance - 0.3, CAM_MIN_DIST) if hit.hit else CAM_DIST
    camera.world_position = target + direction * dist
    camera.rotation = (cam_pitch, camera_pivot.rotation_y, 0)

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
timer_text = Text(text='', position=(0.62, 0.47), scale=0.9, origin=(1, 0))

# win overlay: dim panel + result text, hidden until the cat is found.
# width spans the full aspect-corrected UI so nothing shows past its edges.
win_panel = Entity(parent=camera.ui, model='quad',
                   scale=(camera.aspect_ratio + 0.5, 1.3, 1),
                   color=color.rgba(0, 0, 0, 0.78), enabled=False, z=0.5)
win_title = Text(text='', parent=camera.ui, origin=(0, 0), position=(0, 0.14),
                 scale=2.4, color=color.lime, enabled=False)
win_stats = Text(text='', parent=camera.ui, origin=(0, 0), position=(0, 0.02),
                 scale=1.1, enabled=False)
win_best = Text(text='', parent=camera.ui, origin=(0, 0), position=(0, -0.06),
                scale=1.0, color=color.rgba(1, 1, 1, 0.8), enabled=False)
win_prompt = Text(text='Press R to play again', parent=camera.ui, origin=(0, 0),
                  position=(0, -0.16), scale=1.0, color=color.yellow, enabled=False)

# HUD shown during play, hidden behind the win overlay
GAMEPLAY_HUD = (instructions, hint_text, credit_text, status_text,
                room_text, timer_text)


# ---------------------------------------------------------------- menu / options

def _menu_button(text, y, on_click, parent):
    return Button(text=text, parent=parent, y=y, scale=(0.34, 0.07),
                  color=color.rgb32(45, 40, 36), highlight_color=color.rgb32(70, 60, 50),
                  on_click=on_click)


menu_root = Entity(parent=camera.ui)
menu_dim = Entity(parent=menu_root, model='quad',
                  scale=(camera.aspect_ratio + 0.5, 1.3, 1),
                  color=color.rgba(0, 0, 0, 0.45), z=0.6)
menu_title = Text(text='Find the Cat', parent=menu_root, origin=(0, 0),
                  position=(0, 0.28), scale=3.2, color=color.rgb32(232, 163, 61))
menu_byline = Text(text='created by Brian Smith', parent=menu_root, origin=(0, 0),
                   position=(0, 0.225), scale=0.85, color=color.rgba(1, 1, 1, 0.65))
menu_credit = Text(text='Cat model by madtrollstudio (CC BY 3.0)', parent=menu_root,
                   origin=(0, 0), position=(0, -0.44), scale=0.6,
                   color=color.rgba(1, 1, 1, 0.5))

options_root = Entity(parent=camera.ui, enabled=False)
options_dim = Entity(parent=options_root, model='quad',
                     scale=(camera.aspect_ratio + 0.5, 1.3, 1),
                     color=color.rgba(0, 0, 0, 0.6), z=0.6)
options_title = Text(text='Options', parent=options_root, origin=(0, 0),
                     position=(0, 0.32), scale=2.0)


def enter_menu():
    global game_state, pause_started
    game_state = 'menu'
    pause_started = time.time()
    mouse.locked = False
    menu_root.enabled = True
    options_root.enabled = False
    for w in GAMEPLAY_HUD:
        w.enabled = False
    for w in (win_panel, win_title, win_stats, win_best, win_prompt):
        w.enabled = False
    if ceiling_entity:
        ceiling_entity.enabled = False
    visible_pose.enabled = False
    menu_play.text = 'Resume' if (start_time and not game_over) else 'Play'


def start_playing(new_house=False):
    global game_state, start_time
    if new_house or game_over or not start_time:
        build_house()
    elif pause_started:
        # don't count time spent in the menu against the player
        start_time += time.time() - pause_started
    game_state = 'playing'
    mouse.locked = True
    menu_root.enabled = False
    options_root.enabled = False
    for w in GAMEPLAY_HUD:
        w.enabled = True
    hint_text.enabled = settings['hints']
    if ceiling_entity:
        ceiling_entity.enabled = True
    visible_pose.enabled = True


def enter_options():
    global game_state
    game_state = 'options'
    menu_root.enabled = False
    options_root.enabled = True


menu_play = _menu_button('Play', 0.12, lambda: start_playing(), menu_root)
menu_new = _menu_button('New house', 0.02, lambda: start_playing(new_house=True), menu_root)
menu_opts = _menu_button('Options', -0.08, enter_options, menu_root)
menu_quit = _menu_button('Quit', -0.18, application.quit, menu_root)


def apply_settings():
    Audio.volume_multiplier = settings['volume']
    window.fullscreen = settings['fullscreen']
    hint_text.enabled = settings['hints'] and game_state == 'playing'
    save_settings()


def _set_sensitivity():
    settings['sensitivity'] = round(opt_sens.value, 2)
    save_settings()


def _set_volume():
    settings['volume'] = round(opt_vol.value, 2)
    apply_settings()


def _toggle(key, button, label):
    settings[key] = not settings[key]
    button.text = f'{label}: {"On" if settings[key] else "Off"}'
    apply_settings()


def _cycle_size():
    global GRID_W, GRID_H
    order = [3, 4, 5]
    settings['house_size'] = order[(order.index(settings['house_size']) + 1) % len(order)]
    GRID_W = GRID_H = settings['house_size']
    opt_size.text = f'House size: {GRID_W}x{GRID_H}'
    save_settings()


opt_sens = Slider(min=0.3, max=2.5, default=settings['sensitivity'], dynamic=True,
                  text='Mouse sensitivity', parent=options_root,
                  position=(-0.22, 0.20), scale=0.9)
opt_sens.on_value_changed = _set_sensitivity
opt_vol = Slider(min=0.0, max=1.0, default=settings['volume'], dynamic=True,
                 text='Volume', parent=options_root,
                 position=(-0.22, 0.11), scale=0.9)
opt_vol.on_value_changed = _set_volume
opt_invert = _menu_button(f'Invert Y: {"On" if settings["invert_y"] else "Off"}',
                          0.0, lambda: _toggle('invert_y', opt_invert, 'Invert Y'),
                          options_root)
opt_full = _menu_button(f'Fullscreen: {"On" if settings["fullscreen"] else "Off"}',
                        -0.09, lambda: _toggle('fullscreen', opt_full, 'Fullscreen'),
                        options_root)
opt_hints = _menu_button(f'Hint text: {"On" if settings["hints"] else "Off"}',
                         -0.18, lambda: _toggle('hints', opt_hints, 'Hint text'),
                         options_root)
opt_size = _menu_button(f'House size: {settings["house_size"]}x{settings["house_size"]}',
                        -0.27, _cycle_size, options_root)
opt_size_note = Text(text='(house size applies to the next new house)',
                     parent=options_root, origin=(0, 0), position=(0, -0.335),
                     scale=0.62, color=color.rgba(1, 1, 1, 0.55))
opt_back = _menu_button('Back', -0.41, enter_menu, options_root)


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
        if game_state == 'playing':
            enter_menu()
        elif game_state == 'options':
            enter_menu()
        elif start_time and not game_over:
            start_playing()       # Esc in menu resumes an active round
        return
    if game_state != 'playing':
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
        global searches
        searches += 1
        spot.searched = True
        spot.color = color.rgb32(120, 120, 120)
        if spot.has_cat:
            win(spot)
        else:
            message.text = 'Nothing here...'
            message.color = color.yellow


def win(spot):
    global game_over, finish_time, best_time, jump_active, jump_t, jump_from, jump_to
    # the cat hides *inside* the furniture, so pop it out toward the player on
    # reveal - otherwise you'd never actually see it
    away = Vec3(player.x - spot.x, 0, player.z - spot.z)
    if away.length() < 0.01:
        away = Vec3(0, 0, 1)
    away = away.normalized() * (getattr(spot, 'footprint', 1.0) / 2 + 0.5)
    reveal_y = 0.02
    start_pos = Vec3(spot.x + away.x, reveal_y, spot.z + away.z)
    cat.position = start_pos
    cat.look_at(Vec3(player.x, reveal_y, player.z))
    cat.scale = 0
    cat.enabled = True

    # leap into the player's arms: land just in front of them at chest height
    to_player = Vec3(player.x - start_pos.x, 0, player.z - start_pos.z)
    if to_player.length() < 0.01:
        to_player = Vec3(0, 0, 1)
    to_player = to_player.normalized()
    jump_from = start_pos
    jump_to = Vec3(player.x - to_player.x * 0.65, 0.95, player.z - to_player.z * 0.65)
    jump_t = 0.0
    jump_active = True

    # the scale-up pop stays on Entity.animate() (a single call, proven
    # reliable); the leap itself is driven per-frame in update() instead of
    # animate_position(), for the same reason - see the note by JUMP_DURATION.
    cat.animate_scale(CAT_SCALE, duration=JUMP_DURATION, curve=curve.out_elastic)
    show_pose(celebrate_pose)   # the owner throws their arms up as the cat leaps in
    Audio('assets/audio/purr_found', autoplay=True, auto_destroy=True)

    game_over = True
    hint_text.text = ''
    message.text = ''

    finish_time = time.time() - start_time
    is_record = best_time is None or finish_time < best_time
    if is_record:
        best_time = finish_time
        save_best(best_time)

    win_title.text = 'Found your cat!'
    win_stats.text = (f'{fmt_time(finish_time)}  in  {searches} '
                      f'search{"" if searches == 1 else "es"}')
    win_best.text = ('New best time!' if is_record
                     else f'Best: {fmt_time(best_time)}')
    win_best.color = color.lime if is_record else color.rgba(1, 1, 1, 0.8)
    for w in GAMEPLAY_HUD:
        w.enabled = False
    for w in (win_panel, win_title, win_stats, win_best, win_prompt):
        w.enabled = True


def show_pose(pose):
    global visible_pose
    if visible_pose is not pose:
        visible_pose.enabled = False
        pose.enabled = True
        visible_pose = pose


def menu_backdrop_camera():
    """Slow dollhouse orbit above the (ceiling-less) house behind the menus."""
    global menu_orbit
    menu_orbit += time.dt * 9      # degrees per second
    cx = GRID_W * ROOM / 2
    cz = GRID_H * ROOM / 2
    radius = GRID_W * ROOM * 0.85
    height = GRID_W * ROOM * 0.72
    a = math.radians(menu_orbit)
    camera.world_position = Vec3(cx + math.sin(a) * radius, height,
                                 cz + math.cos(a) * radius)
    pitch = math.degrees(math.atan2(height, radius))
    camera.rotation = (pitch, menu_orbit + 180, 0)


def update():
    if game_state != 'playing':
        menu_backdrop_camera()
        return

    global jump_active, jump_t
    if jump_active:
        jump_t += time.dt / JUMP_DURATION
        if jump_t >= 1.0:
            cat.position = jump_to
            jump_active = False
        else:
            t = curve.out_quad(jump_t)   # decelerate into the landing
            arc = math.sin(jump_t * math.pi) * JUMP_ARC_HEIGHT
            cat.position = (
                lerp(jump_from.x, jump_to.x, t),
                lerp(jump_from.y, jump_to.y, t) + arc,
                lerp(jump_from.z, jump_to.z, t),
            )
            cat.look_at(Vec3(player.x, cat.y, player.z))

    if not game_over:
        global cam_pitch
        # cap per-frame look deltas: refocusing the window or re-locking the
        # cursor can report one giant velocity spike that slews the view wildly
        sens = settings['sensitivity']
        mvx = clamp(mouse.velocity[0], -0.2, 0.2) * sens
        mvy = clamp(mouse.velocity[1], -0.2, 0.2) * sens
        if settings['invert_y']:
            mvy = -mvy
        camera_pivot.rotation_y += mvx * 40
        # mouse up = look up: raising the mouse lowers the camera's elevation
        cam_pitch = clamp(cam_pitch - mvy * 40,
                          CAM_PITCH_MIN, CAM_PITCH_MAX)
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

        elapsed = fmt_time(time.time() - start_time)
        readout = f'{elapsed}   searched: {searches}'
        if timer_text.text != readout:
            timer_text.text = readout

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
            update_meow(dist)
    else:
        hint_text.text = 'Press R to search a new house'


def update_meow(dist):
    """Play a periodic meow, panned toward the cat and louder as you approach."""
    global next_meow
    if time.time() < next_meow:
        return

    # closer -> louder, with a gentle falloff, and silent past MEOW_MAX_DIST
    nearness = clamp(1 - dist / MEOW_MAX_DIST, 0, 1)
    volume = 0.15 + 0.85 * nearness ** 1.5

    # pan by where the cat sits relative to the way the camera faces:
    # +balance = to your right, -balance = to your left
    to_cat = math.atan2(cat.x - player.x, cat.z - player.z)
    facing = math.radians(camera_pivot.rotation_y)
    rel = math.atan2(math.sin(to_cat - facing), math.cos(to_cat - facing))
    balance = clamp(math.sin(rel) * 0.5, -0.5, 0.5)

    m = Audio(random.choice(MEOW_FILES), autoplay=False, auto_destroy=True)
    m.volume = volume
    m.balance = balance
    m.play()

    # call again sooner the closer you are: ~1.2s near, ~5s far
    next_meow = time.time() + 1.2 + 4.0 * (1 - nearness)


best_time = load_best()
GRID_W = GRID_H = settings['house_size']
apply_settings()
build_house()
start_time = 0            # no round underway until the player hits Play
enter_menu()

# hidden debug hooks, active in both source and the packaged exe (whose window
# we can't otherwise inspect):
#   FTC_SHOT=<prefix>        screenshot after FTC_SHOT_DELAY seconds
#   FTC_AUTOPLAY=1           click Play and take a few steps, so the screenshot
#                            shows actual gameplay instead of the menu
#   FTC_QUIT=1               quit after the screenshot
if os.environ.get('FTC_SHOT'):
    from ursina import invoke as _invoke
    _delay = float(os.environ.get('FTC_SHOT_DELAY', '3'))

    if os.environ.get('FTC_AUTOPLAY'):
        def _autoplay():
            menu_play.on_click()
            camera_pivot.rotation_y = 25
            held_keys['w'] = 1
        def _autostop():
            held_keys['w'] = 0
        _invoke(_autoplay, delay=max(_delay - 1.4, 0.2))
        _invoke(_autostop, delay=max(_delay - 0.3, 0.5))

    def _debug_shot():
        base.screenshot(namePrefix=os.environ['FTC_SHOT'], defaultFilename=0)
        print('FTC SHOT')
    _invoke(_debug_shot, delay=_delay)
    if os.environ.get('FTC_QUIT'):
        _invoke(application.quit, delay=_delay + 0.5)

app.run()
