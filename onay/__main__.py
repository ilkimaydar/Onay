"""python -m onay DATABASE SCHEMA: approvals as a server for the Model Context Protocol, over standard input and output."""
import argparse
import json
import sys

from .service import serve


def main():
    p = argparse.ArgumentParser(prog="python -m onay", description="A server for the Model Context Protocol: an agent proposes writes on a SQLite file, a person approves them, and a notice comes when a preview stops being true.",
                                epilog="The server adds a log table and four triggers to every table that SCHEMA names; Approvals(path, schema).leave() takes them out again.")
    p.add_argument("database", help="an existing SQLite file")
    p.add_argument("schema", help='JSON: {"table": ["key", ["key", "column", ...]], ...}')
    p.add_argument("--every", type=float, default=10, metavar="MS", help="milliseconds between two looks at the log (default 10)")
    p.add_argument("--no-approve", action="store_true", help="leave the tool approve out: the client can propose and watch, nothing is ever written")
    a = p.parse_args()
    try:
        schema = json.loads(a.schema)
    except ValueError as e:
        p.error(f"SCHEMA is no JSON: {e}")
    try:
        serve(a.database, schema, a.every, approve=not a.no_approve)
    except ValueError as e:
        p.error(str(e))
    except ModuleNotFoundError as e:
        p.error(f'{e}; pip install "mcp>=2"')


if __name__ == "__main__":
    sys.exit(main())
