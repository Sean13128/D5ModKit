"""Stage one character-bank operation on a disposable save copy.

Mutations are delegated to guarded unit_bank functions. Scratch files are
confined to the save copy's parent and removed before returning.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from d5lib import modsys, savegame, unitbank
from tools import unit_bank


def _identity(row, installed):
    try:
        base = int(row["id"])
        slot = int(row["slot"])
        outfits = sorted({int(value) for value in row.get("outfits", [])})
    except (KeyError, TypeError, ValueError) as ex:
        raise unit_bank.Refused(f"catalogue identity is invalid: {ex}")
    if base not in installed:
        raise unit_bank.Refused(f"class {base} is not in the installed char.dat")
    missing = [cid for cid in outfits if cid not in installed]
    if missing:
        raise unit_bank.Refused(f"catalogue outfits are not installed: {missing}")
    if base in outfits:
        raise unit_bank.Refused(f"class {base} is listed as its own outfit")
    if slot < 0 or slot >= savegame.QUEST_SLOTS:
        raise unit_bank.Refused(
            f"quest progress slot {slot} is outside the save's quest table"
        )
    return base, slot, outfits


def _check_companion(path, skill_ids):
    sidecar = Path(str(path) + unit_bank.SIDECAR_SUFFIX)
    if not sidecar.exists():
        return None
    doc, why = unit_bank.companion(path)
    if doc is None or why:
        raise unit_bank.Refused(
            f"the save's learned-evility sidecar is unusable ({why or 'unknown error'})"
        )
    if skill_ids is None:
        raise unit_bank.Refused(
            "Skill.dat ids are required to validate the learned-evility sidecar"
        )
    if unit_bank.learned is None:
        raise unit_bank.Refused("this kit cannot validate learned-evility sidecars")
    ok, problems, _quarantine = unit_bank.learned.sidecar_validate(
        doc, str(path), skill_ids
    )
    if not ok:
        raise unit_bank.Refused(
            "the save's learned-evility sidecar does not validate: "
            + "; ".join(problems)
        )
    return doc


def _completed(save, slot):
    if not save.quest_state(slot)[0]:
        raise unit_bank.Refused(f"recruit quest progress slot {slot} is not completed")


def _present(save, base, outfits):
    return [u for u in save.units() if u.cls in {base, *outfits}]


def _verify_readback(path):
    save = savegame.Save(str(path))
    bad = unitbank.verify(save)
    if bad:
        raise unit_bank.Refused(
            "staged save does not verify after readback: " + "; ".join(bad)
        )
    return save


def stage(save_path, row, serial, withdrawing, installed, vanilla, skill_ids):
    """Deposit a base character or restore its bank document on a temporary save.

    For a deposit, serial is the exact unit serial and withdrawing is None;
    return the one-unit bank document bytes. For a withdrawal, serial must be
    zero and withdrawing is the bank document bytes; return None.
    installed and vanilla map class IDs to names. skill_ids is the ordered
    installed Skill.dat ID list used to validate learned sidecars.
    """
    path = Path(save_path)
    if not path.is_file():
        raise unit_bank.Refused(f"temporary save copy does not exist: {path}")
    if unit_bank.under_live(path):
        raise unit_bank.Refused(
            "bank staging requires a temporary save copy outside the live save folder"
        )
    resolved = path.resolve()
    managed = [
        Path(folder).resolve() for _, folder in savegame.save_roots(modsys.KIT_DIR)[1:]
    ]
    if any(resolved == folder or folder in resolved.parents for folder in managed):
        raise unit_bank.Refused(
            "bank staging requires a temporary save copy outside kit profile save folders"
        )
    installed = {int(k): str(v) for k, v in installed.items()}
    vanilla = {int(k): str(v) for k, v in vanilla.items()}
    base, quest_slot, outfits = _identity(row, installed)
    save = savegame.Save(str(path))
    _completed(save, quest_slot)
    companion = _check_companion(path, skill_ids)
    candidates = _present(save, base, outfits)

    if withdrawing is None:
        serial = int(serial)
        if serial <= 0:
            raise unit_bank.Refused(
                "deposit requires the selected unit's positive save serial"
            )
        if len(candidates) != 1:
            raise unit_bank.Refused(
                f"expected one representative of character class {base}; found {len(candidates)}"
            )
        unit = candidates[0]
        if unit.slot >= save.army_count:
            raise unit_bank.Refused("a character in the reserve cannot be deposited")
        if save.army_count <= 1:
            raise unit_bank.Refused("the last army member cannot be deposited")
        if unit.serial != serial:
            raise unit_bank.Refused(
                f"selected serial {serial} does not identify the class {base} unit in the save"
            )
        with tempfile.TemporaryDirectory(
            prefix=".d5bank-stage-", dir=str(path.parent)
        ) as scratch:
            out, _entry = unit_bank.export(
                str(path),
                str(unit.slot),
                scratch,
                vanilla,
                move=True,
                live=False,
                serial=serial,
            )
            data = Path(out).read_bytes()
            entry = unit_bank.check_doc(json.loads(data), "staged bank document")
            if int(entry["class"]) != unit.cls:
                raise unit_bank.Refused(
                    f"deposit produced class {entry['class']}, expected {unit.cls}"
                )
        after = _verify_readback(path)
        if _present(after, base, outfits):
            raise unit_bank.Refused(
                "deposit readback still contains this character or one of its outfits"
            )
        if companion is not None:
            _check_companion(path, skill_ids)
        return data

    if int(serial) != 0:
        raise unit_bank.Refused(
            "withdrawal requires serial 0; the save assigns a fresh serial"
        )
    try:
        raw_doc = json.loads(bytes(withdrawing).decode("utf-8"))
        entry = unit_bank.check_doc(raw_doc, "bank document")
    except (TypeError, UnicodeDecodeError, ValueError) as ex:
        raise unit_bank.Refused(f"bank document is invalid: {ex}") from ex
    bank_class = int(entry["class"])
    if bank_class not in {base, *outfits}:
        raise unit_bank.Refused(
            f"bank document contains class {bank_class}, outside catalogue identity {base} and its outfits"
        )
    if candidates:
        forms = ", ".join(
            f"{u.name} (class {u.cls}, slot {u.slot})" for u in candidates
        )
        raise unit_bank.Refused(
            f"this save already holds this character or an alternate outfit: {forms}"
        )
    carries_learning = bool(
        entry.get("learned_extra") or entry.get("learned_quarantine")
    )
    if carries_learning and not skill_ids:
        raise unit_bank.Refused(
            "Skill.dat ids are required to restore this unit's learned evilities"
        )
    with tempfile.TemporaryDirectory(
        prefix=".d5bank-stage-", dir=str(path.parent)
    ) as scratch:
        bank_file = Path(scratch) / "unit.d5unit.json"
        bank_file.write_bytes(bytes(withdrawing))
        result, _entry = unit_bank.import_(
            str(bank_file),
            str(path),
            installed,
            vanilla,
            move=False,
            skill_ids=skill_ids,
            live=False,
        )
        if carries_learning and "companion" not in result:
            raise unit_bank.Refused(
                "withdrawal did not restore the unit's learned-evility companion"
            )
    after = _verify_readback(path)
    got = _present(after, base, outfits)
    if len(got) != 1 or got[0].cls != bank_class:
        raise unit_bank.Refused(
            "withdrawal readback does not contain exactly the selected catalogue form"
        )
    if companion is not None or carries_learning:
        _check_companion(path, skill_ids)
    return None
