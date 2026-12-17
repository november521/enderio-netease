import mod.client.extraClientApi as clientApi


ViewBinder = clientApi.GetViewBinderCls()


def quick_move_binding(slot):
    # The native auto-place action doesn't identify its source in TryPut.
    # Bind each inventory button to its actual player slot, independent of GUI scale.
    def move(self, args):
        view = self.machine_view()
        if view:
            view.quick_move(slot)

    move.__name__ = "quick_move_" + str(slot)
    return ViewBinder.binding(ViewBinder.BF_ButtonClickDown, "#enderio_" + move.__name__)(move)


class MachineScreenProxy(clientApi.GetUIScreenProxyCls()):
    """Named mouse actions in the native machine container's JSON UI."""

    for slot in range(36):
        locals()["quick_move_" + str(slot)] = quick_move_binding(slot)
    del slot

    def machine_view(self):
        system = clientApi.GetSystem("enderio", "client")
        return system.machine_views.get(self.GetScreenName()) if system else None

    def active_drag(self):
        view = self.machine_view()
        preview = view.active_preview() if view else None
        if preview is not None:
            return preview.drag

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
