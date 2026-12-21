"""Starts PIXEL CITY from any folder (used by "Start with Windows")."""
import os
import runpy
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())
runpy.run_module("pixel_city", run_name="__main__")
