"""Add the D1C shared block-1 scene poses to built D1C humanoid rig packs (D1CPOSES1, offline).

    python tools/d1c_scene_poses.py PACK_DIR [PACK_DIR ...] [--dry-run]

The importer does this itself (``--d1c-scene-poses``, default on; ``d5lib.d1crig.add_scene_poses``).  This tool
applies the same step to packs that were built before it existed, in place, so the rest of each pack stays
byte-identical: banks N and N+1 named in ``mod.json source_import.d1c_rig.sprite`` get the D1C block-1 poses of
``d1crig.scene_plan``; ``d1c_rig.scene_poses`` lists the bank ids added, ``scene_pose_source`` the D1C id behind a
remapped one, ``scene_family_map`` the D1C family -> D5 family the scene converter plays, and
``importer_options.d1c_scene_poses`` is set.  A pack
that is not a rig pack (no ``d1c_rig``), or already has its scene poses, is skipped with the reason.  Work on a
copy: never point this at the installed mods.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from d5lib import anm, d1crig, lzs                      # noqa: E402

BANK_DIR = Path('files/Anime/ANM_HI_JP.dat')


def shared_block():
    from d5lib.importers import d1c_art
    return next(b for b in d1c_art.source().pack().blocks if b.id == 1)


def apply(pack: Path, block, dry_run=False) -> dict:
    mj = pack / 'mod.json'
    doc = json.loads(mj.read_text())
    si = doc.get('source_import') or {}
    rig = si.get('d1c_rig')
    if not rig:
        return dict(pack=pack.name, done=False, why='not a D1C humanoid rig pack (no source_import.d1c_rig)')
    if rig.get('scene_poses'):
        return dict(pack=pack.name, done=False, why='scene poses already present')
    phys = int(rig['sprite'])
    out = {}
    for n in (phys, phys + 1):
        f = pack / BANK_DIR / f'anm{n:05d}.lzs'
        if not f.is_file():
            if n == phys:
                return dict(pack=pack.name, done=False, why=f'bank {f.name} missing')
            continue
        ref = f.read_bytes()
        bank = anm.load(str(f))
        plan = d1crig.add_scene_poses(bank, block)
        raw = bank.to_bytes()
        anm.parse(raw)                                   # proves the bank serialises
        if ref[:4] in (b'dat\0', b'pac\0'):
            raw = anm.lzs_compress(raw, lzs.header_ext(ref))
        out[f] = (raw, plan)
    plan = next(iter(out.values()))[1]
    ids = sorted(plan['copy'].values())
    fmap = {str(k): v for k, v in plan['family_map'].items()}
    if not dry_run:
        for f, (raw, _) in out.items():
            f.write_bytes(raw)
        rig['scene_poses'] = ids
        rig['scene_pose_source'] = {str(v): k for k, v in plan['copy'].items() if k != v}
        rig['scene_family_map'] = fmap
        rig['animations'] = rig.get('animations', 0) + len(ids)
        si.setdefault('importer_options', {})['d1c_scene_poses'] = True
        mj.write_text(json.dumps(doc, indent=2, ensure_ascii=False))
    return dict(pack=pack.name, done=True, banks=[f.name for f in out], scene_poses=ids, scene_family_map=fmap)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('packs', nargs='+', type=Path)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args(argv)
    block = shared_block()
    res = [apply(p, block, args.dry_run) for p in args.packs]
    print(json.dumps(res, indent=1))
    ok = ('scene poses already present', 'not a D1C humanoid rig pack (no source_import.d1c_rig)')
    return 0 if all(r['done'] or r['why'] in ok for r in res) else 1


if __name__ == '__main__':
    sys.exit(main())
