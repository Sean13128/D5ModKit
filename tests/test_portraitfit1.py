"""PORTRAITFIT1: a picture that isn't strip-shaped is fitted by its width (head at the top), not cover-cropped into
its middle third; the user's framing is kept with the portrait; the framing dialog builds offscreen.

Synthetic pictures only (no game data).  The DRPG-shape test is the contract: 260 x 836 cut-ins give exactly the
pixels the old cover rule gave."""
import json
import os
import tempfile
import unittest

import numpy as np
from PIL import Image

from d5lib import anm, imgtools, modsys, outfits
from d5lib import portraitfix as pf

TEX = (336, 1080)


def old_fit(img, size=TEX):
    """the rule before PORTRAITFIT1 (scale to cover, centre across, keep the top)"""
    s = max(size[0] / img.width, size[1] / img.height)
    w, h = max(size[0], round(img.width * s)), max(size[1], round(img.height * s))
    x = (w - size[0]) // 2
    return img.convert("RGBA").resize((w, h), Image.LANCZOS).crop((x, 0, x + size[0], size[1]))


def picture(w, h, seed=3):
    a = np.random.default_rng(seed).integers(0, 256, size=(h, w, 4), dtype=np.uint8)
    a[:, :, 3] = 255
    return Image.fromarray(a, "RGBA")


def opaque_box(img):
    al = np.asarray(img)[:, :, 3] > 0
    ys, xs = np.where(al)
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


class FitTests(unittest.TestCase):
    def test_square_keeps_its_width_and_top(self):
        out = outfits.fit_portrait(picture(900, 900), TEX)
        self.assertEqual(out.size, TEX)
        self.assertEqual(opaque_box(out), (0, 0, 336, 336))              # the whole picture, 336 high; rest transparent
        self.assertFalse(np.array_equal(np.asarray(out), np.asarray(old_fit(picture(900, 900)))))

    def test_old_rule_really_was_a_sliver(self):
        o = old_fit(picture(900, 900))
        self.assertEqual(opaque_box(o), (0, 0, 336, 1080))               # 1080 px of a 900 px picture: a 31% slice

    def test_wide_picture(self):
        out = outfits.fit_portrait(picture(1400, 800), TEX)
        self.assertEqual(opaque_box(out), (0, 0, 336, 192))

    def test_tall_picture_keeps_top_and_loses_bottom_as_before(self):
        p = picture(300, 1200)                                            # narrower than 1:3
        self.assertTrue(np.array_equal(np.asarray(outfits.fit_portrait(p, TEX)), np.asarray(old_fit(p))))

    def test_drpg_shape_is_byte_identical(self):
        for seed in (1, 2, 3):
            p = picture(260, 836, seed)
            self.assertEqual(outfits.fit_portrait(p, TEX).tobytes(), old_fit(p).tobytes())
        for size in ((259, 836), (262, 836), (130, 418), (520, 1672)):    # within 2% of the strip's proportions
            p = picture(*size)
            self.assertEqual(outfits.fit_portrait(p, TEX).tobytes(), old_fit(p).tobytes(), size)

    def test_strip_shaped_picture_outside_tolerance_is_not_cropped(self):
        p = picture(300, 836)                                             # 0.359: 15% wider than the strip
        self.assertEqual(opaque_box(outfits.fit_portrait(p, TEX))[2:], (336, round(836 * 336 / 300)))


class FramingTests(unittest.TestCase):
    def test_default_framing_equals_none(self):
        for size in ((900, 900), (260, 836)):
            p = picture(*size)
            self.assertEqual(outfits.fit_portrait(p, TEX, imgtools.DEFAULT_FRAMING).tobytes(),
                             outfits.fit_portrait(p, TEX).tobytes())

    def test_zoom_and_move(self):
        p = picture(900, 900)
        self.assertEqual(imgtools.portrait_placement(p.size, TEX, {"zoom": 2.0}), (672, 672, -168, 0))
        self.assertEqual(imgtools.portrait_placement(p.size, TEX, {"zoom": 0.5, "dx": 0.25, "dy": 0.1}),
                         (168, 168, 168, 108))
        out = outfits.fit_portrait(p, TEX, {"zoom": 0.5, "dx": 0.25, "dy": 0.1})
        self.assertEqual(opaque_box(out), (168, 108, 336, 276))

    def test_framing_is_clamped(self):
        self.assertEqual(imgtools.portrait_framing({"zoom": 99})["zoom"], imgtools.FRAMING_ZOOM[1])
        self.assertTrue(imgtools.is_default_framing(None))
        self.assertTrue(imgtools.is_default_framing({"zoom": 1, "dx": 0, "dy": 0}))


