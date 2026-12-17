import mod.server.extraServerApi as serverApi

from EnderIOScripts.alloy import BLOCK as ALLOY_BLOCK
from EnderIOScripts.alloy.server import AlloySmelter
from EnderIOScripts.armory.dark_steel_sword import SwordHeadDrops
from EnderIOScripts.block_faces import FACES
from EnderIOScripts.conduits.fluid import FLUID_INTERVAL_SECONDS
from EnderIOScripts.conduits.item_transfer import TRANSFER_INTERVAL_SECONDS
from EnderIOScripts.conduits.network import ConduitNetwork
from EnderIOScripts.conduits.mining import MINING_EVENT
from EnderIOScripts.conduits.port_views import INTEREST_EVENT
from EnderIOScripts.conduits.ports import NON_ENDPOINT_BLOCKS, VANILLA_PORT_USE_BLOCKS
from EnderIOScripts.fire_crafting.manager import FireCraftingManager
from EnderIOScripts.item_recovery import ItemRecovery
from EnderIOScripts.machines import MENU_ACTION, MODEL_REQUEST
from EnderIOScripts.machines.menu import MachineMenus
from EnderIOScripts.machines.model_sync import MachineModelSync
from EnderIOScripts.sag_mill import BLOCK as SAG_BLOCK
from EnderIOScripts.sag_mill.server import SagMill
from EnderIOScripts.slice_and_splice import BLOCK as SLICER_BLOCK
from EnderIOScripts.slice_and_splice.server import SliceAndSplice
from EnderIOScripts.soul_binder.server import SoulBinder
from EnderIOScripts.tools.creative_power import CreativePower
from EnderIOScripts.tools.soul_vial import CAPTURE_EVENT
from EnderIOScripts.tools.soul_vial.server import SoulVials
from EnderIOScripts.stirling import BLOCK as STIRLING_BLOCK
from EnderIOScripts.stirling.server import StirlingGenerator


ServerSystem = serverApi.GetServerSystemCls()


