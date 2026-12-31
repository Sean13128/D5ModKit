"""Single-save, post-exit Recruiter Bank transaction coordinator."""

from __future__ import annotations
import hashlib, json, os, re, tempfile
from pathlib import Path
from . import bankjournal, savegame

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_BANKID = re.compile(r"^[0-9a-f]{32}$")


class Refused(RuntimeError):
    pass


def _root(root):
    root = Path(root)
    if not root.is_absolute():
        raise ValueError("Bank root must be absolute")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or not root.is_dir():
        raise Refused("unsafe Bank root")
    os.chmod(root, 0o700)
    return root.resolve()


def _bytes(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise Refused(f"not a regular file: {path}")
    return path.read_bytes()


def _index(root):
    p = root / "ownership.json"
    if p.is_symlink():
        raise Refused("Bank ownership index may not be a symlink")
    if not p.exists():
        return {"schema": 1, "save_path": None, "active": {}, "consumed": []}
    try:
        d = json.loads(_bytes(p))
    except Exception as e:
        raise Refused("Bank ownership index is invalid") from e
    if (
        d.get("schema") != 1
        or not isinstance(d.get("active"), dict)
        or not isinstance(d.get("consumed"), list)
    ):
        raise Refused("unsupported Bank ownership index")
    return d


def available(root: Path) -> dict[int, str]:
    """Read available entries without creating, recovering, chmodding, or changing state."""
    root = Path(root)
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise Refused("Bank root is missing or unsafe")
    if root.stat().st_mode & 0o077:
        raise Refused("Bank root is not private")
    # A pending transaction needs explicit recovery before the catalogue can be trusted.
    journals = sorted(
        p
        for p in root.glob("*.json")
        if re.fullmatch(r"[0-9a-fA-F]{16,128}\.json", p.name)
    )
    history = {}
    if journals:
        kp = root / ".auth-key"
        if kp.is_symlink() or not kp.is_file() or kp.stat().st_mode & 0o077:
            raise Refused("Bank journal authentication key is unavailable or unsafe")
        key = kp.read_bytes()
        if len(key) != 32:
            raise Refused("Bank journal authentication key is invalid")
        for path in journals:
            if path.is_symlink():
                raise Refused(f"Bank journal may not be a symlink: {path.name}")
            try:
                doc = bankjournal._load(root, path.stem, key)
            except Exception as e:
                raise Refused(f"Bank journal is invalid: {path.name}") from e
            if doc["state"] == "pending":
                raise Refused(
                    "Bank has a pending file transaction; explicit recovery is required"
                )
            for change in doc["changes"]:
                if change["path"] == str(root / "ownership.json"):
                    if change["old"] in history:
                        raise Refused("Bank ownership history has diverged")
                    history[change["old"]] = change["new"]
    # Detect a lost index or a restored pre-withdrawal index before presenting any owners.
    current = None
    while current in history:
        current = history.pop(current)
    ipath = root / "ownership.json"
    actual = hashlib.sha256(_bytes(ipath)).hexdigest() if ipath.exists() else None
    if history or current != actual:
        raise Refused("Bank ownership index does not match its committed history")
    data = _index(root)
    out = {}
    consumed = data["consumed"]
    if len(consumed) != len(set(consumed)) or any(
        not isinstance(b, str) or not _BANKID.fullmatch(b) for b in consumed
    ):
        raise Refused("Bank ownership index has malformed consumed ids")
    consumed = set(consumed)
    bases = set()
    entries_dir = root / "entries"
    if entries_dir.exists() and (entries_dir.is_symlink() or not entries_dir.is_dir()):
        raise Refused("Bank entries directory is unsafe")
    for bid, item in data["active"].items():
        if (
            not isinstance(bid, str)
            or not _BANKID.fullmatch(bid)
            or bid in consumed
            or not isinstance(item, dict)
        ):
            raise Refused("Bank ownership index has malformed active ids")
        try:
            cid = int(item["class_id"])
            base_id = int(item["base_class"])
            rev, pack = item["revision"], item["pack"]
        except (KeyError, TypeError, ValueError) as e:
            raise Refused("invalid Bank owner") from e
        if (
            cid < 0
            or base_id < 0
            or not isinstance(rev, str)
            or not _HEX64.fullmatch(rev)
            or not isinstance(pack, str)
            or not pack
        ):
            raise Refused("Bank ownership index has malformed owner metadata")
        if base_id in bases:
            raise Refused(f"multiple active Bank owners for base class {base_id}")
        bases.add(base_id)
        ep = root / "entries" / (bid + ".json")
        if ep.is_symlink() or not ep.is_file():
            raise Refused(f"active Bank entry {bid} is missing")
        payload = ep.read_bytes()
        if item.get("entry_sha256") != hashlib.sha256(payload).hexdigest():
            raise Refused(f"active Bank entry {bid} hash mismatch")
        _check_entry(payload, cid)
        if cid in out:
            raise Refused(f"multiple Bank owners for class {cid}")
        out[base_id] = bid
    return out


def _ticket(path):
    raw = _bytes(path)
    try:
        f = raw.decode("ascii").strip().split()
    except UnicodeDecodeError as e:
        raise Refused("ticket is not ASCII") from e
    if len(f) != 8:
        raise Refused("ticket must contain eight fields")
    rev, slot, savehash, direction, cid, serial, bid, extra = f
    if not _HEX64.fullmatch(rev) or not _HEX64.fullmatch(savehash):
        raise Refused("invalid ticket fingerprint")
    try:
        slot, cid, serial, extra = map(int, (slot, cid, serial, extra))
    except ValueError as e:
        raise Refused("invalid ticket number") from e
    if (
        slot not in range(10, 20)
        or direction not in ("deposit", "withdraw")
        or min(cid, serial, extra) < 0
    ):
        raise Refused("invalid ticket slot, direction, or ids")
    if (direction == "deposit" and bid != "-") or (
        direction == "withdraw" and not _BANKID.fullmatch(bid)
    ):
        raise Refused("invalid ticket Bank id")
    return raw, dict(
        revision=rev,
        slot=slot,
        sha=savehash,
        direction=direction,
        class_id=cid,
        serial=serial,
        bankid=bid,
        extra_count=extra,
    )


def _catalogue(rows, cid):
    matches = [
        r
        for r in rows
        if isinstance(r, dict)
        and (
            int(r.get("id", -1)) == cid or cid in [int(x) for x in r.get("outfits", [])]
        )
    ]
    if len(matches) != 1:
        raise Refused(f"catalogue has {len(matches)} rows for class {cid}")
    r = matches[0]
    if not isinstance(r.get("slot"), int) or not 0 <= r["slot"] < savegame.QUEST_SLOTS:
        raise Refused("catalogue row lacks a valid quest slot")
    if not isinstance(r.get("pack"), str) or not r["pack"]:
        raise Refused("catalogue row lacks pack owner")
    return r


def _validate_sidecar(save, skill_ids, expected):
    p = Path(str(save) + ".d5learn.json")
    if not p.exists():
        if expected == 0:
            return None
        raise Refused("learned companion absent but ticket expects learning")
    from . import learned

    raw = _bytes(p)
    try:
        doc = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as e:
        raise Refused("invalid learned companion") from e
    ok, problems, _ = learned.sidecar_validate(doc, str(save), skill_ids)
    if not ok:
        raise Refused("learned companion mismatch: " + "; ".join(problems))
    if not isinstance(doc.get("units"), dict):
        raise Refused("invalid learned companion units")
    count = 0
    for unit in doc["units"].values():
        ids = unit.get("learned") if isinstance(unit, dict) else None
        if (
            not isinstance(ids, list)
            or any(type(x) is not int or x < 0 for x in ids)
            or len(set(ids)) != len(ids)
        ):
            raise Refused("invalid learned id pairs")
        count += len(ids)
    if count != expected:
        raise Refused(f"learned count {count} differs from ticket {expected}")
    return raw


def _owned_classes(row):
    return {int(row["id"]), *(int(x) for x in row.get("outfits", []))}


def _check_save(path, row, cid, serial, direction):
    try:
        s = savegame.Save(str(path))
    except Exception as e:
        raise Refused(f"save cannot be decoded: {e}") from e
    if not s.quest_state(row["slot"])[0]:
        raise Refused("recruit quest is not completed")
    units = [u for u in s.units() if int(u.cls) in _owned_classes(row)]
    if direction == "deposit":
        if len([u for u in units if int(u.serial) == serial]) != 1:
            raise Refused("deposit owner does not match one class/serial in save")
    elif units:
        raise Refused(
            "withdraw would duplicate this character or one of its outfits in save"
        )


def _check_entry(raw, cid, row=None):
    try:
        d = json.loads(raw)
        units = d["units"]
        allowed = _owned_classes(row) if row is not None else {cid}
        if (
            d.get("kind") != "d5modkit.unitbank"
            or d.get("schema") != 1
            or len(units) != 1
            or int(units[0]["class"]) not in allowed
        ):
            raise ValueError
    except (ValueError, TypeError, KeyError, IndexError) as e:
        raise Refused("Bank entry does not match requested class") from e


def apply(
    root: Path,
    save: Path,
    ticket: Path,
    revision: str,
    rows: list[dict],
    installed,
    vanilla,
    skill_ids,
) -> dict:
    """Apply one validated post-exit ticket and consume it in the same journal transaction."""
    root = _root(root)
    save = Path(save)
    ticket = Path(ticket)
    if not save.is_absolute() or not ticket.is_absolute():
        raise ValueError("save and ticket paths must be absolute")
    if save.is_symlink() or ticket.is_symlink():
        raise Refused("save and ticket paths may not be symlinks")
    if not _HEX64.fullmatch(str(revision)):
        raise ValueError("revision must be 64 lowercase hex characters")
    available(root)
    rawticket, req = _ticket(ticket)
    if req["revision"] != revision:
        raise Refused("ticket catalogue revision is stale")
    if save.name != f"Save_{req['slot']:03d}.sav":
        raise Refused("ticket slot does not match save path")
    save = save.resolve(strict=True)
    oldsave = _bytes(save)
    if hashlib.sha256(oldsave).hexdigest() != req["sha"]:
        raise Refused("save changed since ticket")
    row = _catalogue(rows, req["class_id"])
    if req["class_id"] != row["id"]:
        raise Refused("ticket requires the base catalogue id")
    _check_save(save, row, req["class_id"], req["serial"], req["direction"])
    compath = Path(str(save) + ".d5learn.json")
    oldcomp = _validate_sidecar(save, skill_ids, req["extra_count"])
    ipath = root / "ownership.json"
    oldindex = ipath.read_bytes() if ipath.exists() else None
    index = _index(root)
    if index.get("save_path") not in (None, str(save)):
        raise Refused("Bank is pinned to another save path")
    index["save_path"] = str(save)
    bid = (
        req["bankid"]
        if req["direction"] == "withdraw"
        else hashlib.sha256(b"D5BANKID\0" + rawticket).hexdigest()[:32]
    )
    ep = root / "entries" / (bid + ".json")
    ep.parent.mkdir(mode=0o700, exist_ok=True)
    if ep.parent.is_symlink():
        raise Refused("unsafe Bank entries directory")
    oldentry = ep.read_bytes() if ep.exists() else None
    active = index["active"]
    consumed = set(index["consumed"])
    if req["direction"] == "deposit":
        owned = _owned_classes(row)
        if any(
            int(v.get("base_class", v.get("class_id", -1))) == int(row["id"])
            or int(v.get("class_id", -1)) in owned
            for v in active.values()
        ):
            raise Refused("class or outfit already has a Bank owner")
        if bid in active or bid in consumed or oldentry is not None:
            raise Refused("deposit id already exists")
        withdrawing = None
    else:
        owner = active.get(bid)
        if bid in consumed or owner is None:
            raise Refused("Bank entry is unavailable or consumed")
        if int(owner.get("class_id", -1)) not in _owned_classes(row) or int(
            owner.get("base_class", -1)
        ) != int(row["id"]):
            raise Refused("Bank owner class/outfit identity does not match catalogue")
        if owner.get("revision") != revision or owner.get("pack") != row["pack"]:
            raise Refused(
                "Bank owner does not match class, pack, and catalogue revision"
            )
        if owner.get("save_path") != str(save):
            raise Refused("Bank owner is not from this pinned save lineage")
        if oldentry is None:
            raise Refused("active Bank entry file is missing")
        if owner.get("entry_sha256") != hashlib.sha256(oldentry).hexdigest():
            raise Refused("Bank entry payload hash mismatch")
        _check_entry(oldentry, req["class_id"], row)
        withdrawing = oldentry
    with tempfile.TemporaryDirectory(prefix="stage-", dir=root) as td:
        staged = Path(td) / save.name
        staged.write_bytes(oldsave)
        stagedcomp = Path(str(staged) + ".d5learn.json")
        if oldcomp is not None:
            stagedcomp.write_bytes(oldcomp)
        from . import bankstage

        bankdoc = bankstage.stage(
            staged, row, req["serial"], withdrawing, installed, vanilla, skill_ids
        )
        newsave = _bytes(staged)
        newcomp = _bytes(stagedcomp) if stagedcomp.exists() else None
    if req["direction"] == "deposit":
        if not isinstance(bankdoc, bytes):
            raise Refused("stage returned no deposit document")
        _check_entry(bankdoc, req["class_id"], row)
        newentry = bankdoc
        active[bid] = {
            "class_id": int(json.loads(bankdoc)["units"][0]["class"]),
            "base_class": int(row["id"]),
            "revision": revision,
            "pack": row["pack"],
            "save_path": str(save),
            "entry_sha256": hashlib.sha256(bankdoc).hexdigest(),
        }
    else:
        if bankdoc is not None:
            raise Refused("stage returned a document for withdrawal")
        # Retain the immutable entry; consumed ownership makes it unavailable.
        newentry = oldentry
        active.pop(bid)
        consumed.add(bid)
        index["consumed"] = sorted(consumed)
    newindex = (json.dumps(index, sort_keys=True, indent=1) + "\n").encode()
    txid = hashlib.sha256(b"D5BANKTX\0" + rawticket).hexdigest()[:32]
    bankjournal.commit(
        root,
        txid,
        [
            (save, oldsave, newsave),
            (compath, oldcomp, newcomp),
            (ep, oldentry, newentry),
            (ipath, oldindex, newindex),
            (ticket.resolve(strict=True), rawticket, None),
        ],
    )
    return {
        "direction": req["direction"],
        "class_id": req["class_id"],
        "bankid": bid,
        "save": str(save),
        "revision": revision,
    }
