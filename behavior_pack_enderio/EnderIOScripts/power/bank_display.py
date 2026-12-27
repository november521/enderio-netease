# -*- coding: utf-8 -*-
"""The world and the IO preview use the same four outward-facing quads."""
from EnderIOScripts.block_faces import FACES, OFFSETS
from EnderIOScripts.container_tooltip import ui_text
from EnderIOScripts.power import BANKS
from EnderIOScripts.power.bank_faces import HORIZONTAL, RIGHT


def bank_variables(panels):
    values = {}
    for face in HORIZONTAL:
        spec = panels.get(face)
        style, fill = 0, 0
        if spec and spec[0] == "bar":
            # 1: both caps, 2: bottom only, 3: top only, 4: middle.
            style = 1 + int(not spec[2]) + 2 * int(not spec[1])
            fill = spec[3]
        elif spec:
            style = 5 + spec[1]
        values["variable.eio_" + face + "_style"] = float(style)
        values["variable.eio_" + face + "_fill"] = fill / 16.0
    return values


YAW = {"south": 0, "north": 180, "east": -90, "west": 90}
BLACK = (0.04, 0.04, 0.04, 1.0)
GREEN = (0.0, 1.0, 0.0, 1.0)
RED = (1.0, 0.0, 0.0, 1.0)


def lines(pos, face, width, height, supplied, sent):
    dx, _, dz = OFFSETS[FACES.index(face)]
    rx, _, rz = OFFSETS[FACES.index(RIGHT[face])]
    # The owner is the lower left of the centre cells on even-sized panels.
    x = pos[0] + 0.5 + dx * 0.506 + (0 if width % 2 else rx * 0.5)
    y = pos[1] + (0.5 if height % 2 else 1.0)
    z = pos[2] + 0.5 + dz * 0.506 + (0 if width % 2 else rz * 0.5)
    if height > 1.4 * width:
        rows = ((u"输入", BLACK), (str(supplied), GREEN), (u"输出", BLACK), (str(sent), RED))
    else:
        net = int(supplied) - int(sent)
        rows = ((u"净值", BLACK), (str(net), GREEN if net > 0 else RED if net < 0 else BLACK))
    size = min(width, 2.0 * height / len(rows))
    for index, (text, color) in enumerate(rows):
        offset = ((len(rows) - 1) * 0.5 - index) * size * 0.33
        yield (face, index), (ui_text(text), color, (x, y + offset, z), size * 0.5)


class BankBoards(object):
    """Keep native world text only on the centre member of an IO display."""
    def __init__(self, api):
        self.api = api
        self.component = None
        self.visible = {}
        self.ticks = 0

    def update(self, key, panels):
        previous = self.visible.pop(key, {})
        current = {}
        for face, spec in panels.items():
            if spec[0] != "io" or len(spec) < 6:
                continue
            if self.component is None:
                self.component = self.api.GetEngineCompFactory().CreateTextBoard(self.api.GetLevelId())
            board = self.component
            for row, value in lines(key[1], face, *spec[2:]):
                text, color, center, scale = value
                handle, old = previous.pop(row, (None, None))
                if handle is None:
                    handle = board.CreateTextBoardInWorld(text, color, (0.0, 0.0, 0.0, 0.0), False)
                    if handle is None:
                        continue
                    board.SetBoardRot(handle, (0.0, float(YAW[face]), 0.0))
                elif old[:2] != value[:2]:
                    board.SetText(handle, text)
                    board.SetBoardTextColor(handle, color)
                if old is None or old[2:] != value[2:]:
                    board.SetBoardPos(handle, center)
                    board.SetBoardScale(handle, (scale, scale))
                current[row] = (handle, value)
        for handle, _ in previous.values():
            self.component.RemoveTextBoard(handle)
        if current:
            self.visible[key] = current

    def tick(self):
        # A normal block removal has no corresponding model-load notification.
        if self.visible:
            self.ticks += 1
            if self.ticks >= 10:
                self.ticks = 0
                blocks = self.api.GetEngineCompFactory().CreateBlockInfo(self.api.GetLevelId())
                for key in list(self.visible):
                    block = blocks.GetBlock(key[1])
                    if not block or block[0] not in BANKS:
                        self.update(key, {})
