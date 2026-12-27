import mod.server.extraServerApi as serverApi

from EnderIOScripts.alloy.server import AlloySmelter
from EnderIOScripts.api.soul import CONFIG as SOUL_CONFIG, SoulBindings
from EnderIOScripts.armory.dark_steel_sword import SwordHeadDrops
from EnderIOScripts.block_faces import FACES
from EnderIOScripts.conduits.fluid import FLUID_INTERVAL_SECONDS
from EnderIOScripts.conduits.item_transfer import TRANSFER_INTERVAL_SECONDS
from EnderIOScripts.conduits.network import ConduitNetwork
from EnderIOScripts.conduits.mining import MINING_EVENT
from EnderIOScripts.conduits.port_views import INTEREST_EVENT
from EnderIOScripts.conduits.ports import NON_ENDPOINT_BLOCKS, VANILLA_PORT_USE_BLOCKS
from EnderIOScripts.fire_crafting.manager import FireCraftingManager
from EnderIOScripts.fluids import CAPACITIES, prevent_container_placement
from EnderIOScripts.fluids.storage import FluidTank
from EnderIOScripts.item_recovery import ItemRecovery
from EnderIOScripts.item_stack import include_item_data, item_name, stack_count
from EnderIOScripts.machines import COLLECTION, MENU_ACTION, MODEL_REQUEST
from EnderIOScripts.machines.menu import MachineMenus
from EnderIOScripts.machines.model_sync import MachineModelSync
from EnderIOScripts.power import BANKS, CONFIG as POWER_CONFIG, PANELS
from EnderIOScripts.power.bank import CapacitorBank
from EnderIOScripts.power.bank_network import BankNetworks
from EnderIOScripts.power.machines import SoulEngine, Vat
from EnderIOScripts.power.placement import BankItemPort, Placement
from EnderIOScripts.power.solar import SolarPanels
from EnderIOScripts.sag_mill.server import SagMill
from EnderIOScripts.slice_and_splice.server import SliceAndSplice
from EnderIOScripts.soul_binder.server import SoulBinder
from EnderIOScripts.tools.creative_power import CreativePower
from EnderIOScripts.tools.soul_vial import CAPTURE_EVENT, RELEASE_EVENT
from EnderIOScripts.tools.soul_vial.server import SoulVials
from EnderIOScripts.stirling.server import StirlingGenerator


ServerSystem = serverApi.GetServerSystemCls()


