"""KITREAD1: a local fed to a source-engine INTEGER operand is cast, not multiplied by ten (Context.int_operands).

D4 call decoder (FUN_14014f8c0) stores a call argument / 10 in a helper local; D4's integer-kind 3ca0 / 6492 decoder
(FUN_140113200) casts a variable's float to int, so the handler receives call_arg / 10. The simulator reads a 4-byte
operand fed by a local as float x 10 (the D5 read); only a trace that passes int_operands (D4 traces) reads it the
D4 way. Every other trace, and every other operand of a D4 trace, reads exactly as before.
"""
import unittest

from d5lib import choreo, script

L1, L2 = script.Var(20001, 0x10), script.Var(20002, 0x10)


def ops(ctx, call=(7000, -3000), body=None):
    body = body or [script.Ins(0x3CA0, [5, L1]), script.Ins(0x3CA0, [6, L2]), script.Ins(0x0108)]
    ev = {900: script.Event(900, [script.Ins(0x0104, [901, *call]), script.Ins(0x0108)]), 901: script.Event(901, body)}
    tl = choreo.simulate(ev, 900, ctx)
    return [o for o in tl.ops if o.cid in (0x3CA0, 0x6492, 0x3C10)]


class IntOperands(unittest.TestCase):
    def test_default_context_reads_as_before(self):
        got = [o.args for o in ops(choreo.Context())]
        self.assertEqual(got, [[5, 7000], [6, -3000]])                      # float 700.0 x 10, as the D5 read

    def test_d4_int_operand_is_cast(self):
        got = [o.args for o in ops(choreo.Context(float_divide=True, int_operands=choreo.D4_INT_OPERANDS))]
        self.assertEqual(got, [[5, 700], [6, -300]])                        # int(700.0), int(-300.0)

    def test_only_the_listed_operand_changes(self):
        ctx = choreo.Context(int_operands=frozenset({(0x3CA0, 1)}))
        body = [script.Ins(0x3CA0, [L1, 9]), script.Ins(0x3C10, [0, 1064, 0, L1, 0, 1000, 0, 0]), script.Ins(0x0108)]
        base = [o.args for o in ops(choreo.Context(), (700,), body)]
        self.assertEqual([o.args for o in ops(ctx, (700,), body)], base)    # slot operand 0, and 3c10: unchanged

    def test_literal_and_global_variable_are_unchanged(self):
        ctx = choreo.Context(int_operands=frozenset({(0x3CA0, 1)}))
        body = [script.Ins(0x3CA0, [5, 800]), script.Ins(0x3CA0, [6, script.Var(60899, 1)]), script.Ins(0x0108)]
        self.assertEqual([o.args for o in ops(ctx, (), body)], [o.args for o in ops(choreo.Context(), (), body)])

    def test_6492_is_a_separate_set(self):
        self.assertIn((0x3CA0, 1), choreo.D4_INT_OPERANDS)
        self.assertNotIn((0x6492, 1), choreo.D4_INT_OPERANDS)
        self.assertEqual(choreo.D4_INT_OPERANDS_6492, frozenset({(0x6492, 1)}))
        body = [script.Ins(0x6492, [1000, L1]), script.Ins(0x0108)]
        self.assertEqual(ops(choreo.Context(), (5000,), body)[0].args, [1000, 5000])
        ctx = choreo.Context(int_operands=choreo.D4_INT_OPERANDS | choreo.D4_INT_OPERANDS_6492)
        self.assertEqual(ops(ctx, (5000,), body)[0].args, [1000, 500])

    def test_table_is_the_five_4_byte_integer_positions(self):
        self.assertEqual(choreo.D4_INT_OPERANDS,
                         frozenset({(0x2860, 0), (0x2870, 4), (0x2880, 1), (0x2881, 1), (0x3CA0, 1)}))

    def test_source_scale_follows_the_read(self):
        # the editor writes value * scale back into the call literal: a read of call/10 needs scale 10, the x10 read 1
        old = ops(choreo.Context())[0].src[1]
        new = ops(choreo.Context(int_operands=frozenset({(0x3CA0, 1)})))[0].src[1]
        self.assertEqual((old[3], new[3]), (1, 10))
        self.assertEqual(new[:3], old[:3])


if __name__ == "__main__":
    unittest.main()
