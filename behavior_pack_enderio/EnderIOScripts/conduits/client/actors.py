from EnderIOScripts.block_faces import BLOCK_ACTOR_YAW
from EnderIOScripts.conduits.port_views import PORT_ACTOR_ID, PORT_ACTOR_QUERIES


class PortActors(object):
    def __init__(self, client, factory, level):
        self.client = client
        self.factory = factory
        self.level = level
        self.ids = {}
        self.extended = set()
        self.registered = []
        self.enabled = False

    def start(self):
        if self.registered:
            return
        registry = self.factory.CreateQueryVariable(self.level)
        if registry is None:
            return
        for query in PORT_ACTOR_QUERIES:
            if not registry.Register(query, 0.0):
                return
            self.registered.append(query)
        self.enabled = True

    def update(self, entry, appearance):
        if not self.enabled:
            return False
        actor = self.ids.get(entry)
        if actor is None:
            x, y, z = entry[1]
            actor = self.client.CreateClientEntityByTypeStr(PORT_ACTOR_ID, (x + 0.5, y, z + 0.5),
                                                            (0, BLOCK_ACTOR_YAW))
            if not actor:
                return False
            self.ids[entry] = actor
            model = self.factory.CreateModel(actor)
            if model is not None:
                model.SetEntityShadowShow(False)
        queries = self.factory.CreateQueryVariable(actor)
        # Apply the color values before the mode makes an arrow visible.
        extended = len(appearance) > 4
        if extended:
            self.extended.add(entry)
        if entry in self.extended:
            appearance += (0,) * (len(PORT_ACTOR_QUERIES) - len(appearance))
        values = list(zip(PORT_ACTOR_QUERIES, appearance))
        applied = queries is not None and all(queries.Set(name, float(value)) for name, value in reversed(values))
        if applied and not extended:
            self.extended.discard(entry)
        return applied

    def remove(self, entry):
        actor = self.ids.pop(entry, None)
        if actor is not None:
            self.client.DestroyClientEntity(actor)
        self.extended.discard(entry)

    def shutdown(self):
        for entry in list(self.ids):
            self.remove(entry)
        if self.registered:
            registry = self.factory.CreateQueryVariable(self.level)
            for query in self.registered:
                registry.UnRegister(query)
        self.registered = []
        self.enabled = False