class EnderIOServer(ServerSystem):
    def __init__(self, namespace, system_name):
        ServerSystem.__init__(self, namespace, system_name)
        self.engine_namespace = serverApi.GetEngineNamespace()
        self.engine_system = serverApi.GetEngineSystemName()
        factory = serverApi.GetEngineCompFactory()
        level_id = serverApi.GetLevelId()
        self.factory = factory
        self.level_id = level_id
        self.game = factory.CreateGame(level_id)
        self.block_entities = factory.CreateBlockEntityData(level_id)
        self.blocks = factory.CreateBlockInfo(level_id)
        self.redstone = factory.CreateRedStone(level_id)
        self.chunks = factory.CreateChunkSource(level_id)
        self.iml = None
        self.recovery = None
        self.transfer_timer = None
        self.network_timers = []
        self.fast_phase = False
        self.conduits = ConduitNetwork(self)
        self.fire_crafting = FireCraftingManager(self)
        self.soul_vials = SoulVials(self)
        self.head_drops = SwordHeadDrops(self)
        self.machine_menus = MachineMenus(self)
        self.creative_power = CreativePower()
        self.stirling = StirlingGenerator(self)
        self.alloy = AlloySmelter(self)
        self.sag_mill = SagMill(self)
        self.slice_and_splice = SliceAndSplice(self)
        self.machines = {STIRLING_BLOCK: self.stirling, ALLOY_BLOCK: self.alloy,
                         SAG_BLOCK: self.sag_mill, SLICER_BLOCK: self.slice_and_splice,
                         SoulBinder.block: SoulBinder(self)}
        self.machine_models = MachineModelSync(self, self.machines, serverApi.GetPlayerList)
        self.listeners = (
            ("MobDieEvent", self.head_drops, self.head_drops.on_mob_death),
            ("PlayerDieEvent", self.head_drops, self.head_drops.on_player_death),
            ("ServerEntityTryPlaceBlockEvent", self.conduits.parts, self.conduits.parts.on_place),
            ("ServerItemUseOnEvent", self, self.on_item_use),
            ("ServerPlayerTryDestroyBlockEvent", self.conduits.parts, self.conduits.parts.on_break),
            ("ItemUseOnAfterServerEvent", self.fire_crafting, self.fire_crafting.on_item_used),
            ("ServerPlaceBlockEntityEvent", self.conduits, self.conduits.on_bundle_placed),
            ("BlockRemoveServerEvent", self, self.on_block_removed),
            ("BlockNeighborChangedServerEvent", self.conduits, self.conduits.on_neighbor_changed),
            ("ChunkLoadedServerEvent", self.conduits, self.conduits.on_chunk_loaded),
            ("ChunkAcquireDiscardedServerEvent", self, self.on_chunk_unloaded),
            ("LoadServerAddonScriptsAfter", self, self.on_addons_loaded),
            ("ServerBlockUseEvent", self, self.on_block_use),
            ("PlayerTryPutCustomContainerItemServerEvent", self, self.on_container_put),
            ("PlayerTryAddCustomContainerItemServerEvent", self, self.on_container_add),
            ("PlayerTryRemoveCustomContainerItemServerEvent", self, self.on_container_remove),
            ("PlayerAddCustomContainerItemServerEvent", self.conduits.menu, self.conduits.menu.on_slot_changed),
            ("PlayerRemoveCustomContainerItemServerEvent", self.conduits.menu, self.conduits.menu.on_slot_changed),
            ("AddServerPlayerEvent", self.conduits.menu, self.conduits.menu.on_join),
            ("PlayerIntendLeaveServerEvent", self.conduits.menu, self.conduits.menu.on_intend_leave),
            ("DelServerPlayerEvent", self, self.on_player_left),
            ("ServerBlockEntityTickEvent", self, self.on_machine_tick),
        )
        for event, receiver, handler in self.listeners:
            self.ListenForEvent(self.engine_namespace, self.engine_system, event, receiver, handler)
        self.ListenForEvent("enderio", "client", CAPTURE_EVENT, self.soul_vials, self.soul_vials.capture)
        self.ListenForEvent("enderio", "client", "ConduitPortAction", self.conduits.menu, self.conduits.menu.on_action)
        self.ListenForEvent("enderio", "client", INTEREST_EVENT, self.conduits.views, self.conduits.views.on_interest)
        self.ListenForEvent("enderio", "client", MINING_EVENT, self.conduits.parts.mining, self.conduits.parts.mining.on_hint)
        self.ListenForEvent("enderio", "client", MENU_ACTION, self.machine_menus, self.machine_menus.on_action)
        self.ListenForEvent("enderio", "client", MODEL_REQUEST, self.machine_models, self.machine_models.on_request)

    def on_item_use(self, args):
        self.soul_vials.release(args)
        self.conduits.parts.on_item_use(args)

    def on_player_left(self, args):
        self.conduits.menu.on_leave(args)
        self.conduits.views.on_leave(args)
        self.conduits.parts.mining.forget(args["id"])
        self.machine_menus.leave(args["id"])

    def on_block_use(self, args):
        self.conduits.parts.on_block_use(args)
        self.conduits.menu.on_use(args)
        machine = self.machines.get(args.get("blockName"))
        if machine is not None:
            machine.on_use(args)

    def on_machine_tick(self, args):
        if args.get("blockName") == CreativePower.block and self.iml is not None:
            self.creative_power.on_tick(self, args)
            return
        machine = self.machines.get(args.get("blockName"))
        if machine is not None:
            machine.on_tick(args)

    def container_machine(self, args):
        player = args.get("playerId")
        position = (args.get("x"), args.get("y"), args.get("z"))
        if player is not None and None not in position:
            dimension = self.factory.CreateDimension(player).GetPlayerDimensionId()
            return self.machines.get(self.block_at(dimension, position))

    def on_container_add(self, args):
        self.on_container_put(args, adding=True)

    def on_container_put(self, args, adding=False):
        if args.get("collectionType") != "netease_container":
            self.conduits.menu.on_try_put(args)
            return
        machine = self.container_machine(args)
        if machine is not None:
            handler = getattr(machine, "on_add", machine.on_put) if adding else machine.on_put
            handler(args)

    def on_container_remove(self, args):
        if args.get("collectionType") != "netease_container":
            self.conduits.menu.on_try_remove(args)
            return
        on_remove = getattr(self.container_machine(args), "on_remove", None)
        if on_remove is not None:
            on_remove(args)

    def on_addons_loaded(self, args):
        if self.iml is not None:
            return
        iml = serverApi.GetSystem("fe", "energy")
        if getattr(iml, "api_version", None) != 1:
            print("[EnderIO] Industrial Mod Lib API v1 is required")
            return
        self.iml = iml
        iml.register_block(CreativePower.block, self.creative_power.energy_port)
        self.conduits.energy.register()
        for machine in self.machines.values():
            machine.register()
        whitelist = self.factory.CreateBlockUseEventWhiteList(self.level_id)
        for identifier in VANILLA_PORT_USE_BLOCKS:
            whitelist.AddBlockItemListenForUseEvent(identifier + ":*")
        self.recovery = ItemRecovery(self.factory.CreateExtraData(self.level_id))
        self.network_timers = [self.game.AddRepeatedTimer(0.1, self.conduits.redstone.tick),
                               self.game.AddRepeatedTimer(0.5, self.transfer_fast_items)]
        if hasattr(iml, "get_block_fluid_handler"):
            self.network_timers.append(self.game.AddRepeatedTimer(FLUID_INTERVAL_SECONDS, self.conduits.fluid.tick))
        self.transfer_timer = self.game.AddRepeatedTimer(TRANSFER_INTERVAL_SECONDS, self.transfer_items)
        self.conduits.refresh_loaded_ports()

    def block_at(self, dimension, position):
        if self.chunks.CheckChunkState(dimension, position):
            return (self.blocks.GetBlockNew(position, dimension) or {}).get("name")
        return None

    def item_port(self, dimension, position, face, block_name=None):
        if self.iml is None:
            return None
        if block_name is None:
            block_name = self.block_at(dimension, position)
        if block_name in NON_ENDPOINT_BLOCKS:
            return None
        return self.iml.get_block_capability(dimension, position, FACES[face], "item")

    def energy_port(self, dimension, position, face, block_name=None):
        if self.iml is None:
            return None
        if block_name is None:
            block_name = self.block_at(dimension, position)
        if block_name in NON_ENDPOINT_BLOCKS:
            return None
        return self.iml.get_block_energy(dimension, position, FACES[face])

    def fluid_port(self, dimension, position, face, block_name=None):
        name = block_name if block_name is not None else self.block_at(dimension, position)
        if name in NON_ENDPOINT_BLOCKS:
            return None
        return self.iml.get_block_fluid_handler(dimension, position, FACES[face]) if hasattr(self.iml, "get_block_fluid_handler") else None

    def transfer_fast_items(self):
        self.fast_phase = not self.fast_phase
        if self.fast_phase and self.recovery is not None:
            self.conduits.transfer_items(self.recovery, fast_only=True)

    def has_redstone_signal(self, dimension, position):
        return (self.conduits.redstone.output_to(dimension, position) > 0
                or (self.redstone.GetStrength(position, dimension) or 0) > 0
                or (self.redstone.GetBlockPoweredState(position, dimension) or 0) > 0)

    def on_block_removed(self, args):
        self.machine_menus.close_at(args["dimension"], (args["x"], args["y"], args["z"]))
        self.conduits.on_block_removed(args)

    def on_chunk_unloaded(self, args):
        self.fire_crafting.on_chunk_unloaded(args)
        self.conduits.on_chunk_unloaded(args)

    def transfer_items(self):
        if self.recovery is not None:
            self.recovery.update(self.item_port)
            self.conduits.transfer_items(self.recovery)

    def Update(self):
        self.fire_crafting.update()
        self.conduits.parts.handled.clear()
        self.soul_vials.captured_this_tick.clear()
        self.conduits.parts.mining.update()
        self.machine_menus.update()
        for machine in self.machines.values():
            machine.update()
        self.conduits.update()

    def Destroy(self):
        self.conduits.close()
        self.machine_menus.sessions.clear()
        for timer in self.network_timers:
            self.game.CancelTimer(timer)
        self.network_timers = []
        if self.transfer_timer is not None:
            self.game.CancelTimer(self.transfer_timer)
            self.transfer_timer = None
        for event, receiver, handler in self.listeners:
            self.UnListenForEvent(self.engine_namespace, self.engine_system, event, receiver, handler)
        self.UnListenForEvent("enderio", "client", CAPTURE_EVENT, self.soul_vials, self.soul_vials.capture)
        self.UnListenForEvent("enderio", "client", "ConduitPortAction", self.conduits.menu, self.conduits.menu.on_action)
        self.UnListenForEvent("enderio", "client", INTEREST_EVENT, self.conduits.views, self.conduits.views.on_interest)
        self.UnListenForEvent("enderio", "client", MINING_EVENT, self.conduits.parts.mining, self.conduits.parts.mining.on_hint)
        self.UnListenForEvent("enderio", "client", MENU_ACTION, self.machine_menus, self.machine_menus.on_action)
        self.UnListenForEvent("enderio", "client", MODEL_REQUEST, self.machine_models, self.machine_models.on_request)
