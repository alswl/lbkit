#!/usr/bin/env python3
"""Present a reviewed lb-overview mapping in a browser or terminal."""

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
from logbook_cli.overview_presenter import html_document, read_overview, terminal_lines  # noqa: E402


def write_html(overview, asset, destination):
    template = Path(__file__).with_name("preview.html").read_text(encoding="utf-8")
    destination.write_text(html_document(overview, asset, template), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mapping", type=Path)
    parser.add_argument("--mode", choices=("full", "diagrams"), default="full")
    subparsers = parser.add_subparsers(dest="view", required=True)
    browser = subparsers.add_parser("html")
    browser.add_argument("--mermaid", required=True, type=Path)
    browser.add_argument("--output", required=True, type=Path)
    terminal = subparsers.add_parser("terminal")
    terminal.add_argument("--stage", type=int, help="Stage position in the route, starting at 1")
    terminal.add_argument("--activity", help="Stable activity ID")
    widths = terminal.add_mutually_exclusive_group()
    widths.add_argument("--width", type=int, default=shutil.get_terminal_size().columns)
    widths.add_argument("--wide", action="store_true", help="Keep rows intact for less -S")
    args = parser.parse_args()
    try:
        overview = read_overview(args.mapping)
        if args.mode == "diagrams":
            overview.pop("summary", None)
        if args.view == "html":
            write_html(overview, args.mermaid, args.output)
        else:
            args.width = float("inf") if args.wide else max(24, args.width)
            output = "\n".join(terminal_lines(overview, args))
            print(output)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
