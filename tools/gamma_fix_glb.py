"""Gamma-encode baseColorFactor in GLB files for fixed-function rendering.

Blender exports material colors in linear space, which is correct for PBR
renderers that convert to sRGB at display time. Panda3D's fixed-function
pipeline (what Ursina uses without simplepbr) displays them raw, so linear
0.116 shows as near-black instead of the intended mid-tone. This bakes the
sRGB encode (c^(1/2.2)) into the files themselves.

Usage:  python tools/gamma_fix_glb.py <file-or-dir> [...]
Idempotence guard: files are tagged in asset.extras so re-running is a no-op.
"""
import json
import struct
import sys
from pathlib import Path

GAMMA = 1 / 2.2
TAG = 'gamma_encoded'


def fix(path: Path) -> bool:
    data = path.read_bytes()
    magic, version, _ = struct.unpack('<4sII', data[:12])
    assert magic == b'glTF', path
    json_len, json_type = struct.unpack('<II', data[12:20])
    assert json_type == 0x4E4F534A  # 'JSON'
    gltf = json.loads(data[20:20 + json_len])
    rest = data[20 + json_len:]     # BIN chunk(s), byte-identical passthrough

    extras = gltf.setdefault('asset', {}).setdefault('extras', {})
    if extras.get(TAG):
        return False
    changed = False
    for mat in gltf.get('materials', []):
        pbr = mat.get('pbrMetallicRoughness')
        if pbr and 'baseColorFactor' in pbr:
            r, g, b, a = pbr['baseColorFactor']
            pbr['baseColorFactor'] = [r ** GAMMA, g ** GAMMA, b ** GAMMA, a]
            changed = True
    if not changed:
        return False
    extras[TAG] = True

    payload = json.dumps(gltf, separators=(',', ':')).encode()
    payload += b' ' * (-len(payload) % 4)   # 4-byte alignment per spec
    total = 12 + 8 + len(payload) + len(rest)
    out = struct.pack('<4sII', b'glTF', version, total)
    out += struct.pack('<II', len(payload), json_type) + payload + rest
    path.write_bytes(out)
    return True


def main():
    targets = []
    for arg in sys.argv[1:]:
        p = Path(arg)
        targets += sorted(p.rglob('*.glb')) if p.is_dir() else [p]
    for p in targets:
        print(f'{"fixed " if fix(p) else "skip  "}{p}')


if __name__ == '__main__':
    main()
