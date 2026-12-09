"""Diagnostic variant only. Observe native input capture without rotating the model."""
from EnderIOScripts.machines.io_preview import MachinePreview as SingleModelPreview


class MachinePreview(SingleModelPreview):
    def __init__(self, control, model_name, api):
        super(MachinePreview, self).__init__(control, model_name, api)
        button = control("/drag").asButton()
        button.AddTouchEventParams({"isSwallow": True})
        button.SetButtonTouchDownCallback(self.down)
        button.SetButtonTouchMoveCallback(self.move)
        button.SetButtonTouchUpCallback(self.release)
        button.SetButtonTouchCancelCallback(self.release)
        button.SetButtonScreenExitCallback(self.release)
        button.SetButtonTouchMoveOutCallback(self.release)
        print("[EnderIO][IOInputProbe] bound")

    def down(self, args):
        self.pressed = True
        self.moved = False
        print("[EnderIO][IOInputProbe] down")

    def move(self, args):
        if self.pressed and not self.moved:
            self.moved = True
            print("[EnderIO][IOInputProbe] move")

    def release(self, args):
        if self.pressed:
            print("[EnderIO][IOInputProbe] release event={}".format(args.get("TouchEvent")))
        self.pressed = False

    def close(self):
        self.pressed = self.moved = False
        super(MachinePreview, self).close()
