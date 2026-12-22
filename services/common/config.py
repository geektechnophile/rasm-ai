"""Limits come from config/jarvis.yaml, so nothing has to be changed in code."""
import functools, os

import yaml


@functools.cache
def config():
    with open(os.environ.get("JARVIS_CONFIG", "/config/jarvis.yaml"), encoding="utf-8") as f:
        return yaml.safe_load(f)
