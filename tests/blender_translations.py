"""Verify Japanese (ja_JP) UI translations registration, lookup and clean unregistration."""

import importlib
from pathlib import Path
import sys

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
addon = importlib.import_module("extension")

addon.register()
prefs = bpy.context.preferences.view
prev_lang = prefs.language
prev_ui = prefs.use_translate_interface
try:
    prefs.language = 'ja_JP'
    prefs.use_translate_interface = True
    assert bpy.app.translations.pgettext("Quality Inspector") == "品質インスペクタ"
    assert bpy.app.translations.pgettext("Time of day") == "時間帯"
    assert bpy.app.translations.pgettext("Irimoya (Hip-and-Gable)") == "入母屋屋根"
    assert bpy.app.translations.pgettext("Apply slant-line setbacks") == "道路・北側斜線制限を適用"
finally:
    prefs.language = prev_lang
    prefs.use_translate_interface = prev_ui

addon.unregister()
addon.register()
print("TRANSLATIONS TEST PASSED")
