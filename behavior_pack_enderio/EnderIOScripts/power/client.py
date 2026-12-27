# -*- coding: utf-8 -*-
from functools import partial

from EnderIOScripts.container_tooltip import set_label_text
from EnderIOScripts.fluids import liquid_name, liquid_texture
from EnderIOScripts.machines.capacitors import capacitor_level
from EnderIOScripts.machines.client.powered import CapacitorEnergyWidget, PoweredMachinePanel, STATUS
from EnderIOScripts.machines.client.progress import ProgressWidget
from EnderIOScripts.machines.client.view import LoopingMachineView
from EnderIOScripts.power import BANK_SCREEN, BANK_TIERS, ENGINE_SCREEN, VAT_SCREEN
from EnderIOScripts.power.bank_display import bank_variables


SOULS = {"minecraft:blaze": u"烈焰人", "minecraft:zombie": u"僵尸", "minecraft:husk": u"尸壳",
         "minecraft:zombie_villager": u"僵尸村民", "minecraft:creeper": u"苦力怕", "minecraft:enderman": u"末影人"}


class BankPanel(PoweredMachinePanel):
    preview_entity = "enderio:basic_capacitor_bank_io_preview"
    model_name = "enderio_basic_capacitor_bank_io_preview"
    status_labels = None

    def __init__(self, node, root, request, conduit_at):
        super(BankPanel, self).__init__(node, root, request, conduit_at)
        self.bind("/panel/bank_picker/prev", lambda args: request("bank_step", value=-1))
        self.bind("/panel/bank_picker/next", lambda args: request("bank_step", value=1))

    def toggle_io(self, args):
        super(BankPanel, self).toggle_io(args)
        if self.state:
            self.draw_picker()

    def draw_machine(self, state, previous):
        super(BankPanel, self).draw_machine(state, previous)
        if not previous or any(state[k] != previous[k] for k in ("selected", "index", "members", "block")):
            self.draw_picker()

    def draw_picker(self):
        state = self.state
        visible = self.io.visible and state["members"] > 1
        self.get("/bank_picker").SetVisible(visible)
        if visible:
            name = (u"基础", u"高级", u"振动")[BANK_TIERS.index(state["block"])]
            title = u"%s   %d / %d" % (name, state["index"], state["members"])
            set_label_text(self.get("/bank_picker/title").asLabel(), title)
            set_label_text(self.get("/bank_picker/coords").asLabel(), u"%d, %d, %d" % tuple(state["selected"]))

    def preview_appearance(self, state):
        preview = super(BankPanel, self).preview_appearance(state)
        preview["molang_dict"].update(bank_variables(state["bank"]))
        preview["molang_dict"]["variable.eio_tier"] = float(BANK_TIERS.index(state["block"]))
        return preview

    def tip_content(self, topic):
        if topic == "energy":
            state = self.state
            charge = u"{:,} / {:,} FE".format(state["energy"], state["capacity"])
            rate = u"输入 {:,}  输出 {:,} FE/t".format(*state["rates"])
            if state["total"] > 1:
                return charge, rate, u"已加载 %d / %d 块" % (state["members"], state["total"])
            return charge, rate
        return super(BankPanel, self).tip_content(topic)


class CapacitorBankView(LoopingMachineView):
    title = "EnderIO Capacitor Bank"

    def __init__(self, system, root):
        panel = partial(BankPanel, conduit_at=system.display.preview_conduit)
        super(CapacitorBankView, self).__init__(system, root, BANK_SCREEN, "/panel/bank_marker", panel)

    def accepts(self, slot, stack, adding):
        return False

    def on_state(self, args):
        if "energy" in args:
            args["energy"], args["capacity"] = int(args["energy"]), int(args["capacity"])
            args["rates"] = [int(rate) for rate in args["rates"]]
        super(CapacitorBankView, self).on_state(args)