class EnderIOServer(ServerSystem):
    def __init__(self, namespace, system_name):
        ServerSystem.__init__(self, namespace, system_name)
        engine = (serverApi.GetEngineNamespace(), serverApi.GetEngineSystemName())
        factory = serverApi.GetEngineCompFactory()
        level_id = serverApi.GetLevelId()
        self.factory = factory
        self.level_id = level_id
        include_item_data(factory.CreateItem(level_id), ("PlayerTryPutCustomContainerItemServerEvent",
                          "PlayerTryAddCustomContainerItemServerEvent", "ContainerItemChangedServerEvent"))
        self.game = factory.CreateGame(level_id)
        self.block_entities = factory.CreateBlockEntityData(level_id)
        self.blocks = factory.CreateBlockInfo(level_id)
        self.redstone = factory.CreateRedStone(level_id)
        self.chunks = factory.CreateChunkSource(level_id)
        self.iml = None
        self.recovery = None
        self.machine_clock = 0
        self.machine_audience = None
        self.network_timers = []
        self.fast_phase = False
        self.conduits = ConduitNetwork(self)
        self.fire_crafting = FireCraftingManager(self)
        self.soul_config = serverApi.GetModConfigJson(SOUL_CONFIG)
        self.souls = SoulBindings(self.soul_config["vials"])
        self.soul_vials = SoulVials(self)
        self.head_drops = SwordHeadDrops(self)
        self.machine_menus = MachineMenus(self)
        self.creative_power = CreativePower()
        self.solar = SolarPanels(self)
        self.power_placement = Placement(self)
        self.banks = BankNetworks(self)
        power_config = serverApi.GetModConfigJson(POWER_CONFIG)
        self.stirling = StirlingGenerator(self)
        self.alloy = AlloySmelter(self)
        self.sag_mill = SagMill(self)
        self.slice_and_splice = SliceAndSplice(self)
        self.machines = {m.block: m for m in (self.stirling, self.alloy, self.sag_mill,
                                              self.slice_and_splice, SoulBinder(self),
                                              SoulEngine(self, power_config), Vat(self, power_config))}
        self.machines.update({block: CapacitorBank(self, block) for block in BANKS})
        self.tanks = {block: FluidTank(self, block) for block in CAPACITIES}
        self.machines.update(self.tanks)
        self.machine_models = MachineModelSync(self, self.machines, serverApi.GetPlayerList)
        engine_events = (
            ("MobDieEvent", self.head_drops, self.head_drops.on_mob_death),
            ("PlayerDieEvent", self.head_drops, self.head_drops.on_player_death),
            ("ServerEntityTryPlaceBlockEvent", self, self.try_place),
            ("ServerItemUseOnEvent", self, self.on_item_use),
            ("InventoryItemChangedServerEvent", self.soul_vials, self.soul_vials.on_inventory_change),
            ("ContainerItemChangedServerEvent", self.soul_vials.dispenser, self.soul_vials.dispenser.on_slot),
            ("AddEntityServerEvent", self.soul_vials.dispenser, self.soul_vials.dispenser.on_drop),
            ("ServerPlayerTryDestroyBlockEvent", self, self.try_break),
            ("ItemUseOnAfterServerEvent", self.fire_crafting, self.fire_crafting.on_item_used),
            ("BlockRandomTickServerEvent", self.fire_crafting, self.fire_crafting.on_fire_water),
            ("ServerPlaceBlockEntityEvent", self, self.on_placed),
            ("DestroyBlockEvent", self.power_placement, self.power_placement.destroyed),
            ("BlockRemoveServerEvent", self, self.on_block_removed),
            ("BlockNeighborChangedServerEvent", self.conduits, self.conduits.on_neighbor_changed),
            ("ChunkLoadedServerEvent", self, self.on_chunk_loaded),
            ("ChunkAcquireDiscardedServerEvent", self, self.on_chunk_unloaded),
            ("LoadServerAddonScriptsAfter", self, self.on_addons_loaded),
            ("ServerBlockUseEvent", self, self.on_block_use),
            ("PlayerTryPutCustomContainerItemServerEvent", self, self.on_container_change),
            ("PlayerTryAddCustomContainerItemServerEvent", self, self.on_container_add),
            ("PlayerTryRemoveCustomContainerItemServerEvent", self, self.on_container_remove),
            ("PlayerAddCustomContainerItemServerEvent", self.conduits.menu, self.conduits.menu.on_slot_changed),
            ("PlayerRemoveCustomContainerItemServerEvent", self.conduits.menu, self.conduits.menu.on_slot_changed),
            ("AddServerPlayerEvent", self.conduits.menu, self.conduits.menu.on_join),
            ("PlayerIntendLeaveServerEvent", self.conduits.menu, self.conduits.menu.on_intend_leave),
            ("DelServerPlayerEvent", self, self.on_player_left),
            ("ServerBlockEntityTickEvent", self, self.on_machine_tick),
        )
        self.listeners = tuple(engine + event for event in engine_events) + (
            ("enderio", "client", CAPTURE_EVENT, self.soul_vials, self.soul_vials.capture),
            ("enderio", "client", RELEASE_EVENT, self.soul_vials, self.soul_vials.release),
            ("enderio", "client", "ConduitPortAction", self.conduits.menu, self.conduits.menu.on_action),
            ("enderio", "client", INTEREST_EVENT, self.conduits.views, self.conduits.views.on_interest),
            ("enderio", "client", MINING_EVENT, self.conduits.parts.mining, self.conduits.parts.mining.on_hint),
            ("enderio", "client", MENU_ACTION, self.machine_menus, self.machine_menus.on_action),
            ("enderio", "client", MODEL_REQUEST, self.machine_models, self.machine_models.on_request),
        )
        for listener in self.listeners:
            self.ListenForEvent(*listener)

    def on_player_left(self, args):
        self.soul_vials.last_release.pop(args["id"], None)
        self.soul_vials.icon_slots.pop(args["id"], None)
        self.conduits.menu.on_leave(args)
        self.conduits.views.on_leave(args)
        self.conduits.parts.mining.forget(args["id"])
        self.machine_menus.leave(args["id"])

    def on_item_use(self, args):
        # Sneaking with an item can bypass the native block-use path.
        if (args.get("blockName") in BANKS and not args.get("ret")
                and self.machines[args["blockName"]].interact(args["entityId"], args, "item")):
            args["ret"] = True
            return
        prevent_container_placement(args, self.factory)
        self.conduits.parts.on_item_use(args)

    def on_block_use(self, args):
        self.conduits.parts.on_block_use(args)
        self.conduits.menu.on_use(args)
        machine = self.machines.get(args.get("blockName"))
        if machine is not None:
            machine.on_use(args)

    def try_place(self, args):
        self.conduits.parts.on_place(args)
        self.power_placement.before_place(args)

    def on_placed(self, args):
        self.conduits.on_bundle_placed(args)
        self.power_placement.after_place(args)
        if args["blockName"] in BANKS:
            self.load_bank(args["dimension"], args)

    def load_bank(self, dim, row):
        block = row["blockName"]
        pos = row["posX"], row["posY"], row["posZ"]
        data = self.machines[block].data_at(dim, pos)
        if data is not None:
            self.banks.get(dim, pos, block, data)
        self.conduits.queue_port_refresh(dim, pos)

    def try_break(self, args):
        self.conduits.parts.on_break(args)
        self.power_placement.before_break(args)

    def on_chunk_loaded(self, args):
        self.conduits.on_chunk_loaded(args)
        self.banks.check_chunks.add((args["dimension"], args["chunkPosX"], args["chunkPosZ"]))
        for row in args.get("blockEntities") or ():
            if row["blockName"] in PANELS:
                self.solar.invalidate(args["dimension"], (row["posX"], row["posY"], row["posZ"]))
            elif row["blockName"] in BANKS:
                self.load_bank(args["dimension"], row)

    def on_machine_tick(self, args):
        if args.get("blockName") in PANELS:
            if self.iml is not None:
                self.solar.tick(args["dimension"], (args["posX"], args["posY"], args["posZ"]))
            return
        if args.get("blockName") == CreativePower.block and self.iml is not None:
            self.creative_power.on_tick(self, args)
            return
        machine = self.machines.get(args.get("blockName"))
        if machine is not None:
            machine.on_tick(args)

    def on_container_add(self, args):
        self.on_container_change(args, adding=True)

    def on_container_remove(self, args):
        self.on_container_change(args, removing=True)

    def on_container_change(self, args, adding=False, removing=False):
        if args.get("collectionType") != COLLECTION:
            menu = self.conduits.menu
            (menu.on_try_remove if removing else menu.on_try_put)(args)
            return
        player = args.get("playerId")
        pos = (args.get("x"), args.get("y"), args.get("z"))
        if player is None or None in pos:
            return
        dim = self.factory.CreateDimension(player).GetPlayerDimensionId()
        machine = self.machines.get(self.block_at(dim, pos))
        if machine is None:
            return
        # NetEase requires a reserved slot even for a menu with no machine inventory.
        if machine.inventory_type is None:
            args["cancel"] = True
            return
        if machine.items is None:
            return
        # Resolve the live block once. A pending delivery owns every slot.
        data = self.block_entities.GetBlockEntityData(dim, pos)
        if data is None or (data[machine.block] or {}).get("delivery"):
            args["cancel"] = True
            return
        stack = args.get("itemDict")
        if removing or not stack_count(stack) or item_name(stack) == "minecraft:air":
            return
        inventory = machine.inventory(dim, pos)
        if not machine.can_insert(data, inventory, args.get("collectionIndex"), stack, adding):
            args["cancel"] = True

    def on_addons_loaded(self, args):
        if self.iml is not None:
            return
        iml = serverApi.GetSystem("fe", "energy")
        if getattr(iml, "api_version", None) != 1:
            print("[EnderIO] Industrial Mod Lib API v1 is required")
            return
        self.iml = iml
        iml.register_block(CreativePower.block, self.creative_power.energy_port)
        self.solar.register()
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
        self.network_timers.append(self.game.AddRepeatedTimer(TRANSFER_INTERVAL_SECONDS, self.transfer_items))
        self.conduits.refresh_loaded_ports()

    def block_at(self, dimension, position):
        if self.chunks.CheckChunkState(dimension, position):
            return (self.blocks.GetBlockNew(position, dimension) or {}).get("name")
        return None

    def get_item_energy(self, stack):
        if (self.iml is not None and item_name(stack) in BANKS
                and type(stack.get("count")) is int and stack["count"] > 0):
            try:
                return BankItemPort(self, stack)
            except (KeyError, TypeError, ValueError, AttributeError):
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
        dim, pos = args["dimension"], (args["x"], args["y"], args["z"])
        self.machine_menus.close_at(dim, pos)
        if args["fullName"] in BANKS:
            self.banks.remove(dim, pos)
            self.conduits.queue_port_refresh(dim, pos)
        elif args["fullName"] in self.tanks:
            self.tanks[args["fullName"]].removed(dim, pos)
        elif args["fullName"] in PANELS:
            self.solar.invalidate(dim, pos)
        self.conduits.on_block_removed(args)

    def on_chunk_unloaded(self, args):
        self.banks.unload(args)
        for tank in self.tanks.values():
            tank.unload(args)
        self.fire_crafting.on_chunk_unloaded(args)
        self.solar.unload(args)
        self.conduits.on_chunk_unloaded(args)

    def transfer_items(self):
        if self.recovery is not None:
            self.recovery.update(self.item_port)
            self.conduits.transfer_items(self.recovery)

    def Update(self):
        self.fire_crafting.update()
        self.conduits.parts.handled.clear()
        self.soul_vials.update()
        self.conduits.parts.mining.update()
        self.power_placement.update()
        self.banks.update()
        self.solar.updated.clear()
        self.machine_clock += 1
        if self.machine_clock % 20 == 0:
            self.machine_menus.check_sessions()
            self.machine_audience = None
            if self.machine_clock % 200 == 0 and self.alloy.items is not None:
                self.alloy.native_recipes.refresh()
        self.conduits.update()

    def Destroy(self):
        self.conduits.close()
        self.machine_menus.sessions.clear()
        for timer in self.network_timers:
            self.game.CancelTimer(timer)
        self.network_timers = []
        for listener in self.listeners:
            self.UnListenForEvent(*listener)
