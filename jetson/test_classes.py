"""Unit tests for jetson/classes.py (runtime class toggling).

Run from the repo root:  python -m unittest discover -s jetson -v
"""

from __future__ import annotations

import os
import sys
import unittest

JETSON_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, JETSON_DIR)

import classes  # noqa: E402


class ClassControlTests(unittest.TestCase):
    def test_starts_with_everything_enabled(self):
        control = classes.ClassControl(["person", "bottle"])
        self.assertEqual(control.state(), {"all": ["person", "bottle"],
                                           "enabled": ["person", "bottle"]})
        self.assertEqual(control.active, ["person", "bottle"])

    def test_toggle_flips_one_class(self):
        control = classes.ClassControl(["person", "bottle"])
        control.toggle("person")
        self.assertEqual(control.active, ["bottle"])
        control.toggle("person")
        self.assertEqual(control.active, ["person", "bottle"])

    def test_apply_keeps_full_list_order(self):
        control = classes.ClassControl(["person", "cell phone", "bottle"])
        control.apply(["bottle", "person"])
        self.assertEqual(control.active, ["person", "bottle"])

    def test_apply_rejects_unknown_class(self):
        control = classes.ClassControl(["person"])
        with self.assertRaises(ValueError):
            control.apply(["spaceship"])
        self.assertEqual(control.active, ["person"])  # unchanged

    def test_toggle_rejects_unknown_class(self):
        control = classes.ClassControl(["person"])
        with self.assertRaises(ValueError):
            control.toggle("spaceship")

    def test_shared_list_object_is_mutated_in_place(self):
        # detector/tracker hold a reference; they must see the changes.
        control = classes.ClassControl(["person", "bottle"])
        shared = control.active
        control.apply(["bottle"])
        self.assertIs(shared, control.active)
        self.assertEqual(shared, ["bottle"])


if __name__ == "__main__":
    unittest.main()
