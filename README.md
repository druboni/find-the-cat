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
  bathroom, bedroom, living room, study — and gets furniture and flooring to
  match. Exactly one kitchen and one bathroom per house.
- **Warmer / colder hints.** A proximity readout tells you roughly how close you
  are, so a nine-room house doesn't turn into pure brute force.
- **Guaranteed-connected layout.** Doorways are generated from a random spanning
  tree, so every room is always reachable, with extra doors added for loops so it
  doesn't feel like a maze.
- **An animated character.** Separate walk and run cycles plus idle, driven by
  distance travelled rather than a timer so the feet stay planted at any speed.
  The camera pulls in when a wall would otherwise block your view.

## Running it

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

## Controls

| Key | Action |
| --- | --- |
| <kbd>W</kbd><kbd>A</kbd><kbd>S</kbd><kbd>D</kbd> | Move |
| <kbd>Shift</kbd> | Sprint |
| Mouse | Look / orbit camera |
| <kbd>E</kbd> | Search nearby furniture |
| <kbd>R</kbd> | Generate a new house |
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
remaining rooms are drawn from bedroom / living room / study. Each type carries
its own list of searchable "hiding" furniture and non-searchable decor, so a
kitchen fills with cupboards and a fridge rather than beds.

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

## Credits and licensing

The game code is MIT licensed (see [LICENSE](LICENSE)).

The bundled art assets are **not** covered by that license — they are
individually licensed CC0 or CC BY. Full details in [CREDITS.md](CREDITS.md).

One asset carries an attribution requirement: the **cat model by
madtrollstudio** is CC BY 3.0, credited in `CREDITS.md` and on-screen in-game.
If you fork or redistribute this, that credit needs to stay.
