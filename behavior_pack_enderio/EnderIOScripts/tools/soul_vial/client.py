# -*- coding: utf-8 -*-
from math import sqrt

import mod.client.extraClientApi as clientApi

from EnderIOScripts.block_faces import OFFSETS
from EnderIOScripts.conduits.port_views import PORT_ACTOR_ID
from EnderIOScripts.tools.soul_vial import CAPTURE_EVENT, FLUIDS, RELEASE_EVENT, vial_aux


def ray_hits(camera, touch, blocks_only=False):
    if touch:
        coord = clientApi.GetTouchPos()
        ray = camera.GetWorldRayFromScreenPoint(*coord) if coord else None
        if not ray:
            return (), None
        origin, direction = ray["origin"], ray["direction"]
    else:
        origin, direction = camera.GetPosition(), camera.GetForward()
    if not origin or not direction:
        return (), None
    length = sqrt(sum(n * n for n in direction))
    if not length:
        return (), None
    direction = tuple(n / length for n in direction)
    filters = clientApi.GetMinecraftEnum().RayFilterType
    mode = filters.OnlyBlocks if blocks_only else filters.BothEntitiesAndBlock
    return clientApi.getEntitiesOrBlockFromRay(origin, direction, 12, True, mode) or (), (origin, direction)


def first_target(hits, player):
    for hit in hits:
        name = hit.get("identifier")
        if hit.get("entityId") == player or name == PORT_ACTOR_ID:
            continue
        # The server distinguishes custom liquids from waterlogged blocks.
        if hit.get("entityId") or (name not in FLUIDS and (not name or name.startswith("minecraft:"))):
            return hit
    return {}


def touch_target(player, ray, obstruction):
    # Only after a direct miss. A radius of 0.045 at unit distance gives
    # about 0.22 blocks of tolerance at five blocks, independent of UI scale.
    origin, forward = ray
    x, y, z = forward
    horizontal = sqrt(x*x + z*z)
    right = (z / horizontal, 0, -x / horizontal) if horizontal else (1, 0, 0)
    up = (y * right[2], horizontal, -y * right[0])
    radius = 0.045
    length = sqrt(1 + radius * radius)
    diagonal = radius / sqrt(2)
    limit = sum((a-b)**2 for a, b in zip(origin, obstruction)) if obstruction else 12**2
    mode = clientApi.GetMinecraftEnum().RayFilterType.BothEntitiesAndBlock
    target, point, nearest = None, None, None
    for dx, dy in ((radius, 0), (-radius, 0), (0, radius), (0, -radius),
                   (diagonal, diagonal), (diagonal, -diagonal), (-diagonal, diagonal), (-diagonal, -diagonal)):
        direction = tuple((f + dx*r + dy*u) / length for f, r, u in zip(forward, right, up))
        hits = clientApi.getEntitiesOrBlockFromRay(origin, direction, 12, True, mode)
        hit = first_target(hits or (), player)
        actor, pos = hit.get("entityId"), hit.get("hitPos")
        if not actor or actor == "-1" or not pos:
            continue
        distance = sum((a-b)**2 for a, b in zip(origin, pos))
        if distance > limit:
            continue
        if target and actor != target:
            return None, None  # Do not guess which of two adjacent mobs the player meant.
        if nearest is None or distance < nearest:
            target, point, nearest = actor, pos, distance
    return target, point


def pick_target(camera, player, touch):
    if not touch:
        selected = camera.PickFacing() or {}
        if (selected.get("type") == "Entity" and selected.get("identifier") != PORT_ACTOR_ID
                and selected.get("entityId") not in (None, "", "-1", player)):
            # PickFacing reports the feet, not the intersection with the body.
            return selected["entityId"], None
    hits, ray = ray_hits(camera, touch)
    hit = first_target(hits, player)
    if hit.get("entityId"):
        return hit["entityId"], hit.get("hitPos")
    if touch and ray:
        return touch_target(player, ray, hit.get("hitPos"))
    return None, None


