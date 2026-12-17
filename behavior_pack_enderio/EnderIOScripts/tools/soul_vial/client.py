import mod.client.extraClientApi as clientApi

from EnderIOScripts.item_stack import item_name
from EnderIOScripts.tools.soul_vial import CAPTURE_EVENT, EMPTY


def request_capture(system, args, touch):
    if args.get("cancel"):
        return False
    factory = clientApi.GetEngineCompFactory()
    player = clientApi.GetLocalPlayerId()
    if item_name(factory.CreateItem(player).GetCarriedItem()) != EMPTY:
        return False
    camera = factory.CreateCamera(clientApi.GetLevelId())
    if touch:
        # A finger can select a mob away from the crosshair in the pocket UI.
        coord = clientApi.GetTouchPos()
        ray = camera.GetWorldRayFromScreenPoint(*coord) if coord else None
        if ray:
            mode = clientApi.GetMinecraftEnum().RayFilterType.BothEntitiesAndBlock
            hits = clientApi.getEntitiesOrBlockFromRay(ray["origin"], ray["direction"], 12, True, mode) or ()
            hit = next((h for h in hits if h.get("entityId") != player), {})
            target, point = hit.get("entityId"), hit.get("hitPos")
        else:
            hit = camera.GetChosen() or {}
            target = hit.get("entityId") if hit.get("type") == "Entity" else None
            point = [hit.get("hitPos" + axis) for axis in "XYZ"]
    else:
        hit = camera.PickFacing() or {}
        target = hit.get("entityId") if hit.get("type") == "Entity" else None
        point = [hit.get("hitPos" + axis) for axis in "XYZ"]
    if not target or target == "-1" or not point or None in point:
        return False
    system.NotifyToServer(CAPTURE_EVENT, {"target": target, "point": list(point)})
    args["cancel"] = True
    return True
