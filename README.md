# Find the Cat

A third-person 3D game where a house is procedurally generated every round and
your cat is hiding in one of the furniture pieces. Search cupboards, beds, sofas
and bathtubs until you find them.

Built in Python with the [Ursina](https://www.ursinaengine.org/) engine.

![Gameplay](docs/images/gameplay.jpg)

## Features

- **A new house every round.** Room layout, doorways, room types and furniture
  placement are all generated fresh. Press <kbd>R</kbd> for a new one.
- **Rooms that read like a real home.** Each room is assigned a type — kitchen,
  bathroom, bedroom, living room, study — and furnishes itself from its own
  catalogue. A bedroom always gets a bed, a bathroom always gets a toilet, sink
  and a bath or shower. Exactly one kitchen and one bathroom per house, and the
  room you're standing in is named on screen.
- **Furniture that sits where furniture goes.** Pieces are placed flat against
  walls facing into the room rather than scattered across the floor, doorways
  are kept clear, and small props like kettles and lamps are set on top of the
  counters and tables rather than on the ground.
- **Hear the cat.** It meows on its own, panned left/right toward wherever it's
  hiding and louder as you get closer, so you can home in by ear. There's still a
  warmer/colder readout as a backup.
- **Completely hidden until found.** The cat stays invisible the entire round —
  no peeking, no visual tell. Search the right piece and it leaps out in an arc
  toward you, growing in with a bouncy scale-up as it flies, while your
  character throws their arms up and a purr plays.
- **Timed, with a best score.** A clock and search counter run each round; finding
  the cat shows your time and how many pieces you checked, and your fastest find is
  saved between sessions.
- **A proper menu.** The game opens on a title screen over a slowly orbiting
  dollhouse view of the generated house. Options cover mouse sensitivity, invert Y,
  volume, fullscreen, hint text on/off, and house size (3×3 up to 5×5) — all saved
  between sessions. <kbd>Esc</kbd> pauses to the menu without losing your round
  (the timer stops counting while paused).
- **Guaranteed-connected layout.** Doorways are generated from a random spanning
  tree, so every room is always reachable, with extra doors added for loops so it
  doesn't feel like a maze.
- **An animated character.** Separate walk and run cycles plus idle, driven by
  distance travelled rather than a timer so the feet stay planted at any speed.
  Full mouse-look (including up/down), and the camera pulls in when a wall or the
  ceiling would otherwise block your view.

## Download and play (Windows)

Grab the latest **`FindTheCat.exe`** from the
[Releases page](https://github.com/druboni/find-the-cat/releases/latest) and
double-click it. It's a single self-contained file — no Python, no install. The
first launch takes a few seconds while it unpacks itself.

## Running from source

Requires Python 3.11 (Panda3D, which Ursina builds on, has no wheels for 3.14
yet).

```bash
git clone https://github.com/druboni/find-the-cat.git
cd find-the-cat

py -3.11 -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
venv\Scripts\python.exe main.py
```

On macOS or Linux use `python3.11 -m venv venv` and `venv/bin/python`.

## Building the .exe yourself

```bash
venv\Scripts\python.exe -m pip install pyinstaller
venv\Scripts\python.exe tools\build_exe.py
```

This produces a single `dist\FindTheCat.exe` with every asset bundled in. See
[tools/build_exe.py](tools/build_exe.py) for how the Ursina/Panda3D data files
are collected.

## Controls

| Key | Action |
| --- | --- |
| <kbd>W</kbd><kbd>A</kbd><kbd>S</kbd><kbd>D</kbd> | Move |
| <kbd>Shift</kbd> | Sprint |
| Mouse | Look / orbit camera (up, down and around) |
| <kbd>E</kbd> | Search nearby furniture |
| <kbd>R</kbd> | Generate a new house / play again |
| <kbd>Esc</kbd> | Release the mouse cursor |

## Screenshots

Every room type gets its own flooring and furniture set — tile for the kitchen
and bathroom, wood planks elsewhere:

![House layout](docs/images/layout.jpg)

The cat hides *inside* a piece of furniture and pops out when you find it:

![Found the cat](docs/images/found.jpg)

## How it works

**House generation** — the 3×3 grid of rooms is connected using a union-find
spanning tree over the possible doorways, which guarantees every room is
reachable. Extra doorways are then added at ~35% probability to create loops,
because a pure spanning tree plays like a maze.

**Room types** — one kitchen and one bathroom are always placed, and the
remaining rooms are drawn from bedroom / living room / study. Each type has a
catalogue split into *required* groups (guaranteed — a bathroom always gets a
toilet), *optional* large pieces, and small props.

**Furniture placement** — pieces are laid against walls rather than dropped at
random points. Each wall keeps a list of free intervals, doorways are carved out
of it with clearance either side, and every piece reserves the span it occupies
so nothing overlaps. Models in this pack face −Z, so each wall has a fixed
rotation that turns a piece's front into the room. Small props are then set on
top of any counter or table that got placed, using its measured height.

**Spawning** — the player is placed by testing candidate points against the
radius of every prop actually placed, so you never start inside the furniture.
Verified over 50 generated houses: worst-case clearance 1.05 units against a
player radius of 0.45.

**Character animation** — this one needed a workaround. The character models
ship rigged and animated, but Panda3D's skinning pipeline mangles these
particular rigs, rendering the mesh as exploded triangles under both
`panda3d-gltf` and `gltf2bam`. Rather than fight it, the walk and run cycles are
**pre-baked in Blender into 12 static posed meshes each** plus an idle pose,
which the game flipbooks at runtime. No skinning involved, and the animation
still plays.

The flipbook is advanced by **distance travelled, not by a timer**. Driving it
off a fixed frame rate makes the feet slide whenever the animation cadence and
the movement speed disagree; tying the cycle to ground covered keeps them
planted at any speed, and makes the walk/run switch seamless.

**Assets** — the furniture pack ships as FBX, which Panda3D cannot load, so all
126 models were batch-converted to glTF with headless Blender.

**Two more non-obvious fixes, both specific to how this renders:**

- *The character looked dark/near-black.* Blender exports material colors in
  linear space, correct for a PBR renderer that gamma-corrects at display time.
  Ursina, without `simplepbr`, uses Panda3D's fixed-function pipeline instead,
  which displays those values raw — a mid-tone shirt color like linear 0.116
  shows as near-black. `tools/gamma_fix_glb.py` bakes the sRGB encode
  (`c^(1/2.2)`) into the baked pose `.glb` files themselves.
- *Walls had no texture in the packaged exe, but were fine from source.* A
  PyInstaller onefile exe unpacks to a temp folder (`sys._MEIPASS`) at launch,
  not to the folder the exe lives in, so `main.py` points Ursina's asset loader
  there. But Ursina's `texture_importer` module builds its own search-path list
  once, at import time — before that override ever runs — and that stale list
  is what the `texture=` kwarg actually searches (model loading takes a
  different, lazy path, which is why furniture rendered fine while flat wall
  textures silently failed). The fix rebuilds `texture_importer.folders`
  immediately after overriding `asset_folder`.

**The cat's reveal** went through two designs. The first chained two
`animate_y()` calls — an up-hop, then a second call scheduled with `delay=...`
for the down-bounce. Under normal play this looked fine, but stress-testing it
back-to-back with screenshot capture (I/O-heavy, so it stalls frames) showed
the second call would sometimes take anywhere from ~0.6s to 2+ seconds to
settle, occasionally appearing to never fire at all within a test's
observation window. `Entity.animate()` handles a `delay` by deferring the
*entire call* through `invoke()`, so a slow or skipped frame around that
boundary can leave the hop parked mid-air.

The current version doesn't use `Entity.animate()` for position at all. The
cat now leaps in an arc from its hiding spot to the player — advanced by hand
in `update()` every frame (`jump_t`, `jump_from`, `jump_to`; horizontal motion
eased with `curve.out_quad`, height following a `sin(t·π)` arc on top),
avoiding the whole class of bug above since there's no second call to schedule
badly. The scale-up pop stays on a single `animate_scale()` call, which was
never the problem — only *chained, delayed* calls were.

The player's pose switches to a one-off frame baked from the "jump" action
(arms thrown up) for the reveal. Landing position is tuned by eye against the
game's own follow camera, not a bone attachment (the baked poses have no
skeleton to attach to) — `jump_to`'s height and forward offset in `win()` are
the two numbers to nudge if a different character pose changes where the
hands actually are.

## Credits and licensing

The game code is MIT licensed (see [LICENSE](LICENSE)).

The bundled art assets are **not** covered by that license — they are
individually licensed CC0 or CC BY. Full details in [CREDITS.md](CREDITS.md).

One asset carries an attribution requirement: the **cat model by
madtrollstudio** is CC BY 3.0, credited in `CREDITS.md` and on-screen in-game.
If you fork or redistribute this, that credit needs to stay.
