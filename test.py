#!/usr/bin/python3

from hsl3_14049_heidelberg import LogicModule
from hsl3.dummy import Hsl3Framework, Hsl3Slots
import logging
import time
import unittest

class ModuleTest(unittest.TestCase):
    def setUp(self):
        self.fw = Hsl3Framework("config.json")

        self.input = {"modbus_hostname": b"heidelberg.lan",
              "port": 502,
              "device_id": 2,
              "trigger": 0,
              "interval": 5,
              "lock": 0,
              "standby_allowed": 0,
              "max_current_a": 16
              }

    def create_module(self, inputs):
        store = Hsl3Slots({})
        module = LogicModule(self.fw)
        self.fw.set_module(module)
        module.on_init(inputs, store)
        time.sleep(1)
        return module

    def test_initialization(self):
        inputs=Hsl3Slots(self.input)
        inputs.change("trigger", 1)
        with self.create_module(inputs) as module:
            module.on_calc(inputs)
            self.assertEqual(self.fw.get_output("connected"), 1)
            self.assertGreater(self.fw.get_output("pcb_temp"), 10)
            self.assertEqual(self.fw.get_output("max_current_a"), 16)

        
if __name__ == '__main__':
    logging.getLogger().setLevel(logging.DEBUG)
    unittest.main()
