"""The ``fastmrz`` command: read, validate and build MRZs from the shell (#82).

Usage::

    fastmrz FILE [FILE ...] [--text] [--strict] [--no-checkdigit] [--workers N]
                            [--face OUT] [--mrz-image OUT]
    fastmrz validate [LINE ...]        # lines, or the MRZ text on standard input
    fastmrz generate TYPE --document-code P --issuer-code UTO --surname ... [...]

Exit codes: 0 when every file was read with ``status: SUCCESS`` (or the MRZ is valid),
1 otherwise, 2 for wrong arguments.
"""
import argparse
import errno
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import List, Optional, Sequence, Tuple, Union

import cv2

from . import __version__
from .fastmrz import FastMRZ, InputType
from .generator import generate_mrz

_GENERATE_FIELDS = ("document_code", "issuer_code", "surname", "given_name", "document_number",
                    "nationality_code", "birth_date", "sex", "expiry_date", "optional_data",
                    "optional_data_1", "optional_data_2")
_REQUIRED_FIELDS = ("document_code", "issuer_code", "surname", "document_number")


def _read_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="fastmrz",
        description="Read the MRZ of passports, ID cards and visas from images and PDFs.",
        epilog="Other commands: 'fastmrz validate --help', 'fastmrz generate --help'. "
               "Exit code 0 when every file is read with status SUCCESS, 1 otherwise.")
    p.add_argument("files", nargs="+", metavar="FILE",
                   help="image or PDF (by the .pdf extension); '-' reads one file from standard input")
    p.add_argument("--text", action="store_true", help="print only the MRZ text")
    p.add_argument("--strict", action="store_true",
                   help="do not repair misread characters with the check digits")
    p.add_argument("--no-checkdigit", action="store_true", help="leave out the *_checkdigit keys")
    p.add_argument("--workers", type=int, default=None, metavar="N",
                   help="files read in parallel (default: number of CPUs, at most 8)")
    p.add_argument("--face", metavar="OUT", help="save the holder's portrait to this image file")
    p.add_argument("--mrz-image", metavar="OUT", help="save the MRZ as the recogniser saw it")
    p.add_argument("--version", action="version", version="fastmrz " + __version__)
    return p


def _validate_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="fastmrz validate",
        description="Check the format and every check digit of an MRZ. Prints JSON; "
                    "exit code 0 when valid, 1 otherwise.")
    p.add_argument("lines", nargs="*", metavar="LINE",
                   help="the MRZ lines; without any, the MRZ text is read from standard input")
    return p


def _generate_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="fastmrz generate",
        description="Build an MRZ from its fields and print it. Fields as for generate_mrz().")
    p.add_argument("mrz_type", type=str.upper, choices=("TD1", "TD2", "TD3", "MRVA", "MRVB"),
                   metavar="TYPE", help="TD1, TD2, TD3, MRVA or MRVB")
    for field in _GENERATE_FIELDS:
        p.add_argument("--" + field.replace("_", "-"), dest=field, default="",
                       required=field in _REQUIRED_FIELDS)
    return p


def _input_type(path: str) -> InputType:
    return "pdf" if path.lower().endswith(".pdf") else "imagepath"


def _save(path: str, image, what: str) -> bool:
    if image is None:
        print("fastmrz: no %s found; %s not written" % (what, path), file=sys.stderr)
        return False
    ok, buf = cv2.imencode(os.path.splitext(path)[1], image)    # + open() also works for non-ASCII paths
    try:
        if not ok:
            raise OSError("cannot encode the image")
        with open(path, "wb") as f:
            f.write(buf.tobytes())
    except OSError as exc:
        print("fastmrz: cannot write %s: %s" % (path, exc), file=sys.stderr)
        return False
    return True


def _run_read(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if (args.face or args.mrz_image) and len(args.files) > 1:
        parser.error("--face and --mrz-image need exactly one FILE")
    if args.files.count("-") > 1:
        parser.error("'-' (standard input) can be given only once")
    for out in (args.face, args.mrz_image):
        if out and not cv2.haveImageWriter(out):
            parser.error("cannot write %r: use an image extension such as .png or .jpg" % out)
    if args.workers is not None and args.workers < 1:
        parser.error("--workers must be at least 1")

    inputs: List[Tuple[str, Union[str, bytes], InputType]] = []
    for path in args.files:
        if path == "-":
            data = sys.stdin.buffer.read()
            inputs.append((path, data, "pdf" if data[:5] == b"%PDF-" else "bytes"))
        else:
            inputs.append((path, path, _input_type(path)))

    reader = FastMRZ()

    def one(item):
        _, data, input_type = item
        try:
            return reader.get_details(data, input_type, include_checkdigit=not args.no_checkdigit,
                                      strict=args.strict)
        except ValueError as exc:
            return {"status": "FAILURE", "status_message": str(exc)}

    workers = args.workers or min(8, os.cpu_count() or 1)
    if workers > 1 and len(inputs) > 1:
        with ThreadPoolExecutor(max_workers=min(workers, len(inputs))) as pool:
            results = list(pool.map(one, inputs))
    else:
        results = [one(x) for x in inputs]

    ok = True
    several = len(inputs) > 1
    for (path, _, _), result in zip(inputs, results):
        success = result.get("status") == "SUCCESS"
        ok = ok and success
        if args.text:
            if several:
                print("# " + path)
            text = result.get("mrz_text")
            if text:
                print(text)
            if not success:
                print("fastmrz: %s: %s" % (path, result.get("status_message", "FAILURE")), file=sys.stderr)
            if several:
                print()
        elif several:
            print(json.dumps(dict({"file": path}, **result)))
        else:
            print(json.dumps(result, indent=2))

    if args.face or args.mrz_image:
        _, data, input_type = inputs[0]
        try:
            if args.face and not _save(args.face, reader.get_face_image(data, input_type, strict=args.strict),
                                       "portrait"):
                ok = False
            if args.mrz_image and not _save(args.mrz_image,
                                            reader.get_mrz_image(data, input_type, strict=args.strict), "MRZ"):
                ok = False
        except ValueError as exc:
            print("fastmrz: %s: %s" % (inputs[0][0], exc), file=sys.stderr)
            ok = False
    return 0 if ok else 1


def _run_validate(args: argparse.Namespace) -> int:
    text = "\n".join(args.lines) if args.lines else sys.stdin.read()
    out = FastMRZ().validate_mrz(text)
    print(json.dumps(out, indent=2))
    return 0 if out["is_valid"] else 1


def _run_generate(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    fields = {f: getattr(args, f) for f in _GENERATE_FIELDS}
    try:
        print(generate_mrz(args.mrz_type, **fields))
    except ValueError as exc:
        parser.error(str(exc))
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the ``fastmrz`` command with ``argv`` (default: ``sys.argv[1:]``); returns the exit code."""
    args = list(sys.argv[1:] if argv is None else argv)
    try:
        if args and args[0] == "validate":
            return _run_validate(_validate_parser().parse_args(args[1:]))
        if args and args[0] == "generate":
            parser = _generate_parser()
            return _run_generate(parser.parse_args(args[1:]), parser)
        parser = _read_parser()
        return _run_read(parser.parse_args(args), parser)
    except OSError as exc:
        # The reader of the output stopped early, e.g. `fastmrz *.jpg | head -1`: exit quietly.
        # Windows reports a closed pipe as EINVAL instead of BrokenPipeError.
        if not (isinstance(exc, BrokenPipeError) or (os.name == "nt" and exc.errno == errno.EINVAL)):
            raise
        # stdout goes to devnull so the interpreter's final flush does not fail again
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