class LiquidPanel(CapacitorEnergyWidget, PoweredMachinePanel):
    status_labels = dict(STATUS, fluid=u"缺少合适的液体", unbound=u"请在灵魂绑定器中绑定灵魂",
                         blocked=u"输出罐已满或含有其他液体", empty=u"请放入匹配的两种原料")

    def __init__(self, node, root, request, conduit_at):
        super(LiquidPanel, self).__init__(node, root, request, conduit_at)
        for key in self.tanks:
            self.bind("/panel/" + key + "_hit", None, key)

    def draw_machine(self, state, previous):
        super(LiquidPanel, self).draw_machine(state, previous)
        for key in self.tanks:
            volume = key + "_mb"
            if (previous and state[key] == previous[key] and state[volume] == previous[volume]
                    and state.get("capacity") == previous.get("capacity")):
                continue
            # A drained vat retains the last ID. The empty panel has no sprite for it yet.
            if state[volume] and (not previous or not previous[volume] or state[key] != previous[key]):
                self.get("/" + key).asImage().SetSprite(liquid_texture(state[key]))
            self.clip("/" + key, state[volume] / float(self.limit))

    def tip_content(self, topic):
        if topic in self.tanks:
            amount = self.state[topic + "_mb"]
            name = liquid_name(self.state[topic]) if amount else u"空"
            return (u"%s  %d / %d mB" % (name, amount, self.limit),)
        return super(LiquidPanel, self).tip_content(topic)


class EnginePanel(LiquidPanel):
    preview_entity = "enderio:soul_engine_io_preview"
    model_name = "enderio_soul_engine_io_preview"
    tanks = ("input",)
    limit = 2000

    def draw_machine(self, state, previous):
        super(EnginePanel, self).draw_machine(state, previous)
        set_label_text(self.get("/soul").asLabel(), SOULS.get(state["soul"], u"未绑定灵魂"))
        fuel = liquid_name(state["fuel"]) if state["fuel"] else u""
        set_label_text(self.get("/amount").asLabel(), u"%s  %d mB" % (fuel, state["input_mb"]))


class VatPanel(ProgressWidget, LiquidPanel):
    progress_paths = ("/progress", "/flame")
    status_labels = dict(LiquidPanel.status_labels, full=u"等待写入原料槽")
    preview_entity = "enderio:vat_io_preview"
    model_name = "enderio_vat_io_preview"
    tanks = ("input", "output")
    limit = 8000
    has_energy = False

    def draw_machine(self, state, previous):
        if state["progress"] and (not previous or not previous["progress"] or previous["input"] != state["input"]):
            self.get("/progress").asImage().SetSprite(liquid_texture(state["input"]))
        super(VatPanel, self).draw_machine(state, previous)

    def tip_content(self, topic):
        if topic == "progress":
            if self.state["active"]:
                return (u"发酵进度 %d％" % int(self.state["progress"] * 100),)
            topic = "status"
        return super(VatPanel, self).tip_content(topic)


class SoulEngineView(LoopingMachineView):
    title = "EnderIO Soul Engine"
    sound = None
    effect_particles = ("minecraft:basic_smoke_particle", "enderio:machine_soul_flame")

    def __init__(self, system, root):
        panel = partial(EnginePanel, conduit_at=system.display.preview_conduit)
        super(SoulEngineView, self).__init__(system, root, ENGINE_SCREEN, "/panel/soul_engine_marker", panel)

    def accepts(self, slot, stack, adding):
        return slot == 0 and bool(capacitor_level(stack)) and not (adding and (self.state or {}).get("installed"))


class VatView(LoopingMachineView):
    title = "EnderIO Vat"

    def __init__(self, system, root):
        panel = partial(VatPanel, conduit_at=system.display.preview_conduit)
        super(VatView, self).__init__(system, root, VAT_SCREEN, "/panel/vat_marker", panel)

    def accepts(self, slot, stack, adding):
        # The server resolves native recipe tags from all active packs.
        return slot in (0, 1)
