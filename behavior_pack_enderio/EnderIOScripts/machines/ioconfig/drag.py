class PreviewDrag(object):
    """Translate captured button input into fractions of the GUI width and height."""

    def __init__(self, control, api, screen_size, rotate, pick):
        self.api = api
        self.screen_size = screen_size
        self.rotate = rotate
        self.pick = pick
        self.touch_target = control("/drag").asButton()
        self.mouse_target = control("/mouse").asButton()
        self.pressed = control("/mouse/pressed")
        self.button = None
        self.sync_input()
        button = self.touch_target
        button.AddTouchEventParams({"isSwallow": True})
        button.SetButtonTouchDownCallback(self.start)
        button.SetButtonTouchMoveCallback(self.touch_move)
        button.SetButtonTouchUpCallback(self.finish)
        button.SetButtonTouchCancelCallback(self.stop)
        button.SetButtonScreenExitCallback(self.leave)
        if api.GetPlatform() == 0:
            self.mouse_target.AddHoverEventParams()
            self.mouse_target.SetButtonHoverInCallback(self.hover_in)

    def stop(self, args=None):
        self.previous = None
        self.dragged = False

    def leave(self, args=None):
        self.stop()
        self.mouse = None

    def sync_input(self):
        desktop = self.api.GetPlatform() == 0 and not self.api.IsTouchWithMouse()
        target = self.mouse_target if desktop else self.touch_target
        if target is not self.button:
            self.leave()
            self.button = target
            self.touch_target.SetVisible(not desktop)
            self.mouse_target.SetVisible(desktop)

    def measure(self):
        width, height = self.screen_size()
        if min(width, height) <= 0:
            return False
        self.gui_size = float(width), float(height)
        x, y = self.button.GetGlobalPosition()
        w, h = self.button.GetSize()
        self.bounds = (x / self.gui_size[0], y / self.gui_size[1],
                       (x + w) / self.gui_size[0], (y + h) / self.gui_size[1])
        return True

    def start(self, args):
        if self.button is self.touch_target:
            self.stop()
            if self.measure():
                self.press = self.previous = self.gui_point(args)

    def gui_point(self, args):
        return args["TouchPosX"] / self.gui_size[0], args["TouchPosY"] / self.gui_size[1]

    def touch_move(self, args):
        if self.previous is not None and self.button is self.touch_target:
            self.move(self.gui_point(args))

    def hover_in(self, args):
        if self.previous is None:
            self.calibrate(args)

    def calibrate(self, args):
        if self.button is not self.mouse_target or not self.measure():
            return None
        anchor = self.gui_point(args) if "TouchPosX" in args and "TouchPosY" in args else None
        if anchor is None and self.mouse is not None:
            cursor = self.mouse_point()
            if cursor is None:
                self.leave()
            return cursor
        factory = self.api.GetEngineCompFactory()
        self.mouse = factory.CreateActorMotion(self.api.GetLocalPlayerId())
        point = self.mouse.GetMousePosition()
        if point is None:
            self.leave()
            return anchor
        pixel_size = factory.CreateGame(self.api.GetLevelId()).GetScreenSize()
        sizes = [self.gui_size]
        if pixel_size and min(pixel_size) > 0:
            sizes.append(pixel_size)

        if anchor is None:
            # A button binding may only carry its action. Its hit target still
            # constrains the possible units when the screen opened under the mouse.
            for size in sizes:
                candidate = tuple(v / float(s) for v, s in zip(point, size))
                if self.contains(candidate):
                    self.mouse_size, self.mouse_offset = size, (0, 0)
                    return candidate
            self.leave()
            return None

        def distance(size):
            return sum(abs(value / float(extent) - start) for value, extent, start in zip(point, size, anchor))
        self.mouse_size = min(sizes, key=distance)
        self.mouse_offset = tuple(start - value / float(extent)
                                  for start, value, extent in zip(anchor, point, self.mouse_size))
        return anchor

    def mouse_point(self):
        point = self.mouse.GetMousePosition()
        if point is not None:
            return tuple(value / float(extent) + offset
                         for value, extent, offset in zip(point, self.mouse_size, self.mouse_offset))

    def mouse_rotate(self, args):
        if self.button is not self.mouse_target:
            return
        self.stop()
        if args.get("ButtonState") == 0 or args.get("TouchEvent") in (0, 3):
            return
        point = self.calibrate(args)
        if self.mouse is not None and point is not None and self.contains(point):
            self.previous = point

    def mouse_pick(self, args):
        if self.button is not self.mouse_target:
            return
        self.stop()
        point = self.calibrate(args)
        if point is not None and self.contains(point):
            self.pick_at(point)

    def poll(self):
        self.sync_input()
        if self.button is self.mouse_target and self.previous is not None:
            point = self.mouse_point()
            if point is None:
                return
            # The pressed visual can disappear off the button as well as on release.
            # Skip that movement even if the native container swallowed the Up action.
            if not self.pressed.GetVisible():
                self.previous = point
                return
            self.move(point)

    def finish(self, args):
        if self.button is not self.touch_target:
            return
        if self.previous is not None:
            if "TouchPosX" in args and "TouchPosY" in args:
                self.move(self.gui_point(args))
            if not self.dragged and self.contains(self.previous):
                self.pick_at(self.previous)
        self.stop()

    def pick_at(self, point):
        left, top, right, bottom = self.bounds
        self.pick((point[0] - (left + right) * 0.5) * self.gui_size[0],
                  (point[1] - (top + bottom) * 0.5) * self.gui_size[1])

    def contains(self, point):
        left, top, right, bottom = self.bounds
        return left <= point[0] <= right and top <= point[1] <= bottom

    def move(self, point):
        if not self.contains(point) or not self.contains(self.previous):
            # Sample outside the viewport without rotating or ending the gesture.
            # Re-enter at the new position so the off-screen distance adds no turn.
            self.previous = point
            self.dragged = True
            return
        if point != self.previous:
            if self.button is self.touch_target and not self.dragged:
                travel = sum(((a - b) * size) ** 2 for a, b, size in zip(point, self.press, self.gui_size))
                if travel < 4.0:
                    return
                self.dragged = True
            dx, dy = point[0] - self.previous[0], point[1] - self.previous[1]
            self.previous = point
            self.rotate(dx, dy)
