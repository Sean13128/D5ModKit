"""QUESTNAMES1: stage the installed unique packs with kind_gender reduced to the gender digit.

Copies every pack whose characters/unique.json marks it a unique and whose char.dat rows carry a generic kind
(11/12/13/21/22), changing ONLY those rows' kind_gender (nativeimports.unique_kind_gender, the importer's own rule).
Everything else in the pack is copied byte for byte, so rebuilt packs keep what other lanes put in them (specials).

    python tools/questnames_stage.py <installed mods> <out dir>
"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from d5lib.nativeimports import unique_kind_gender   # noqa: E402


def stage(mods, out):
    mods, out = Path(mods), Path(out)
    changed = []
    for pack in sorted(mods.iterdir()):
        patch = pack / 'patches' / 'db' / 'char.dat.json'
        if not (pack / 'patches' / 'characters' / 'unique.json').exists() or not patch.exists():
            continue
        data = json.loads(patch.read_text())
        rows = [r for r in data.get('added', []) if int(r['kind_gender']) not in (1, 2)]
        if not rows:
            continue
        for r in rows:
            r['kind_gender'] = unique_kind_gender(r['kind_gender'])
        shutil.copytree(pack, out / pack.name)
        (out / pack.name / 'patches' / 'db' / 'char.dat.json').write_text(
            dump_like(patch, data))
        changed.append(pack.name)
    return changed


def dump_like(path, data):
    """re-serialise in the file's own style (compact or indented) so the diff is the one field"""
    raw = path.read_text()
    kw = dict(indent=1) if raw.startswith('{\n') else dict(separators=(', ', ': '))
    text = json.dumps(data, **kw)
    return text + ('\n' if raw.endswith('\n') else '')


if __name__ == '__main__':
    done = stage(sys.argv[1], sys.argv[2])
    print(len(done), 'packs staged')
