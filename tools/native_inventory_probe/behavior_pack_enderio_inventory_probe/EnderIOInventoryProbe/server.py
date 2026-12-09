# -*- coding: utf-8 -*-
import mod.server.extraServerApi as serverApi

from EnderIOInventoryProbe import (
    CHEST, CHEST_PATTERN, CONTAINER_COLLECTION, LOG_PREFIX, NAMESPACE, SCREEN, SCREEN_EVENT, TEST_SLOT,
)


def describe_item(stack):
    stack = stack or {}
    name = stack.get("newItemName") or stack.get("itemName")
    count = stack.get("count", 0)
    if not name or name == "minecraft:air" or not count:
        return "empty"
    return "{} x{} (aux {})".format(name, count, stack.get("newAuxValue", stack.get("auxValue", 0)))


ServerSystem = serverApi.GetServerSystemCls()


class ProbeServer(ServerSystem):
    def __init__(self, namespace, name):
        ServerSystem.__init__(self, namespace, name)
        self.engine = serverApi.GetEngineNamespace(), serverApi.GetEngineSystemName()
        self.factory = serverApi.GetEngineCompFactory()
        self.level_id = serverApi.GetLevelId()
        self.game = self.factory.CreateGame(self.level_id)
        self.sessions = {}
        self.serial = 0
        self.listeners = (
            ("LoadServerAddonScriptsAfter", self.register),
            ("ServerBlockUseEvent", self.on_use),
            ("PlayerTryPutCustomContainerItemServerEvent", self.on_try_put),
            ("PlayerTryAddCustomContainerItemServerEvent", self.on_try_add),
            ("PlayerTryRemoveCustomContainerItemServerEvent", self.on_try_remove),
            ("PlayerAddCustomContainerItemServerEvent", self.on_added),
            ("PlayerRemoveCustomContainerItemServerEvent", self.on_removed),
            ("DelServerPlayerEvent", self.on_leave),
        )
        for event, handler in self.listeners:
            self.ListenForEvent(self.engine[0], self.engine[1], event, self, handler)
        self.ListenForEvent(NAMESPACE, "client", SCREEN_EVENT, self, self.on_screen)

    def register(self, args):
        whitelist = self.factory.CreateBlockUseEventWhiteList(self.level_id)
        print(LOG_PREFIX + "Server chest event registered: {}".format(whitelist.AddBlockItemListenForUseEvent(CHEST_PATTERN)))

    def on_use(self, args):
        if args.get("cancel") or args.get("blockName") != CHEST:
            return
        item = args.get("itemDict") or {}
        if (item.get("newItemName") or item.get("itemName")) != "minecraft:stick":
            return
        player = args.get("playerId")
        if not player:
            return
        component = self.factory.CreatePlayer(player)
        abilities = component.GetPlayerAbilities() or {}
        if not abilities.get("opencontainers"):
            return

        self.serial += 1
        self.sessions[player] = self.serial
        # Request the engine's return-on-close behavior. The probe only observes the slot.
        opened = component.OpenNeteaseContainer(SCREEN, "原生背包验证", True)
        print(LOG_PREFIX + "#{} open_requested={}".format(self.serial, opened))
        if opened:
            args["cancel"] = True
        else:
            self.sessions.pop(player, None)

    def for_test_slot(self, args):
        if args.get("collectionType") != CONTAINER_COLLECTION or args.get("collectionIndex") != TEST_SLOT:
            return None
        return self.sessions.get(args.get("playerId"))

    def on_try_put(self, args):
        self.log_attempt(args, "try_put")

    def on_try_add(self, args):
        self.log_attempt(args, "try_add")

    def on_try_remove(self, args):
        self.log_attempt(args, "try_remove")

    def log_attempt(self, args, phase):
        serial = self.for_test_slot(args)
        if serial is not None:
            print(LOG_PREFIX + "#{} {} slot={} item={} cancelled={}".format(
                serial, phase, TEST_SLOT, describe_item(args.get("itemDict")), args.get("cancel", False)))

    def on_added(self, args):
        self.log_change(args, "added")

    def on_removed(self, args):
        self.log_change(args, "removed")

    def log_change(self, args, phase):
        serial = self.for_test_slot(args)
        if serial is not None:
            print(LOG_PREFIX + "#{} {} slot={} before={} change={} after={}".format(
                serial, phase, TEST_SLOT, describe_item(args.get("beforeItemDict")),
                describe_item(args.get("changedItemDict")), describe_item(args.get("afterItemDict"))))

    def on_screen(self, args):
        player = args.get("__id__")
        serial = self.sessions.get(player)
        if serial is None:
            return
        phase = args.get("phase")
        if phase == "opened":
            self.log_slot(player, serial, "opened")
        elif phase == "closed":
            # Let the engine finish returning the slot before inspecting it.
            self.game.AddTimer(0.2, self.finish_close, player, serial)

    def log_slot(self, player, serial, phase):
        items = self.factory.CreateItem(player)
        stack = items.GetPlayerUIItem(player, TEST_SLOT, False, True)
        print(LOG_PREFIX + "#{} {} slot={}".format(serial, phase, describe_item(stack)))

    def finish_close(self, player, serial):
        if self.sessions.get(player) == serial:
            self.sessions.pop(player)
            self.log_slot(player, serial, "closed")

    def on_leave(self, args):
        self.sessions.pop(args["id"], None)

    def Destroy(self):
        for event, handler in self.listeners:
            self.UnListenForEvent(self.engine[0], self.engine[1], event, self, handler)
        self.UnListenForEvent(NAMESPACE, "client", SCREEN_EVENT, self, self.on_screen)
