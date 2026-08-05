"""Static asset endpoints for the docs site.

``base_dir`` is the public asset root. ``relative_path`` and ``out_name`` come
straight from the HTTP request.
"""

import os
import subprocess


def read_asset(base_dir, relative_path):
    """Return the bytes of an asset stored under ``base_dir``."""
    path = os.path.join(base_dir, relative_path)
    with open(path, "rb") as handle:
        return handle.read()


def export_asset(base_dir, relative_path, out_name):
    """Copy an asset to a new name inside ``base_dir``; return the new path."""
    src = os.path.join(base_dir, relative_path)
    dest = os.path.join(base_dir, out_name)
    subprocess.run(f"cp '{src}' '{dest}'", shell=True, check=False)
    return dest
