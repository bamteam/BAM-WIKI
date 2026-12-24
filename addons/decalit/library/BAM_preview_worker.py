"""Continue a batch in the background Blender that rendered its first preview."""

import json
import runpy
import sys
from pathlib import Path

import bpy


def main():
    template = bpy.data.filepath
    args = sys.argv[sys.argv.index("--") + 1:]
    while True:
        # The parent can safely validate and move this PNG once the render returned.
        Path(args[2]).with_suffix(".done").touch()
        request = sys.stdin.readline()
        if not request:
            return
        script, args, more_pending = json.loads(request)
        # Reset the world, source objects and linked images between decals.
        bpy.ops.wm.open_mainfile(filepath=template, load_ui=False, use_scripts=False)
        sys.argv = [sys.argv[0], "--", *args]
        runpy.run_path(script, run_name="__main__")
        if not more_pending:
            return


if __name__ == "__main__":
    main()
