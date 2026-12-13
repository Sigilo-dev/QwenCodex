"""Snapshot-based edits. Similar source is diagnostic evidence only."""
from FileOperations import FileAccessError


def aligned_block(source, old, new):
    """Accept a unique complete block with a uniform extra indentation prefix."""
    lines = source.split("\n")
    wanted = [line.rstrip(" \t") for line in old.split("\n")]
    anchor = next(i for i, line in enumerate(wanted) if line)
    found = None
    for pos, raw in enumerate(lines):
        row = raw.rstrip(" \t")
        if not row.endswith(wanted[anchor]):
            continue
        prefix = row[:-len(wanted[anchor])]
        i = pos - anchor
        if prefix.strip(" \t") or i < 0 or i + len(wanted) > len(lines):
            continue
        block = lines[i:i+len(wanted)]
        if any(line.rstrip(" \t") != (prefix + expected if expected else "")
               for line, expected in zip(block, wanted)):
            continue
        if found is not None:
            return None
        actual = "\n".join(block)
        replacement = "\n".join(prefix + line if line else "" for line in new.split("\n"))
        if new.count(old) == 1 and not prefix:
            replacement = new.replace(old, actual)
        found = (sum(len(line)+1 for line in lines[:i]), actual, replacement)
    return found


def _edit_hint(source, old):
    """Approximate matches are evidence for a retry, never a write target."""
    from difflib import get_close_matches
    lines = source.splitlines()
    key = max((line.strip() for line in old.splitlines()), key=len, default="")[:180]
    candidates = [line.strip()[:180] for line in lines]
    matches = get_close_matches(key, candidates, n=1, cutoff=.45)
    if not matches:
        return ""
    positions = [i for i, line in enumerate(candidates) if line == matches[0]]
    return "\n---\n".join("\n".join(lines[max(0, i-2):i+3])[:650] for i in positions[:2])


def resolve_edits(source, edits):
    """Resolve all ranges against one immutable snapshot before applying them."""
    from FileOperations import normalize_newlines
    spans = []
    for index, edit in enumerate(edits, 1):
        if not all(isinstance(edit.get(k), str) for k in ("old_text", "new_text")):
            raise FileAccessError("Se necesitan fragmentos de texto.")
        old, new = (normalize_newlines(edit[k]) for k in ("old_text", "new_text"))
        if not old.strip():
            raise FileAccessError("El fragmento de búsqueda está vacío.")
        start = source.find(old)
        if start < 0 and "\n" in old:
            match = aligned_block(source, old, new)
            if match:
                start, old, new = match
        if start < 0 or source.find(old, start+1) >= 0:
            cause = "no aparece" if start < 0 else "aparece varias veces"
            raise PatchConflict(f"El fragmento {index} {cause} en el archivo.",
                                f"Failed old_text: {old[:360]!r}\nActual source nearby:\n{_edit_hint(source, old)}")
        # Trim shared context before testing for collisions. A model may return
        # the same insertion twice, once inside a much larger unchanged block.
        left = 0
        while left < min(len(old), len(new)) and old[left] == new[left]:
            left += 1
        right = 0
        while right < min(len(old), len(new)) - left and old[-right-1] == new[-right-1]:
            right += 1
        if old != new:
            spans.append((start+left, start+len(old)-right, new[left:len(new)-right]))
    spans = sorted(set(spans))
    if any(a[1] > b[0] or a[0] == b[0] for a, b in zip(spans, spans[1:])):
        raise PatchConflict("Los cambios propuestos se solapan.", "Merge overlapping edits into one replacement.")
    # A replacement may introduce a second copy of another anchor. Assemble
    # by offset, then send a single exact replacement through the normal checks.
    pieces, cursor = [], 0
    for start, end, new in spans:
        pieces.extend((source[cursor:start], new))
        cursor = end
    return "".join([*pieces, source[cursor:]]), len(spans)


class PatchConflict(FileAccessError):
    def __init__(self, message, hint):
        super().__init__(message)
        self.hint = hint
