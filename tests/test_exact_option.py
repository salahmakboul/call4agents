"""K46: approval= on @c4a.effect takes only True or False. Run: python -m tests.test_exact_option

Before 0.9.1, None, "" and 0 switched the approval check off without a word: a setting that was missing from a config
file made the tool run unasked. Texts and 1 asked for a yes, so they were safe, but they are refused too."""
import sys
import tempfile
from pathlib import Path

import call4agents as c4a

FAILED = []


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'}  {name}" + (f"  -> {detail}" if not ok else ""))
    if not ok:
        FAILED.append(name)


def refused(value):
    try:
        c4a.effect(lambda a: "ran", name="k46", approval=value)
    except TypeError:
        return True
    return False


def main() -> int:
    taken = [v for v in (None, "", 0, 1, "true", "false", "no", [], {}) if not refused(v)]
    check("K46a a value that is not True or False is refused when the tool is made", not taken, taken)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        c4a.init(str(Path(d) / "record.sqlite"), secret=b"exact-option-test")
        ran = []
        asks = c4a.effect(lambda a: ran.append("asks"), name="asks", approval=True)
        free = c4a.effect(lambda a: ran.append("free"), name="free", approval=False)
        plain = c4a.effect(lambda a: ran.append("plain"), name="plain")
        with c4a.run("r"):
            try:
                asks(1)
                stopped = False
            except c4a.ApprovalRequired:
                stopped = True
            free(1)
            plain(1)
        check("K46b True asks for a yes; False and no option do not", stopped and ran == ["free", "plain"], ran)
    print("test_exact_option:", "FAILED " + ", ".join(FAILED) if FAILED else "all passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
