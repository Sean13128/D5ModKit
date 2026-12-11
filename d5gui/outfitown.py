"""Outfits › Edit › Own voice, Overload, evilities, stats & weapons… (OUTFITOWN1; Overload OUTFITOVL1; skills OUTFITSKILL1;
voice OUTFITVOICE1).

An outfit is its character in other clothes: by default its char.dat row follows the character's (outfits._follow_base),
so a mod that changes the character changes every outfit.  Here a group (Overload, evilities, base stats, aptitudes,
weapon mastery, movement, resistances, learned skills) can be given values of the outfit's own instead; they are stored
in the outfit pack's outfits.json (`own_fields`) and applied at install.  An unticked group keeps following the
character.  The Overload picker and the learned-skills editor are the Characters page's own (pages.characters
overload_field / learned_skills_grid).

OUTFITVOICE1: "Own voice" gives the outfit a voice of its own (any of the game's voices or a custom one, the
Characters page's voice list, d5gui.voiceui): the pack declares the outfit in outfits.json `own_voice` and its row
keeps that voice_id; unticked, the outfit speaks with its character's voice (and follows any change to it)."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton,
                             QScrollArea, QSpinBox, QComboBox, QVBoxLayout, QWidget)

from d5lib import voices as voicelib

from d5lib import database, outfits
from .dbservice import char_names
from .pages.characters import (HELP, LEARNED_TITLE, RANKS, STATS, WEAPONS, learned_skills_grid, name_lists,
                               overload_field, rank_of)
from .pages.stages import SearchCombo

CHAR = "char.dat"
WEAPON_LABEL = dict(WEAPONS)
FIELD_LABEL = {**{f"base_{s}": s for s in STATS}, **{f"apt_{s}": f"{s} %" for s in STATS},
               **{f"mastery_{k}": v for k, v in WEAPONS}, "MOV": "Move", "JMP": "Jump", "counter": "Counter",
               "throw": "Throw", "crit": "Critical %",
               **{f"res_{e}": e.capitalize() for e in ("fire", "wind", "ice", "star")},
               **{f"wres_{k}": f"vs {v}" for k, v in WEAPONS if k not in ("monster_phys", "monster_mag", "armor")},
               "wres_monster": "vs Monster"}
FIELD_HELP = {**{f"base_{s}": f"{HELP[s]}\n\n{HELP['base']}" for s in STATS},
              **{f"apt_{s}": f"{HELP[s]}\n\n{HELP['apt']}" for s in STATS},
              **{f: HELP[f] for f in ("MOV", "JMP", "counter", "throw", "crit")},
              **{f"res_{e}": HELP["res"] for e in ("fire", "wind", "ice", "star")}}


def _voice_of(row):
    try:
        return int(row["voice_id"])
    except (KeyError, TypeError, ValueError):
        return 0


def _row(svc, cid):
    return next((r for r in svc.table(CHAR).rows if int(r["id"]) == int(cid)), None)


class OwnFieldsDialog(QDialog):
    """Tick a group to give the outfit its own values; unticked groups follow the character."""

    def __init__(self, svc, mod, base, slot, who, outfit_name, parent=None, voices=None):
        super().__init__(parent)
        self.svc, self.mod, self.slot = svc, mod, int(slot)
        self.setWindowTitle(f"Own values: {who} — “{outfit_name}”")
        self.resize(820, 760)
        base_row = _row(svc, base)
        if base_row is None:
            raise ValueError(f"character {base} not found in char.dat")
        schema = {f.name: f for f in database.get_schema(CHAR).fields}
        saved = outfits.load_own_fields(mod).get(self.slot, {})
        lay = QVBoxLayout(self)
        note = QLabel(f"By default the outfit has {who}'s values (same as the character), and changes to {who} apply "
                      "to it too. Tick a group to give this outfit values of its own; untick it to follow the "
                      "character again. Install to apply. A unit takes the outfit's values as soon as it switches to "
                      "it and gives them back when it switches away; each group says how.")
        note.setWordWrap(True)
        lay.addWidget(note)
        # start from another character's values (Discord request, 2026-12-01): fills every group and ticks it
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Copy values from:"))
        try:
            names = char_names(svc)
        except Exception:                      # no raw rows / workspace: list the ids
            names = {}
        self.names = sorted(names.items()) or [(int(r["id"]), str(r["id"])) for r in svc.table(CHAR).rows]
        self.source = SearchCombo(self.names)
        self.source.setMinimumWidth(320)
        self.source.set_value(int(base))
        self.source.setToolTip("Type part of a name to search. The character whose values fill the groups below.")
        bar.addWidget(self.source, 1)
        copy = QPushButton("Copy")
        copy.setToolTip(f"Fill every group below with the chosen character's values and tick it. Untick any group "
                        f"you want to keep following {who}. Nothing is saved until you press Save.")
        copy.clicked.connect(lambda: self.copy_from(self.source.value()))
        bar.addWidget(copy)
        lay.addLayout(bar)
        inner = QWidget()
        il = QVBoxLayout(inner)
        self.groups, self.widgets = {}, {}
        self.base_row = base_row
        il.addWidget(self._voice_box(svc, mod, base_row, who, voices))
        self._lk = lk = name_lists(svc)
        for gname, (label, fields) in outfits.OWN_GROUPS.items():
            box = QGroupBox(f"Own {LEARNED_TITLE[0].lower() + LEARNED_TITLE[1:]}" if gname == "skills"
                            else f"Own {label.lower()}")
            box.setCheckable(True)
            box.setChecked(gname in saved)
            timing = outfits.OWN_TIMING.get(gname)
            if timing:
                box.setToolTip(timing)
            grid = QGridLayout(box)
            row0 = 0
            if timing:
                t = QLabel(timing)
                t.setWordWrap(True)
                t.setObjectName("muted")
                grid.addWidget(t, 0, 0, 1, 8)
                row0 = 1
            have = saved.get(gname, {})
            if gname == "skills":
                grid.addWidget(self._skills_grid(have, base_row), row0, 0, 1, 8)
                self.groups[gname] = box
                il.addWidget(box)
                continue
            cols = 2 if gname == "evilities" else 4
            for c in range(cols):
                grid.setColumnStretch(2 * c + 1, 1)
            for i, f in enumerate(fields):
                v = int(have.get(f, base_row[f]))
                if gname == "evilities":
                    w = SearchCombo(lk["evility"])
                    w.setMinimumWidth(150)
                    w.set_value(v)
                    w.setToolTip(HELP["evility"])
                    lab = f"Evility {i + 1}"
                elif gname == "overload":
                    # OUTFITOVL1: the Characters page's Overload box (the game's Overloads and the mod's new ones,
                    # ids 300+); 0 = the outfit has no Overload.  Unticked = the character's own.
                    lab, w = overload_field(lk["overload"])
                    w.set_value(v)
                elif gname == "weapon_mastery":
                    w = QComboBox()
                    for t, rv in RANKS:
                        w.addItem(t, rv)
                    band = next(rv for _t, rv in RANKS if rank_of(rv) == rank_of(v))
                    w.setCurrentIndex(w.findData(band))
                    w.setProperty("raw", v)           # a value already in the chosen band is kept
                    w.setToolTip(HELP["mastery"] + f"\n\nNow: {w.currentText()} (aptitude {v})")
                    lab = WEAPON_LABEL.get(f[len("mastery_"):], f)
                else:
                    w = QSpinBox()
                    a, b = database._range(schema[f].type)
                    w.setRange(max(a, -2147483647), min(b, 2147483647))
                    w.setValue(v)
                    w.setToolTip(FIELD_HELP.get(f, HELP.get("wres", "")) if not f.startswith("wres_")
                                 else HELP["wres"])
                    lab = FIELD_LABEL.get(f, f)
                r, c = divmod(i, cols)
                grid.addWidget(lab if isinstance(lab, QWidget) else QLabel(lab), row0 + r, 2 * c,
                               Qt.AlignmentFlag.AlignRight)
                grid.addWidget(w, row0 + r, 2 * c + 1)
                self.widgets[f] = (gname, w)
            self.groups[gname] = box
            il.addWidget(box)
        il.addStretch(1)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setWidget(inner)
        lay.addWidget(sc, 1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    # ------------------------------------------------------------------ own voice (OUTFITVOICE1)
    def _voice_box(self, svc, mod, base_row, who, vs):
        """the Own voice group: ticked = this voice (declared in `own_voice`), unticked = the character's"""
        if vs is None and getattr(svc, "ws", None) is not None:
            try:
                from .voiceui import VoiceService
                vs = VoiceService(svc.ws, svc)
            except Exception:                                  # (no game files: the box lists the ids it knows)
                vs = None
        self.vs, self._turn = vs, 0
        self.voice_declared = self.slot in outfits.load_own_voice(mod)
        own = outfits.own_voice_id(mod, self.slot)
        self.voice_start = own if self.voice_declared and own is not None else _voice_of(base_row)
        try:
            choices = list(vs.refresh_choices()) if vs is not None else []
        except Exception:
            choices = []
        for vid in {_voice_of(base_row), self.voice_start} - {k for k, _ in choices}:
            choices.append((vid, f"voice {vid}"))
        box = QGroupBox("Own voice")
        box.setCheckable(True)
        box.setChecked(self.voice_declared)
        tip = (f"Ticked: this outfit speaks with the voice chosen here, whatever {who} speaks with. Unticked: it "
               f"speaks with {who}'s voice and follows any change to it. The unit takes the voice of the outfit it "
               "wears (the outfit's own class row).")
        box.setToolTip(tip)
        grid = QGridLayout(box)
        t = QLabel(tip)
        t.setWordWrap(True)
        t.setObjectName("muted")
        grid.addWidget(t, 0, 0, 1, 3)
        self.voice_combo = SearchCombo(sorted(choices))
        self.voice_combo.setMinimumWidth(320)
        self.voice_combo.set_value(self.voice_start)
        self.voice_combo.setToolTip("Whose voice lines this outfit speaks in battle (the Characters page's list: "
                                    "every character's voice and the mods' custom voices). Type to search.")
        grid.addWidget(QLabel("Voice"), 1, 0, Qt.AlignmentFlag.AlignRight)
        grid.addWidget(self.voice_combo, 1, 1)
        hear = QPushButton("▶ Hear")
        hear.setToolTip("Play one of this voice's battle lines (again for the next one)")
        hear.clicked.connect(self._hear)
        hear.setEnabled(vs is not None)
        grid.addWidget(hear, 1, 2)
        grid.setColumnStretch(1, 1)
        self.voice_box = box
        return box

    def _hear(self):
        vid = self.voice_combo.value()
        if self.vs is None or not vid:
            return
        try:
            ls = self.vs.bank().lines_in(voicelib.set_of(0, int(vid), 0))
        except Exception:
            ls = []
        if ls:
            self._turn += 1
            self.vs.play_line(ls[self._turn % len(ls)])

    def voice_value(self):
        """the outfit's own voice id, or None (follows its character)"""
        if not self.voice_box.isChecked():
            return None
        v = self.voice_combo.value()
        return int(v) if v not in (None, "") else None

    def save_voice(self):
        """write the Own voice choice into the pack -> 'own voice N' / 'voice follows the character' / '' (unchanged)"""
        vid = self.voice_value()
        if vid is None and not self.voice_declared:
            return ""
        if vid is not None and self.voice_declared and vid == self.voice_start:
            return ""
        fs = getattr(getattr(self.svc, "ws", None), "fs", None)
        outfits.set_own_voice_id(self.mod, self.slot, vid, fs=fs)
        if vid is not None:
            row = _row(self.svc, self.slot)          # the editors' view of the row says the same (not marked unsaved)
            if row is not None and hasattr(row, "set"):
                row.set("voice_id", vid)
            elif row is not None:
                row["voice_id"] = vid
            return f"own voice {vid}"
        return "voice follows the character"

    def _set(self, gname, w, v):
        if gname in ("evilities", "overload") or isinstance(w, SearchCombo):
            w.set_value(v)
        elif gname == "weapon_mastery":
            w.setCurrentIndex(w.findData(next(rv for _t, rv in RANKS if rank_of(rv) == rank_of(v))))
            w.setProperty("raw", v)
        else:
            w.setValue(max(w.minimum(), min(w.maximum(), v)))

    def copy_from(self, cid):
        """fill every group with character `cid`'s char.dat values and tick it -> True when the character exists"""
        row = _row(self.svc, cid) if cid else None
        if row is None:
            return False
        for f, (gname, w) in self.widgets.items():
            self._set(gname, w, int(row[f]))
        for box in self.groups.values():
            box.setChecked(True)
        return True

    def _skills_grid(self, have, base_row):
        """the Characters page's learned-skills rows, prefilled with the own learnset (or the character's)"""
        lk = self._lk

        def skill(k):
            w = SearchCombo(lk["magic"])
            w.set_value(int(have.get(f"learn{k}_skill", base_row[f"learn{k}_skill"])))
            self.widgets[f"learn{k}_skill"] = ("skills", w)
            return w

        def level(k):
            w = QSpinBox()
            w.setRange(0, 9999)
            w.setValue(int(have.get(f"learn{k}_level", base_row[f"learn{k}_level"])))
            w.setToolTip("Level at which the skill is learned")
            self.widgets[f"learn{k}_level"] = ("skills", w)
            return w

        def browse(k, combo):
            from .skillbrowser import SkillBrowser
            dlg = SkillBrowser(self, self.svc, current=combo.value(), me=(base_row["id"], base_row["name_EN"]))
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.value() is not None:
                combo.set_value(dlg.value())

        return learned_skills_grid(skill, level, browse)

    def _value(self, gname, w):
        if gname in ("evilities", "overload") or isinstance(w, SearchCombo):
            return int(w.value() or 0)
        if gname == "weapon_mastery":
            band, raw = int(w.currentData()), int(w.property("raw") or 0)
            return raw if rank_of(raw) == rank_of(band) else band
        return int(w.value())

    def values(self):
        """{group: {field: value}} for the ticked groups"""
        out = {}
        for f, (gname, w) in self.widgets.items():
            if self.groups[gname].isChecked():
                out.setdefault(gname, {})[f] = self._value(gname, w)
        return out

    def save(self):
        self.voice_saved = self.save_voice()
        return outfits.set_own_fields(self.mod, self.slot, self.values())


def summary(mod, slot):
    """'own voice, own evilities, weapon mastery' / '' for the page's info line"""
    own = outfits.load_own_fields(mod).get(int(slot), {})
    parts = ["own voice"] if int(slot) in outfits.load_own_voice(mod) else []
    return ", ".join(parts + [f"own {outfits.OWN_GROUPS[g][0].lower()}" for g in outfits.OWN_GROUPS if g in own])
