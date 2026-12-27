# -*- coding: utf-8 -*-
from EnderIOScripts.machines.client.progress import AnimatedProgressPanel


class SlicerPanel(AnimatedProgressPanel):
    preview_entity = "enderio:slice_and_splice_io_preview"
    model_name = "enderio_slice_and_splice_io_preview"
    status_labels = dict(AnimatedProgressPanel.status_labels, tools=u"需要非木制斧和剪刀")
