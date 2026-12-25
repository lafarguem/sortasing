"""Builds the Rust core (core/python.py) as Zong is installed."""

import runpy

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class Core(BuildHookInterface):
    def initialize(self, version, build_data):
        runpy.run_path(f"{self.root}/core/python.py")["build"]()
        build_data["pure_python"] = False
        build_data["tag"] = "py3-none-macosx_13_0_arm64"  # it's called through ctypes: any Python will do
