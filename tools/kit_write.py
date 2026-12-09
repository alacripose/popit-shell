"""The kit's write door: write one file inside a project and receipt it.

This is the documented path for a file edit in a family project. It is the dev kit's own
`write_file` call, with the kit's root set to the project being written, so the path is
resolved inside that project and nowhere else. Every write lands as an `act` row with
`tool="fs.write"` in the project's own `runlogs/cua-devkit/ledger.jsonl`, carrying the path,
the byte count and the blake3 of the bytes written.

    python tools/kit_write.py --root <project> --path <relative path> --content-file <file> [--ticket <id>]

The content comes from a file rather than from the command line, so the bytes that are
receipted are the bytes that were read, and a shell cannot rewrite them on the way through.

Refusals, by name:
    path-refused        the path resolves outside the project root
    content-absent      the content file does not exist
    ledger-refused      the ledger refused the row

Exit 0 when the write landed, and the receipt is printed as json.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cua_devkit.dispatch import Dispatch  # noqa: E402 - the kit's only write door


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kit_write", description=__doc__.splitlines()[0])
    parser.add_argument("--root", required=True, help="the project the write is inside")
    parser.add_argument("--path", required=True, help="the file, relative to that project")
    parser.add_argument("--content-file", required=True, help="the bytes to write")
    parser.add_argument("--ticket", default="", help="the ticket the act is carried by")
    args = parser.parse_args(argv)

    content = Path(args.content_file)
    if not content.is_file():
        print(json.dumps({"state": "refused", "code": "content-absent",
                          "detail": str(content)}))
        return 1
    kit = Dispatch(args.root)
    try:
        result = kit.call("write_file", {"path": args.path,
                                         "content": content.read_text(encoding="utf-8"),
                                         "ticket": args.ticket})
    except ValueError as error:
        print(json.dumps({"state": "refused", "code": "path-refused", "detail": str(error)}))
        return 1
    receipt = {"state": "executed", "root": str(Path(args.root).resolve()),
               "ledger": str(kit.ledger.path), **result}
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
