"""podnoms-fingerprint's commands (the image's entrypoint):

    serve                  the HTTP service podnoms-platform calls (app.py)
    prints <folder> [out]  fingerprints the music in <folder> into a prints
                           file to upload to the platform (prints.py)
    panako <args...>       Panako's own command line
"""
import argparse
import os
import sys

import panako


def main(argv: list[str]):
    if argv[:1] == ["panako"]:
        os.execvp(panako.JAVA[0], [*panako.JAVA, *argv[1:]])
    parser = argparse.ArgumentParser(prog="podnoms-fingerprint")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="run the HTTP service")
    make = commands.add_parser(
        "prints",
        help="fingerprint a music folder into a prints file",
        description="Fingerprints every audio file in FOLDER into a prints file: fingerprints and tags only, "
        "never audio or file names. Prints are kept beside the output between runs, so running it again "
        "after adding music only fingerprints the new files.",
    )
    make.add_argument("folder", help="the music folder (read only)")
    make.add_argument("out", nargs="?", default="/out/podnoms-prints.tar.gz", help="the prints file to write")
    make.add_argument("--processes", type=int, default=panako.THREADS, help="files fingerprinted at once")
    args = parser.parse_args(argv)

    if args.command == "serve":
        import app

        app.serve()
    else:
        import prints

        out = os.path.abspath(args.out)
        work = os.path.join(os.path.dirname(out), ".podnoms-prints")
        prints.make(os.path.abspath(args.folder), out, work, max(1, args.processes))


if __name__ == "__main__":
    main(sys.argv[1:])
