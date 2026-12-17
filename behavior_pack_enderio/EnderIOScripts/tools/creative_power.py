from EnderIOScripts.machines.energy import push_energy


class CreativePower(object):
    """Stateless output shared by every face of the creative power block."""
    block = "enderio:creative_power"
    capacity = 2147483647

    def energy_port(self, dimension, position, face):
        return self

    def get_max_energy_stored(self):
        return self.capacity

    def get_energy_stored(self):
        # CreativePowerBlockEntity always reports half of Integer.MAX_VALUE.
        return self.capacity // 2

    def can_receive(self):
        return False

    def receive_energy(self, amount, simulate=False):
        return 0

    def can_extract(self):
        return True

    def extract_energy(self, amount, simulate=False):
        return max(0, min(amount, self.get_energy_stored()))

    def on_tick(self, server, args):
        position = (args["posX"], args["posY"], args["posZ"])
        push_energy(server, args["dimension"], position, self)
