"""Print every path under the working directory whose relative path ends with a suffix.

The driver used to build this as an interpreter one-liner assembled from character codes, which is
exactly the inline-probe shape the screenshot evidence refuses: quoting collides with the call
payload and the fragment can leak back into a Run block. It runs as a file now.

    python find_path.py <suffix>
"""

import pathlib
import sys


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: find_path.py <path-suffix>", file=sys.stderr)
        return 2
    suffix = argv[1].replace("\\", "/")
    matches = [path for path in pathlib.Path(".").rglob("*")
               if path.is_file() and path.as_posix().endswith(suffix)]
    matches.sort(key=lambda path: (len(path.as_posix()), path.as_posix()))
    for path in matches:
        print(path.as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
