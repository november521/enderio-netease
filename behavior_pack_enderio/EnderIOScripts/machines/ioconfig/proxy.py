import mod.client.extraClientApi as clientApi


ViewBinder = clientApi.GetViewBinderCls()


class PreviewProxy(clientApi.GetUIScreenProxyCls()):
    """Named mouse actions in the native machine container's JSON UI."""

    def active_drag(self):
        system = clientApi.GetSystem("enderio", "client")
        view = system.machine_views.get(self.GetScreenName()) if system else None
        panel = view.panel if view else None
        if panel and panel.io and panel.io.visible:
            return panel.io.preview.drag

    @ViewBinder.binding(ViewBinder.BF_ButtonClick, "#enderio_preview_rotate")
    def rotate(self, args):
        drag = self.active_drag()
        if drag:
            drag.mouse_rotate(args)

    @ViewBinder.binding(ViewBinder.BF_ButtonClickDown, "#enderio_preview_pick")
    def pick(self, args):
        drag = self.active_drag()
        if drag:
            drag.mouse_pick(args)
