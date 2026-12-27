# -*- coding: utf-8 -*-
import mod.client.extraClientApi as clientApi

from EnderIOScripts.alloy import BLOCK as ALLOY_BLOCK, EFFECT as ALLOY_EFFECT
from EnderIOScripts.alloy.client import AlloyView
from EnderIOScripts.tools.soul_vial import RESULT_EVENT
from EnderIOScripts.tools.soul_vial.client import filter_release, liquid_release, request_capture, show_result
from EnderIOScripts.item_stack import include_item_data
from EnderIOScripts.fluids import prevent_container_placement
from EnderIOScripts.conduits import PORT_SCREEN
from EnderIOScripts.conduits.client.display import PortDisplay
from EnderIOScripts.conduits.client.screen import ConduitPortScreen
from EnderIOScripts.conduits.port_views import APPEARANCE_EVENT
from EnderIOScripts.conduits.ports import VANILLA_PORT_USE_BLOCKS
from EnderIOScripts.machines import MENU_STATE, MODEL_STATE
from EnderIOScripts.machines.client.model_display import MachineModelDisplay
from EnderIOScripts.sag_mill import BLOCK as SAG_BLOCK, EFFECT as SAG_EFFECT
from EnderIOScripts.sag_mill.client import SagMillView
from EnderIOScripts.slice_and_splice import BLOCK as SLICER_BLOCK, EFFECT as SLICER_EFFECT
from EnderIOScripts.slice_and_splice.client import SlicerView
from EnderIOScripts.soul_binder import BLOCK as BINDER_BLOCK, EFFECT as BINDER_EFFECT
from EnderIOScripts.soul_binder.client import SoulBinderView
from EnderIOScripts.stirling import BLOCK as STIRLING_BLOCK, EFFECT as STIRLING_EFFECT
from EnderIOScripts.stirling.client import StirlingView
from EnderIOScripts.power import BANKS, ENGINE, VAT
from EnderIOScripts.power.client import CapacitorBankView, SoulEngineView, VatView
from EnderIOScripts.fluids import TANK, PRESSURIZED
from EnderIOScripts.fluids.client import TankView


ClientSystem = clientApi.GetClientSystemCls()
NATIVE_SCREEN_NAME = PORT_SCREEN.split(".")[1]
MACHINE_PROXY = "EnderIOScripts.machines.client.proxy.MachineScreenProxy"
NATIVE_ROOT = "/variables_button_mappings_and_controls/safezone_screen_matrix/inner_matrix/safezone_screen_panel/root_screen_panel"


