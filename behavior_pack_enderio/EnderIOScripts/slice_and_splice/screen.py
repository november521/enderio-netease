# -*- coding: utf-8 -*-
from EnderIOScripts.machines.client.progress import AnimatedProgressPanel
from EnderIOScripts.slice_and_splice import MENU_SYNC_TICKS


class SlicerPanel(AnimatedProgressPanel):
    sync_ticks = MENU_SYNC_TICKS
    preview_entity = "enderio:slice_and_splice_io_preview"
    model_name = "enderio_slice_and_splice_io_preview"
    front_texture = "textures/blocks/slice_and_splice_front"
    status_labels = dict(AnimatedProgressPanel.status_labels, tools=u"需要非木制斧和剪刀")
