"""The files that carry the version: which they are, and reading and changing one field of them."""
import json
from pathlib import Path
from typing import Any, NamedTuple

from errors import Stop

VERSION_FILES = ".github/release/version-files.json"


class VersionFile(NamedTuple):
    path: str
    field: str  # dotted path into the JSON: "version", "plugins.0.version"


def read_version_files(root: Path) -> list[VersionFile]:
    """The entries of version-files.json; Stop when it is unreadable or an entry is incomplete."""
    try:
        entries = json.loads((root / VERSION_FILES).read_text())
    except (OSError, ValueError) as exc:
        raise Stop(f"cannot read {VERSION_FILES}: {exc}") from None
    for entry in entries:
        if not isinstance(entry, dict) or "path" not in entry or "field" not in entry:
            raise Stop(f"{VERSION_FILES}: every entry needs path and field")
    return [VersionFile(e["path"], e["field"]) for e in entries]


def _key(container: Any, segment: str) -> Any:
    """`segment` as a key of `container`: a list index for lists, the text for objects."""
    return int(segment) if isinstance(container, list) else segment


def get_field(data: Any, field: str) -> Any:
    """The value at dotted `field`; Stop when any step is missing."""
    current = data
    for segment in field.split("."):
        try:
            current = current[_key(current, segment)]
        except (KeyError, IndexError, ValueError, TypeError):
            raise Stop(f"field {field} not found") from None
    return current


def set_field(data: Any, field: str, value: Any) -> None:
    """Set the value at dotted `field` in place; Stop when it does not exist yet."""
    get_field(data, field)
    *parents, last = field.split(".")
    container = get_field(data, ".".join(parents)) if parents else data
    container[_key(container, last)] = value


def dump(data: Any) -> str:
    """The one style this script writes JSON in."""
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def bump_text(text: str, field: str, previous: str, new: str) -> str:
    """Return the JSON `text` with the string at dotted `field` changed from `previous` to `new`.

    The text is rewritten with `dump`, so a file that `dump` would not reproduce byte for byte
    (another indent, compact, no final newline) is refused: Stop, nothing is written."""
    data = json.loads(text)
    if dump(data) != text:
        raise Stop("not formatted the way this script writes JSON (2-space indent, final newline, "
                   "no ASCII escapes): reformat the file first, it will not be rewritten in another style")
    current = get_field(data, field)
    if current != previous:
        raise Stop(f"field {field} is {current!r}, expected {previous!r}")
    set_field(data, field, new)
    return dump(data)