def _mod(tmp):
    m = modsys.Mod(os.path.join(tmp, "m"))
    m.save_meta()
    tex = anm.Image8(b"\x00\x01\x01\x01", 336, 1080, 1, bytes(336 * 1080 * 4))
    m.write_file("Anime/ANM_HI_JP.dat/anm10224.lzs", anm.AnmFile([], [tex], []).to_bytes())
    return m


class PersistenceTests(unittest.TestCase):
    def test_framing_is_kept_and_the_fixer_rebuilds_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = _mod(tmp)
            src = os.path.join(tmp, "pic.png")
            picture(900, 900).save(src)
            fr = {"zoom": 0.5, "dx": 0.25, "dy": 0.1}
            outfits._set_portrait(m, 10224, src, fr)
            info = pf.load_info(m, 10224)
            self.assertEqual((info["fit"], info["framing"]), ("frame", imgtools.portrait_framing(fr)))
            self.assertEqual(pf.load_framing(m, 10224), imgtools.portrait_framing(fr))
            a, built = pf.load_portrait(m, 10224)
            self.assertEqual(opaque_box(built), (168, 108, 336, 276))
            # the fixer: same picture, mask = automatic guess, framing from the mod -> the same pixels
            s = Image.open(pf.source_path(m, 10224)).convert("RGBA")
            mask = np.zeros(s.size[::-1], bool)
            pf.save(m, 10224, s, mask, source=src, fit=info["fit"], framing=pf.load_framing(m, 10224))
            self.assertEqual(pf.load_portrait(m, 10224)[1].tobytes(), built.tobytes())
            # a mask read back from the portrait lines up with the framed picture (nothing marked transparent)
            back = pf.current_mask(m, 10224, s, built, "frame", pf.load_framing(m, 10224))
            self.assertFalse(back.any())

    def test_default_framing_is_not_stored(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = _mod(tmp)
            src = os.path.join(tmp, "pic.png")
            picture(900, 900).save(src)
            outfits._set_portrait(m, 10224, src, dict(imgtools.DEFAULT_FRAMING))
            self.assertNotIn("framing", pf.load_info(m, 10224))
            self.assertEqual(pf.load_framing(m, 10224), imgtools.DEFAULT_FRAMING)

    def test_drpg_cutin_path_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = _mod(tmp)
            p = picture(260, 836)
            outfits._set_portrait(m, 10224, p)
            self.assertEqual(pf.load_portrait(m, 10224)[1].tobytes(), old_fit(p).tobytes())
            self.assertEqual(pf.load_info(m, 10224)["fit"], "cover")

    def test_old_cover_portrait_is_read_back_by_the_old_geometry(self):
        s = picture(900, 900)
        built = old_fit(s)
        built_a = np.asarray(built).copy()
        built_a[:100, :, 3] = 0                                           # the top of the old sliver is transparent
        with tempfile.TemporaryDirectory() as tmp:
            m = _mod(tmp)
            back = pf.current_mask(m, 10224, s, Image.fromarray(built_a, "RGBA"), "cover")
            self.assertTrue(back[:80, 400:500].all() and not back[-100:].any())


class DialogTests(unittest.TestCase):
    def test_preview_and_dialog_offscreen(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from d5gui.portraitfix import FramingDialog
        d = FramingDialog(None, picture(900, 900), "test", {"zoom": 0.8, "dx": 0.1, "dy": 0.05}, matte=False)
        im = d.preview()
        self.assertEqual(im.size, (168, 540))
        d._set({"zoom": 2.0})
        d._accept()
        self.assertEqual(d.result, {"zoom": 2.0, "dx": 0.0, "dy": 0.0})
        d._set(imgtools.DEFAULT_FRAMING)
        self.assertEqual(d.framing, imgtools.DEFAULT_FRAMING)
        self.assertEqual(d.zoom.value(), 100)
        app.processEvents()


class PortraitFit2Tests(unittest.TestCase):
    def test_set_cutin_writes_the_block_the_status_screen_draws(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            m = _mod(tmp)
            src = os.path.join(tmp, "pic.png")
            picture(900, 900).save(src)
            row = {"id": 474, "sprite_id": 9690}
            ed = mock.Mock(rows=[row])
            with mock.patch.object(outfits, "_char_tables", return_value=(None, ed)):
                m.write_file("Anime/ANM_HI_JP.dat/anm10474.lzs", m.read_file("Anime/ANM_HI_JP.dat/anm10224.lzs"))
                outfits.set_cutin(None, m, 474, src, framing=dict(imgtools.DEFAULT_FRAMING))
                self.assertEqual(outfits.drawn_cutin_id(None, m, 474), 19690)
            a, b = pf.load_portrait(m, 10474)[1], pf.load_portrait(m, 19690)[1]
            self.assertEqual(a.tobytes(), b.tobytes())
            self.assertEqual(opaque_box(b), (0, 0, 336, 336))
            self.assertTrue(pf.load_info(m, 19690).get("source"))

    def _fixer_save(self, m, tmp, slot):
        """what Outfits > Fix cut-in background does, minus the dialog: open the target, save with its state"""
        from unittest import mock
        row = {"id": slot, "sprite_id": 9690}
        with mock.patch.object(outfits, "_char_tables", return_value=(None, mock.Mock(rows=[row]))):
            drawn, other, legacy = outfits.cutin_fix_target(None, m, slot)
            if drawn is None:
                return None, None
            state = pf.state_anm(m, drawn, legacy)
            info = pf.load_info(m, state)
            src_path = pf.source_path(m, drawn, fallback=legacy)
            src = Image.open(src_path).convert("RGBA")
            mask = np.zeros(src.size[::-1], bool)
            pf.save(m, drawn, src, mask, source=src_path, fit=info["fit"],
                    framing=pf.load_framing(m, drawn, fallback=legacy))
            outfits.finish_cutin_fix(m, drawn, other)
        return drawn, other

    @staticmethod
    def _tree_hash(root):
        """sha256 over every directory and file (relative path + bytes) of the mod folder"""
        import hashlib
        h = hashlib.sha256()
        for dp, dn, fn in os.walk(root):
            dn.sort()
            for d in dn:
                h.update(("d:" + os.path.relpath(os.path.join(dp, d), root) + "\0").encode())
            for f in sorted(fn):
                p = os.path.join(dp, f)
                h.update(("f:" + os.path.relpath(p, root) + "\0").encode())
                with open(p, "rb") as fh:
                    h.update(fh.read())
        return h.hexdigest()

    def test_fixer_cancel_leaves_a_legacy_mod_byte_identical(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from unittest import mock
        from PyQt6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from d5gui.portraitfix import PortraitFixDialog
        with tempfile.TemporaryDirectory() as tmp:
            m = _mod(tmp)
            src = os.path.join(tmp, "pic.png")
            picture(900, 900).save(src)
            fr = {"zoom": 0.5, "dx": 0.25, "dy": 0.1}
            m.write_file("Anime/ANM_HI_JP.dat/anm10474.lzs", m.read_file("Anime/ANM_HI_JP.dat/anm10224.lzs"))
            outfits._set_portrait(m, 10474, src, fr)
            mask = np.zeros((900, 900), bool)
            mask[100:200, 100:200] = True
            Image.fromarray(mask.astype(np.uint8) * 255).save(pf.mask_path(m, 10474))
            m.write_file("Anime/ANM_HI_JP.dat/anm19690.lzs", m.read_file("Anime/ANM_HI_JP.dat/anm10474.lzs"))
            row = {"id": 474, "sprite_id": 9690}
            before = self._tree_hash(m.folder)
            with mock.patch.object(outfits, "_char_tables", return_value=(None, mock.Mock(rows=[row]))):
                drawn, other, legacy = outfits.cutin_fix_target(None, m, 474)
                self.assertEqual((drawn, other, legacy), (19690, 10474, 10474))
                self.assertEqual(self._tree_hash(m.folder), before)          # choosing the target writes nothing
                dlg = PortraitFixDialog(None, None, m, drawn, "test", fallback=legacy)
                self.assertEqual(dlg.fit, "frame")
                self.assertEqual(dlg.framing, imgtools.portrait_framing(fr))
                self.assertTrue(dlg.src_path.endswith("portrait_10474.png"))
                self.assertTrue(np.array_equal(dlg.mask, mask))            # legacy marks read, not written
                dlg.reject()
                app.processEvents()
            self.assertEqual(self._tree_hash(m.folder), before)              # Cancel leaves the mod byte-identical

    def test_fixer_keeps_state_of_a_legacy_slot_only_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = _mod(tmp)
            src = os.path.join(tmp, "pic.png")
            picture(900, 900).save(src)
            fr = {"zoom": 0.5, "dx": 0.25, "dy": 0.1}
            m.write_file("Anime/ANM_HI_JP.dat/anm10474.lzs", m.read_file("Anime/ANM_HI_JP.dat/anm10224.lzs"))
            outfits._set_portrait(m, 10474, src, fr)                    # old save: state and picture on the slot block only
            m.write_file("Anime/ANM_HI_JP.dat/anm19690.lzs", m.read_file("Anime/ANM_HI_JP.dat/anm10474.lzs"))
            built = pf.load_portrait(m, 10474)[1].tobytes()
            self.assertFalse(pf.load_info(m, 19690))
            drawn, other = self._fixer_save(m, tmp, 474)
            self.assertEqual((drawn, other), (19690, 10474))
            self.assertEqual(pf.load_framing(m, 19690), imgtools.portrait_framing(fr))
            self.assertEqual(pf.load_portrait(m, 19690)[1].tobytes(), built)       # framing kept, not the default
            self.assertEqual(pf.load_portrait(m, 10474)[1].tobytes(), built)
            self.assertEqual(pf.load_framing(m, 10474), imgtools.portrait_framing(fr))

    def test_fixer_edits_a_slot_only_portrait_and_writes_the_drawn_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = _mod(tmp)
            src = os.path.join(tmp, "pic.png")
            picture(900, 900).save(src)
            fr = {"zoom": 0.5, "dx": 0.25, "dy": 0.1}
            m.write_file("Anime/ANM_HI_JP.dat/anm10474.lzs", m.read_file("Anime/ANM_HI_JP.dat/anm10224.lzs"))
            outfits._set_portrait(m, 10474, src, fr)
            built = pf.load_portrait(m, 10474)[1].tobytes()
            drawn, other = self._fixer_save(m, tmp, 474)
            self.assertEqual((drawn, other), (10474, 19690))
            self.assertEqual(pf.load_portrait(m, 10474)[1].tobytes(), built)
            self.assertEqual(pf.load_portrait(m, 19690)[1].tobytes(), built)
            self.assertEqual(pf.load_framing(m, 19690), imgtools.portrait_framing(fr))

    def test_status_window_is_drawn(self):
        self.assertEqual(tuple(round(v, 3) for v in pf.STATUS_WINDOW), (0.012, 0.011, 0.973, 0.933))
        im = pf.preview_image(picture(900, 900), scale=1.0, background=(0, 0, 0))
        px = np.asarray(im)
        self.assertTrue((px[540, 4:6] == (0, 220, 255)).all(axis=1).any())      # window's left edge, mid-height


if __name__ == "__main__":
    unittest.main()
