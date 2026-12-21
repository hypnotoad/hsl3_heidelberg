import time
import pymodbus
from pymodbus.client import ModbusTcpClient

class LogicModule:

    def __init__(self, hsl3):
        self.fw = hsl3
        self.debug = self.fw.create_debug_section()
        self.state_to_push = None
        self.last_input = None

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.client = None
        self.fw.set_timer("poller", 0)

    def get_state(self):
        def load_register(func, first, last, device):
            n = last-first+1
            register = dict()
            handle = func(first, count=n, slave=device)
            if handle.isError():
                raise(handle)
            for i in range(len(handle.registers)):
                register[first+i] = handle.registers[i]
            return register

        # A: no car
        # B: car plugged without request
        # C: car plugged with request
        # D: derating / ventilation required
        # E, F, Err: errors
        # 1: box doesn't allow charging
        # 2: box allows charging
        charging_states={
            2: "Standby",
            3: "A2",
            4: "Auto verbunden",
            5: "Auto geladen",
            6: "Laden unterbrochen",
            7: "Laden aktiv",
            8: "Laden gedrosselt",
            9: "Fehler E",
            10: "Deaktiviert",
            11: "Fehler 11"
        }

        registers =      load_register(self.client.read_input_registers,   4,   18,  self.device_id)
        registers.update(load_register(self.client.read_holding_registers, 257, 259, self.device_id))
        registers.update(load_register(self.client.read_holding_registers, 261, 262, self.device_id))

        retval = dict()
        retval["register_version"] = "1.0.{}".format(registers[4] - 0x100)
        retval["timeout_s"] = registers[257] / 1000.0
        retval["standby"] = True if registers[258] == 0 else False
        retval["failsafe_current"] = registers[262] / 10.0
        retval["hw_lock"] = registers[13] == 0
        retval["sw_lock"] = registers[259] == 0
        retval["max_current"] = registers[261] / 10.0
        retval["voltages"] = [registers[i] for i in [10, 11, 12]]
        retval["amps"] = [registers[i] / 10.0 for i in [6, 7, 8]]
        retval["charging_state"] = registers[5]
        retval["plugged"] = registers[5] in [4, 5, 6, 7]
        retval["requested"] = registers[5] in [6, 7]
        retval["charging_state_str"] = charging_states[registers[5]]
        retval["pcb_temp_C"] = registers[9] / 10.0
        retval["power_va"] = registers[14]
        retval["energy_vah_poweron"] = registers[15]*65536 + registers[16]
        retval["energy_vah_total"] = registers[17]*65536 + registers[18]
        return retval


    def set_state(self, lock, allow_standby, max_current):
        self.debug.log("setting state: lock {}, standby {}, max_curr {}".format(lock, allow_standby, max_current))

        # set watchdog to 60s
        handle = self.client.write_register(257, 60000, slave=self.device_id)
        if handle.isError():
            raise(handle)

        # set standby
        handle = self.client.write_register(258, 0 if int(allow_standby) else 4, slave=self.device_id)
        if handle.isError():
            raise(handle)

        # set locking
        if False:
            # use register 259, this will make the device blink!
            handle = self.client.write_register(259, 0 if lock else 1, slave=self.device_id)
            if handle.isError():
                raise(handle)
        else:
            # keep register 259 at default 1 and reduce charging rate to 0
            if lock:
                max_current = 0

        # set max current
        handle = self.client.write_register(261, int(round(max_current * 10)), slave=self.device_id)
        if handle.isError():
            raise(handle)

    def on_init(self, inputs, store):
        self.set_server(inputs)
        self.set_interval(inputs)
        self.last_input = inputs
        self.state_to_push = inputs

    def set_interval(self, inputs):
        self.poller_duration = int(inputs["interval"].value)
        self.fw.set_timer("poller", self.poller_duration)
        
    def check_connection(self):

        if self.client is None or not self.client.is_socket_open():
            self.debug.log("Connecting to {}:{} ({})".format(self.hostname, self.port, self.device_id))
            self.client = ModbusTcpClient(self.hostname, port=self.port, timeout=1)
            self.client.connect()
            self.state_to_push = self.last_input
        
        
    def update_output(self):
        for attempt in range(3):
            try:
                self.check_connection()
                state = self.get_state()
                self.fw.set_output("connected", 1)
                self.fw.set_output("pcb_temp", state["pcb_temp_C"])
                self.fw.set_output("power_va", state["power_va"])
                self.fw.set_output("charging_state", state["charging_state"])
                self.fw.set_output("charging_state_string", state["charging_state_str"].encode("utf-8"))
                self.fw.set_output("sw_locked", int(state["sw_lock"]))
                self.fw.set_output("hw_locked", int(state["hw_lock"]))
                self.fw.set_output("max_current_a", state["max_current"])
                self.fw.set_output("energy_vah", state["energy_vah_total"])
                self.debug.log("received state: {}".format(state))
                return

            except Exception as err:
                self.fw.set_output("connected", 0)
                self.debug.log("recv exception: {}".format(err))
                time.sleep(0.5)

            
    def send_input(self):
        if self.state_to_push is None:
            return

        for attempt in range(3):
            try:
                self.check_connection()
                self.set_state(self.state_to_push["lock"].value,
                               self.state_to_push["standby_allowed"].value,
                               self.state_to_push["max_current_a"].value)
                self.state_to_push = None
                return

            except Exception as err:
                self.debug.log("send exception: {}".format(err))
                time.sleep(0.5)

    def set_server(self, inputs):
        self.client = None

        self.hostname = inputs["modbus_hostname"].value.decode('utf-8')
        self.port = int(inputs["port"].value)
        self.device_id = int(inputs["device_id"].value)
        
        
    def on_calc(self, inputs):
        self.last_input = inputs
        
        reset_client_idxs = ["modbus_hostname", "port", "device_id"]
        send_modbus_command = ["lock", "standby_allowed", "max_current_a"]
        
        if any([inputs[i].changed for i in reset_client_idxs]):
            self.set_server(inputs)
            
        if inputs["trigger"].changed and inputs["trigger"].value:
            self.send_input()
            self.update_output()

        if inputs["interval"].changed:
            self.set_interval(inputs)
            
        if any([inputs[i].changed for i in send_modbus_command]):
            self.state_to_push = inputs
            self.send_input()

    def on_timer(self, timer):
        if timer["poller"].changed:
            self.send_input()
            self.update_output()
            self.fw.set_timer("poller", self.poller_duration)

                
