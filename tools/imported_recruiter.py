"""Publish the in-game Recruiter preview or finish a disposable-slot Bank request after exit."""

import argparse
import hashlib
import os
from pathlib import Path
import sys

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "tools"))

from d5lib import recruiter


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "command", choices=("check", "preview", "trial", "finish", "recover")
    )
    ap.add_argument("--kit", type=Path, default=KIT)
    ap.add_argument(
        "--save", type=Path, help="Only the requested test slot, 010 through 019"
    )
    a = ap.parse_args(argv)
    if a.command in ("trial", "finish", "recover") and os.name != "posix":
        ap.error("Managed Bank trials require POSIX file locks. Use the Character Bank page instead.")
    kit = a.kit.resolve()
    root = kit / "state" / "recruiter"
    request = kit.parent / recruiter.TICKET
    output = kit.parent / recruiter.FILE
    trial = kit.parent / "d5recruit.trial"
    if a.command != "check":
        from unit_bank import game_running

        if game_running():
            raise RuntimeError(
                "Close Disgaea 5 first. No transfer can run while the game is open."
            )
    if a.command == "recover":
        from d5lib import bankjournal

        if trial.exists():
            recruiter.publish(trial, b"disabled\n")
        bankjournal.recover(root)
        print("Journal reconciled. Refresh the preview before starting the game.")
        return
    profile, fs, rows, revision = recruiter.installed(kit)
    print(
        f"{profile}: {len(rows)} characters and {sum(len(r['aliases']) for r in rows)} outfits"
    )
    if root.exists():
        from d5lib import recruitbank

        available = recruitbank.available(root)
    else:
        available = {}
    data = recruiter.encode(rows, revision, available)
    if a.command == "check":
        print("Catalogue validated", revision)
        return
    art = None
    if a.command in ("preview", "trial") and fs is not None:
        art = recruiter.art_bytes(rows, fs, revision)
    if a.command in ("trial", "finish"):
        if not a.save or a.save.is_symlink() or not a.save.is_file():
            ap.error("Select the matching disposable save with --save")
        save = a.save.resolve()
        if save.name not in {f"Save_{i:03}.sav" for i in range(10, 20)}:
            ap.error("Only disposable slots 010 through 019 are supported")
        db = kit.parent / "Data" / "Database" / "Database_0.dat"
        digest = hashlib.sha256(save.read_bytes()).hexdigest()
    if a.command == "finish":
        from d5lib import recruitbank, savegame
        from unit_bank import game_char_names, char_names, skill_ids, game_running

        if not request.is_file() or request.is_symlink() or output.read_bytes() != data:
            raise ValueError("Missing request or stale catalogue. Nothing was moved.")
        fields = request.read_text().split()
        if len(fields) != 8 or fields[2] != digest:
            raise ValueError("The selected save changed after this request")
        companion = Path(str(save) + ".d5learn.json")
        paths = [str(save)] + ([str(companion)] if companion.exists() else [])
        backup = savegame.backup(paths, str(kit), "recruiter_" + digest[:12])
        print("Pre-transfer backup", backup)
        installed, vanilla, skills = (
            char_names(db),
            game_char_names(str(kit.parent), str(kit)),
            skill_ids(db),
        )
        if game_running() or not skills:
            raise RuntimeError("Game running or skill mapping unavailable")
        recruiter.publish(trial, b"disabled\n")
        recruitbank.apply(
            root, save, request, revision, rows, installed, vanilla, skills
        )
        data = recruiter.encode(rows, revision, recruitbank.available(root))
        print("Transfer verified. Reload the same numbered save.")
    elif request.exists():
        raise ValueError("Resolve the pending Bank request before refreshing")
    if trial.exists():
        recruiter.publish(trial, b"disabled\n")
    if a.command == "trial":
        import json
        from d5lib import savegame

        savegame.Save(str(save))
        ipath = root / "ownership.json"
        if ipath.exists() and json.loads(ipath.read_bytes()).get("save_path") != str(
            save
        ):
            raise ValueError("The Bank is pinned to another save")
        slot = int(save.stem[-3:])
        token = f"{slot} {digest} {hashlib.sha256(data).hexdigest()} {hashlib.sha256(db.read_bytes()).hexdigest()}\n"
        if game_running():
            raise RuntimeError("Close the game before starting a trial")
    recruiter.publish(output, data)
    if art is not None:
        recruiter.publish(kit.parent / recruiter.ART, art)
    if a.command == "trial":
        recruiter.publish(trial, token.encode("ascii"))
    print("Published", output)


if __name__ == "__main__":
    main()
