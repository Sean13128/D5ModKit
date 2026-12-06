"""SCENECONV2: an attached show (3c20 / 3c22) rides on its actor where the actor is NOW.

D5 script_cmd_effect_play_attached 0x140179ee0 places the effect at actor + 10000 and node_attach_offset()s it to the
object the raw operand names (script_actor_lookup / object table 1000.. / slot 7000 + i). Before, the kit kept the
raw id, which `where` reads as the actor's base place, so an effect stayed behind when its actor moved."""
from d5lib import stage


def test_anchor_operands():
    assert stage._attach_anchor(1002) == 11002
    assert stage._attach_anchor(3600) == 13600
    assert stage._attach_anchor(7003) == 7003
    assert stage._attach_anchor(305) is None          # locator: no object, the effect stays where it was put
    assert stage._attach_anchor(11002) is None        # the game looks the raw operand up: 11002 is no object
