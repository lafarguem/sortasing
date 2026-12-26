"""Writing files whole: whoever reads one finds what it was or what it is now, even if Zong is killed halfway."""

import os
import tempfile
from pathlib import Path


def replace_text(path: Path, text: str, mode: int = 0o644) -> None:
    """What `path` says from now on. It's written beside it first, then takes its place."""
    path = path.resolve()  # a link (settings kept with your dotfiles, say) stays one
    handle, name = tempfile.mkstemp(prefix=".", suffix=".new", dir=path.parent)
    try:
        with open(handle, "w", encoding="utf-8") as new:
            new.write(text)
            new.flush()
            os.fsync(new.fileno())
        os.chmod(name, mode)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def left_over(path: Path) -> bool:
    """Whether it's one replace_text() was stopped at."""
    return path.name.startswith(".") and path.name.endswith(".new")