class EnderIOClient(ClientSystem):
    def __init__(self, namespace, name):
        ClientSystem.__init__(self, namespace, name)
        self.panel = None
        self.ready = False
        self.vial_to_release = None
        self.vial_sequence = 0
        self.vial_touch_active = False
        include_item_data(clientApi.GetEngineCompFactory().CreateItem(clientApi.GetLevelId()),
                          ("PlayerTryPutCustomContainerItemClientEvent", "PlayerTryAddCustomContainerItemClientEvent"))
        self.port_state = None
        self.port_pushed = False
        self.port_closing = False
        engine = (clientApi.GetEngineNamespace(), clientApi.GetEngineSystemName())
        self.display = PortDisplay(self, clientApi.GetEngineCompFactory(), clientApi.GetLevelId())
        self.engine = SoulEngineView(self, NATIVE_ROOT)
        self.bank = CapacitorBankView(self, NATIVE_ROOT)
        self.vat = VatView(self, NATIVE_ROOT)
        self.tank = TankView(self, NATIVE_ROOT)
        self.stirling = StirlingView(self, NATIVE_ROOT)
        self.alloy = AlloyView(self, NATIVE_ROOT)
        self.sag_mill = SagMillView(self, NATIVE_ROOT)
        self.slicer = SlicerView(self, NATIVE_ROOT)
        self.soul_binder = SoulBinderView(self, NATIVE_ROOT)
        self.processing_views = (self.alloy, self.sag_mill, self.slicer, self.soul_binder, self.vat)
        supported = (STIRLING_BLOCK, ALLOY_BLOCK, SAG_BLOCK, SLICER_BLOCK, BINDER_BLOCK,
                     ENGINE, VAT, TANK, PRESSURIZED) + tuple(BANKS)
        self.machine_models = MachineModelDisplay(self, clientApi, supported)
        self.machine_views = {view.screen: view for view in (self.stirling, self.engine, self.tank, self.bank)
                              + self.processing_views}
        self.proxy_screens = []
        if clientApi.GetPlatform() == 0:
            manager = clientApi.GetNativeScreenManagerCls().instance()
            for screen in self.machine_views:
                if manager.RegisterScreenProxy(screen, MACHINE_PROXY):
                    self.proxy_screens.append(screen)
                else:
                    print("[EnderIO] could not register machine mouse bindings for " + screen)
        engine_events = (
            ("UiInitFinished", self, self.register),
            ("OnLocalPlayerStopLoading", self.display, self.display.on_world_ready),
            ("ModBlockEntityLoadedClientEvent", self, self.on_block_model_loaded),
            ("ChunkAcquireDiscardedClientEvent", self, self.on_chunk_unloaded),
            ("DimensionChangeClientEvent", self, self.on_dimension_changed),
            ("OnScriptTickClient", self, self.on_tick),
            ("GameRenderTickEvent", self, self.on_render_frame),
            ("PushScreenEvent", self, self.on_screen_pushed),
            ("PopScreenEvent", self, self.on_screen_popped),
            ("PlayerTryPutCustomContainerItemClientEvent", self, self.on_machine_put),
            ("PlayerTryAddCustomContainerItemClientEvent", self, self.on_machine_add),
            ("PlayerTryRemoveCustomContainerItemClientEvent", self, self.on_machine_remove),
            ("RightClickBeforeClientEvent", self, self.on_right_click),
            ("TapBeforeClientEvent", self, self.on_tap),
            ("HoldBeforeClientEvent", self, self.on_hold),
            ("TapOrHoldReleaseClientEvent", self, self.on_touch_end),
            ("ClientItemUseOnEvent", self, self.on_item_use),
            ("LiquidClippedClientEvent", self, self.on_liquid_use),
            ("StartDestroyBlockClientEvent", self.display, self.display.on_touch_mine),
            ("PlayerTryDestroyBlockClientEvent", self.display, self.display.on_touch_mine),
        )
        # The SDK looks up the handler by name on its registered receiver.
        self.listeners = tuple(engine + event for event in engine_events) + (
            ("enderio", "server", "ConduitPortState", self, self.show_port),
            ("enderio", "server", APPEARANCE_EVENT, self.display, self.display.on_appearance),
            ("enderio", "server", MENU_STATE, self, self.on_machine_state),
            ("enderio", "server", MODEL_STATE, self.machine_models, self.machine_models.on_state),
            ("enderio", "server", "SoulEngineEffect", self.engine, self.engine.on_effect),
            ("enderio", "server", STIRLING_EFFECT, self.stirling, self.stirling.on_effect),
            ("enderio", "server", ALLOY_EFFECT, self.alloy, self.alloy.on_effect),
            ("enderio", "server", SAG_EFFECT, self.sag_mill, self.sag_mill.on_effect),
            ("enderio", "server", SLICER_EFFECT, self.slicer, self.slicer.on_effect),
            ("enderio", "server", BINDER_EFFECT, self.soul_binder, self.soul_binder.on_effect),
            ("enderio", "server", RESULT_EVENT, self, self.on_vial_result),
        )
        for listener in self.listeners:
            self.ListenForEvent(*listener)

    def on_vial_result(self, args):
        show_result(args)

    def on_right_click(self, args):
        if not self.ready or not request_capture(self, args, False):
            self.display.on_right_click(args)

    def on_tap(self, args):
        if not self.use_vial_touch(args):
            self.display.on_tap(args)

    def on_hold(self, args):
        self.use_vial_touch(args)

    def use_vial_touch(self, args):
        if not self.ready or args.get("cancel"):
            return False
        if self.vial_touch_active:
            args["cancel"] = True
            return True
        handled = request_capture(self, args, True)
        self.vial_touch_active = handled or self.vial_to_release is not None
        return self.vial_touch_active

    def on_touch_end(self, args):
        self.vial_touch_active = False
        self.vial_to_release = None

    def on_item_use(self, args):
        prevent_container_placement(args, clientApi.GetEngineCompFactory())
        filter_release(self, args)

    def on_liquid_use(self, args):
        liquid_release(self, args)

    def on_block_model_loaded(self, args):
        self.display.on_model_loaded(args)
        self.machine_models.on_load(args)

    def on_chunk_unloaded(self, args):
        self.display.on_chunk_unloaded(args)
        self.machine_models.clear((args["dimension"], args["chunkPosX"], args["chunkPosZ"]))

    def on_dimension_changed(self, args):
        self.display.on_dimension_changed(args)
        if args["playerId"] == clientApi.GetLocalPlayerId():
            self.machine_models.clear()

    def register(self, args):
        factory = clientApi.GetEngineCompFactory()
        whitelist = factory.CreateBlockUseEventWhiteList(clientApi.GetLevelId())
        for identifier in VANILLA_PORT_USE_BLOCKS:
            whitelist.AddBlockItemListenForUseEvent(identifier + ":*")
        self.ready = True

    def show_port(self, args):
        if args.get("busy"):
            clientApi.GetEngineCompFactory().CreateGame(clientApi.GetLevelId()).SetTipMessage("此端口正在使用")
            return
        if args.get("open"):
            if self.panel is not None and self.panel.session != args["session"]:
                self.panel = None
            self.port_state = args
            self.port_closing = False
            return
        if self.port_state is None or self.port_state["session"] != args["session"]:
            return
        if args.get("closed"):
            self.port_closing = True
            return
        self.port_state = args
        if self.panel is not None and self.panel.session == args["session"]:
            self.panel.set_state(args)

    @staticmethod
    def is_port_screen(args):
        return args.get("screenDef") == PORT_SCREEN or args.get("screenName") in (PORT_SCREEN, NATIVE_SCREEN_NAME)

    def on_screen_pushed(self, args):
        self.on_touch_end(args)
        for view in self.machine_views.values():
            view.on_push(args)
        if self.is_port_screen(args):
            self.port_pushed = True

    def on_screen_popped(self, args):
        for view in self.machine_views.values():
            view.on_pop(args)
        if not self.is_port_screen(args):
            return
        state = self.port_state
        self.panel = None
        self.port_state = None
        self.port_pushed = False
        self.port_closing = False
        if state is not None:
            self.NotifyToServer("ConduitPortAction", {"session": state["session"], "option": "close"})

    def on_machine_put(self, args):
        for view in self.machine_views.values():
            view.on_put(args)

    def on_machine_add(self, args):
        for view in self.machine_views.values():
            view.on_add(args)

    def on_machine_remove(self, args):
        for view in self.processing_views + (self.tank,):
            view.on_remove(args)

    def on_machine_state(self, args):
        view = self.machine_views.get(args.get("screen"))
        if view is not None:
            view.on_state(args)

    def on_tick(self):
        self.display.on_tick()
        self.machine_models.tick()
        self.update_port()
        for view in self.machine_views.values():
            view.update()

    def on_render_frame(self, args=None):
        for view in self.processing_views:
            if view.panel is not None and not view.state.get("closed"):
                view.panel.render_progress()
        for view in self.machine_views.values():
            preview = view.active_preview()
            if preview is not None:
                preview.render_frame()

    def update_port(self):
        if not self.port_pushed or self.port_state is None:
            return
        if self.panel is None or self.port_closing:
            # The engine creates the native screen, so obtain its controls after it is pushed.
            node = clientApi.GetTopUINode()
            if node is None:
                return
            if not node.GetBaseUIControl(NATIVE_ROOT + "/panel/port_marker"):
                return
            if self.port_closing:
                clientApi.PopTopUI()
                return
            self.panel = ConduitPortScreen(self, node, NATIVE_ROOT, self.port_state)
            self.panel.Create()
            self.panel.request("ready", None)
        self.panel.Update()

    def Destroy(self):
        self.machine_models.clear()
        for view in self.machine_views.values():
            view.destroy()
        for screen in self.proxy_screens:
            clientApi.GetNativeScreenManagerCls().instance().UnRegisterScreenProxy(screen, MACHINE_PROXY)
        self.display.actors.shutdown()
        for listener in self.listeners:
            self.UnListenForEvent(*listener)
