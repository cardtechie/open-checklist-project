"""Find symlinks under the `data/` catalog tree.

The catalog has no legitimate use for a symlink under `data/`, so one rule covers every
tool: any symlink there is an error. `tools/check_work_order.py` reports it as a
not-ready reason and `tools/validate.py` as a validation error, so a symlink cannot reach
`main`.

The walk never follows a link: it neither descends into a directory symlink nor resolves
a target, so a cycle or a link pointing outside `data/` can neither hang the walk nor
make it read anything outside the tree.
"""
import os
from pathlib import Path


def find_symlinks(data_dir):
    """Return every symlink at or under `data_dir`, as sorted paths relative to it.

    A symlink `data_dir` itself is returned as `Path(".")` and not walked. A missing or
    non-directory `data_dir` holds none. File and directory symlinks, dangling or not,
    count alike.
    """
    root = Path(data_dir)
    if root.is_symlink():
        return [Path(".")]
    found = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in dirnames + filenames:
            path = Path(dirpath) / name
            if path.is_symlink():
                found.append(path.relative_to(root))
    return sorted(found)
