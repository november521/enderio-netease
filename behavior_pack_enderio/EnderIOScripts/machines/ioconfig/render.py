"""Map a one-block EIO scene cell into the MC Studio 3.10 paper doll."""

# In the shared 94 x 76 GUI viewport the same scale=2 drew a 62.4-unit
# entity block and a 20-unit palette block. These are GUI units, not pixels.
ENTITY_UNITS_PER_SCALE = 31.25
PALETTE_UNITS_PER_SCALE = 10.0


def draw_cell(control, camera, model, offset=(0, 0, 0)):
    if not control:
        return False
    entity = "entity_identifier" in model
    x, y, z = offset
    # The portrait reference is a block above the visual centre of a
    # floor-origin cube. Project that correction with the orbit as well.
    sx, sy, _ = camera.project((x, y + (1 if entity else 0), z))
    control.SetPosition((sx * camera.BLOCK_SIZE, sy * camera.BLOCK_SIZE))
    # SetVisible forces a native UI refresh by default, even during a drag.
    if not control.GetVisible():
        control.SetVisible(True)
    doll = control.asNeteasePaperDoll()
    if doll and entity:
        params = dict(model, scale=camera.BLOCK_SIZE / ENTITY_UNITS_PER_SCALE,
                      render_depth=-50, **camera.paper_doll_pose())
        ok = doll.RenderEntity(params)
    elif doll:
        params = dict(model, scale=camera.BLOCK_SIZE / PALETTE_UNITS_PER_SCALE, **camera.palette_pose())
        ok = doll.RenderBlockGeometryModel(params)
    else:
        ok = False
    if not ok:
        control.SetVisible(False)
    return bool(ok)
