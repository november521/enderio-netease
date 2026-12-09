import mod.server.extraServerApi as serverApi

from EnderIOScripts.block_faces import FACES
from EnderIOScripts.conduits.item_transfer import TRANSFER_INTERVAL_SECONDS
from EnderIOScripts.conduits.network import ConduitNetwork
from EnderIOScripts.conduits.port_views import INTEREST_EVENT
from EnderIOScripts.conduits.ports import NON_ENDPOINT_BLOCKS, VANILLA_PORT_USE_BLOCKS
from EnderIOScripts.fire_crafting.manager import FireCraftingManager
from EnderIOScripts.item_recovery import ItemRecovery
from EnderIOScripts.machines import MENU_ACTION, MODEL_REQUEST
from EnderIOScripts.machines.menu import MachineMenus
from EnderIOScripts.machines.model_sync import MachineModelSync
from EnderIOScripts.stirling import BLOCK as STIRLING_BLOCK, COLLECTION as STIRLING_COLLECTION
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
        self.conduits = ConduitNetwork(self)
        self.fire_crafting = FireCraftingManager(self)
        self.machine_menus = MachineMenus(self)
        self.stirling = StirlingGenerator(self)
        self.machine_models = MachineModelSync(self, {STIRLING_BLOCK: self.stirling}, serverApi.GetPlayerList)
        self.listeners = (
            ("ItemUseOnAfterServerEvent", self.fire_crafting, self.fire_crafting.on_item_used),
            ("ServerPlaceBlockEntityEvent", self.conduits, self.conduits.on_bundle_placed),
            ("BlockRemoveServerEvent", self, self.on_block_removed),
            ("BlockNeighborChangedServerEvent", self.conduits, self.conduits.on_neighbor_changed),
            ("ChunkLoadedServerEvent", self.conduits, self.conduits.on_chunk_loaded),
            ("ChunkAcquireDiscardedServerEvent", self, self.on_chunk_unloaded),
            ("LoadServerAddonScriptsAfter", self, self.on_addons_loaded),
            ("ServerBlockUseEvent", self, self.on_block_use),
            ("PlayerTryPutCustomContainerItemServerEvent", self, self.on_container_put),
            ("PlayerTryAddCustomContainerItemServerEvent", self, self.on_container_put),
            ("PlayerTryRemoveCustomContainerItemServerEvent", self.conduits.menu, self.conduits.menu.on_try_remove),
            ("PlayerAddCustomContainerItemServerEvent", self.conduits.menu, self.conduits.menu.on_slot_changed),
            ("PlayerRemoveCustomContainerItemServerEvent", self.conduits.menu, self.conduits.menu.on_slot_changed),
            ("AddServerPlayerEvent", self.conduits.menu, self.conduits.menu.on_join),
            ("PlayerIntendLeaveServerEvent", self.conduits.menu, self.conduits.menu.on_intend_leave),
            ("DelServerPlayerEvent", self, self.on_player_left),
            ("ServerBlockEntityTickEvent", self.stirling, self.stirling.on_tick),
        )
        for event, receiver, handler in self.listeners:
            self.ListenForEvent(self.engine_namespace, self.engine_system, event, receiver, handler)
        self.ListenForEvent("enderio", "client", "ConduitPortAction", self.conduits.menu, self.conduits.menu.on_action)
        self.ListenForEvent("enderio", "client", INTEREST_EVENT, self.conduits.views, self.conduits.views.on_interest)
        self.ListenForEvent("enderio", "client", MENU_ACTION, self.machine_menus, self.machine_menus.on_action)
        self.ListenForEvent("enderio", "client", MODEL_REQUEST, self.machine_models, self.machine_models.on_request)

    def on_player_left(self, args):
        self.conduits.menu.on_leave(args)
        self.conduits.views.on_leave(args)
        self.machine_menus.leave(args["id"])

    def on_block_use(self, args):
        self.conduits.menu.on_use(args)
        if args.get("blockName") == STIRLING_BLOCK:
            self.stirling.on_use(args)

    def on_container_put(self, args):
        if args.get("collectionType") == STIRLING_COLLECTION:
            self.stirling.on_put(args)
        else:
            self.conduits.menu.on_try_put(args)

    def on_addons_loaded(self, args):
        if self.iml is not None:
            return
        iml = serverApi.GetSystem("fe", "energy")
        if getattr(iml, "api_version", None) != 1:
            print("[EnderIO] IML API v1 unavailable")
            return
        self.iml = iml
        self.stirling.register()
        whitelist = self.factory.CreateBlockUseEventWhiteList(self.level_id)
        for identifier in VANILLA_PORT_USE_BLOCKS:
            whitelist.AddBlockItemListenForUseEvent(identifier + ":*")
        self.recovery = ItemRecovery(self.factory.CreateExtraData(self.level_id))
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

    def has_redstone_signal(self, dimension, position):
        return ((self.redstone.GetStrength(position, dimension) or 0) > 0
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
        self.machine_menus.update()
        self.stirling.update()
        self.conduits.update()

    def Destroy(self):
        self.conduits.close()
        self.machine_menus.sessions.clear()
        if self.transfer_timer is not None:
            self.game.CancelTimer(self.transfer_timer)
            self.transfer_timer = None
        for event, receiver, handler in self.listeners:
            self.UnListenForEvent(self.engine_namespace, self.engine_system, event, receiver, handler)
        self.UnListenForEvent("enderio", "client", "ConduitPortAction", self.conduits.menu, self.conduits.menu.on_action)
        self.UnListenForEvent("enderio", "client", INTEREST_EVENT, self.conduits.views, self.conduits.views.on_interest)
        self.UnListenForEvent("enderio", "client", MENU_ACTION, self.machine_menus, self.machine_menus.on_action)
        self.UnListenForEvent("enderio", "client", MODEL_REQUEST, self.machine_models, self.machine_models.on_request)