def release_target(camera, touch):
    if not touch:
        hit = camera.PickFacing() or {}
        if hit.get("type") != "Block" or hit.get("face") not in range(6):
            return None
        pos = [hit.get(k) for k in "xyz"]
        point = [hit.get("hitPos" + k) for k in "XYZ"]
        if None not in pos and None not in point:
            click = [v - p for v, p in zip(point, pos)]
            if all(-0.01 <= v <= 1.01 for v in click):
                return pos, hit["face"], click
        return None

    # A finger can be far from the crosshair. Use this press, never the
    # previous GetChosen result. Native use-on supplies ambiguous slab faces.
    hits, ray = ray_hits(camera, True, blocks_only=True)
    if not hits:
        return None
    origin, direction = ray
    faces = [i for i, normal in enumerate(OFFSETS) if sum(n*d for n,d in zip(normal, direction)) < 0]
    surface = None
    for hit in hits:
        pos, point = hit.get("pos"), hit.get("hitPos")
        if not pos or not point:
            break
        click = [v - p for v, p in zip(point, pos)]
        if hit.get("identifier") in FLUIDS:
            if surface is None and sum((v-a)**2 for v, a in zip(point, origin)) > 0.01:
                surface = list(pos), None, click
            continue
        if surface and sum((v-a)**2 for v, a in zip(point, origin)) > 25:
            return surface
        gap, face = min((abs(click[(1, 2, 0)[i // 2]] - (i % 2)), i) for i in faces)
        if gap < 0.01:
            return list(pos), face, click
        return None
    return surface


def send_release(system, slot, aux, pos, face, click):
    game = clientApi.GetEngineCompFactory().CreateGame(clientApi.GetLevelId())
    system.vial_sequence += 1
    system.NotifyToServer(RELEASE_EVENT, dict(
        aux=aux, slot=slot, sequence=system.vial_sequence, dimension=game.GetCurrentDimension(),
        pos=pos, face=face, click=click))


def request_capture(system, args, touch):
    # A press may cause many native use-on callbacks. Only a fresh press
    # with a full bottle may release one, including after a capture.
    system.vial_to_release = None
    if args.get("cancel"):
        return False
    factory = clientApi.GetEngineCompFactory()
    player = clientApi.GetLocalPlayerId()
    items = factory.CreateItem(player)
    aux = vial_aux(items.GetCarriedItem())
    if aux is None:
        return False
    slot = items.GetSlotId()
    if aux != 0:
        camera = factory.CreateCamera(clientApi.GetLevelId())
        target = release_target(camera, touch)
        if target:
            args["cancel"] = True
            send_release(system, slot, aux, *target)
            return True
        # Preserve the engine's true face when a ray hits a partial block.
        system.vial_to_release = (slot, aux)
        return False
    camera = factory.CreateCamera(clientApi.GetLevelId())
    target, point = pick_target(camera, player, touch)
    if not target or target in ("-1", player):
        if touch:
            # A miss should not become a punch or give the bottle to a mob.
            args["cancel"] = True
        return touch
    request = {"target": target, "slot": slot}
    if point is not None:
        request["point"] = list(point)
    system.NotifyToServer(CAPTURE_EVENT, request)
    args["cancel"] = True
    return True


def liquid_release(system, args):
    # A deep pool can have a liquid clip but no native use-on block.
    pending = system.vial_to_release
    player = clientApi.GetLocalPlayerId()
    if not pending or args.get("playerId") != player:
        return
    factory = clientApi.GetEngineCompFactory()
    items = factory.CreateItem(player)
    if (factory.CreateGame(clientApi.GetLevelId()).GetCurrentDimension() != args.get("dimensionId")
            or items.GetSlotId() != pending[0] or vial_aux(items.GetCarriedItem()) != pending[1]):
        return
    pos, point = args["blockPos"], args["floatPos"]
    system.vial_to_release = None
    send_release(system, pending[0], pending[1], list(pos), None, [v-p for v, p in zip(point, pos)])


def filter_release(system, args):
    aux = vial_aux(args.get("itemDict"))
    if not aux or args.get("entityId") != clientApi.GetLocalPlayerId():
        return
    # Cancel the native inventory transaction before asking the server to
    # exchange an item. The native use-on event supplies the actual face.
    pending = system.vial_to_release
    if args.get("ret"):
        system.vial_to_release = None
        return
    args["ret"] = True
    if not pending or pending[1] != aux or args.get("face") not in range(6):
        return
    system.vial_to_release = None
    factory = clientApi.GetEngineCompFactory()
    if factory.CreateItem(args["entityId"]).GetSlotId() != pending[0]:
        return
    face = args["face"]
    click = [args.get("click" + k, 0.5 + step * 0.5) for k, step in zip("XYZ", OFFSETS[face])]
    send_release(system, pending[0], aux, [args[k] for k in "xyz"], face, click)


def show_result(args):
    factory = clientApi.GetEngineCompFactory()
    level = clientApi.GetLevelId()
    game = factory.CreateGame(level)
    if not args.get("position") or game.GetCurrentDimension() != args["dimension"]:
        return
    point = tuple(args["position"])
    factory.CreatePlayer(level).Swing()
    sound = "bottle.fill" if args["captured"] else "bottle.empty"
    factory.CreateCustomAudio(level).PlayCustomMusic(sound, point, 0.8, 1.0, False)
    effect = "enderio:soul_capture" if args["captured"] else "enderio:soul_release"
    factory.CreateParticleSystem(level).Create(effect, point)
