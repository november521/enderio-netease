import mod.client.extraClientApi as clientApi

from EnderIOScripts.machines import MENU_ACTION


class MachineView(object):
    """Attach a controller after NetEase opens the native block container."""

    def __init__(self, system, root, screen, marker, create_panel):
        self.system = system
        self.root = root
        self.screen = screen
        self.screen_name = screen.split(".")[-1]
        self.marker = marker
        self.create_panel = create_panel
        self.state = None
        self.last_session = 0
        self.pushed = False
        self.closing = False
        self.panel = None

    def is_screen(self, args):
        return args.get("screenDef") == self.screen or args.get("screenName") in (self.screen, self.screen_name)

    def active_preview(self):
        if not self.pushed or self.closing or (self.state and self.state.get("closed")):
            return None
        if self.panel and self.panel.io and self.panel.io.visible:
            return self.panel.io.preview
        return None

    def detach_panel(self):
        if self.panel and self.panel.io:
            self.panel.io.preview.close()
        self.panel = None

    def destroy(self):
        self.detach_panel()
        self.state = None
        self.pushed = False

    def on_push(self, args):
        if self.is_screen(args):
            self.pushed = True
            self.closing = False
        else:
            preview = self.active_preview()
            if preview is not None:
                preview.drag.leave()

    def on_pop(self, args):
        if self.is_screen(args):
            overlay = self.panel.io if self.panel else None
            print("[EnderIO][IOPreview] screen.pop io_open={}".format(bool(overlay and overlay.visible)))
            self.detach_panel()
            self.request("close")
            self.pushed = False
            self.state = None

    def on_state(self, args):
        if args.get("open"):
            # Opening is a handshake. A repeated or delayed handshake must never
            # overwrite a newer snapshot or revive a session waiting to close.
            if args["session"] <= self.last_session:
                return
            self.last_session = args["session"]
            self.detach_panel()
            self.state = args
        elif (self.state is not None and self.state["session"] == args["session"]
              and not self.state.get("closed")):
            self.state = args
            if self.panel and not args.get("closed"):
                self.panel.draw(args)

    def request(self, option, **fields):
        if self.state is not None:
            self.system.NotifyToServer(MENU_ACTION, dict(fields, session=self.state["session"], option=option))

    def update(self):
        if not self.pushed or self.closing or self.state is None:
            return
        node = clientApi.GetTopUINode()
        if node is None or not node.GetBaseUIControl(self.root + self.marker):
            return
        if self.state.get("closed"):
            self.closing = True
            print("[EnderIO][IOPreview] server requested screen.pop")
            clientApi.PopTopUI()
            return
        if self.panel is None:
            self.panel = self.create_panel(node, self.root, self.request)
            self.request("ready")
        return self.panel
