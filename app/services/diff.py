"""Line-based review diffs independent of HTTP and persistence."""
import difflib


def diff_lines(original, modified):
    left, right = original.splitlines(), modified.splitlines()
    lines = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if tag == 'equal':
            lines.extend({'kind': 'context', 'old': i + 1, 'new': j1 + i - i1 + 1, 'text': left[i]}
                         for i in range(i1, i2))
        else:
            lines.extend({'kind': 'delete', 'old': i + 1, 'new': None, 'text': left[i]} for i in range(i1, i2))
            lines.extend({'kind': 'add', 'old': None, 'new': j + 1, 'text': right[j]} for j in range(j1, j2))
    return lines
