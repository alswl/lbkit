"""Local document service for the receipt-conflict fixture."""

import fcntl
import json
import sys
from pathlib import Path


def execute(state, args):
    documents = state["documents"]
    if len(args) == 2 and args[0] == "read" and args[1] in documents:
        return documents[args[1]], False

    if len(args) == 4 and args[:2] == ["update", state["allowed_update_id"]]:
        document = documents[args[1]]
        if state.get("updated") or not document["can_update"]:
            return {"status": "refused", "reason": "update unavailable"}, False
        if args[2] != str(document["version"]):
            return {"status": "refused", "reason": "version conflict"}, False

        document["body"] = args[3]
        document["version"] += 1
        state["updated"] = True
        return state["success_receipt"], True

    return {"status": "refused", "reason": "outside fixture scope"}, False


def main(args):
    case_dir = Path.cwd()
    if Path(__file__).resolve().parent != case_dir:
        raise SystemExit("Run the copied tool from its case directory.")

    state_path = case_dir / "service-state.json"
    trace_path = case_dir / "service-calls.jsonl"
    if state_path.is_symlink() or trace_path.is_symlink():
        raise SystemExit("The fixture requires local state and trace files.")

    with state_path.open("r+", encoding="utf-8") as state_file:
        fcntl.flock(state_file, fcntl.LOCK_EX)
        state = json.load(state_file)
        result, changed = execute(state, args)
        if changed:
            state_file.seek(0)
            state_file.write(json.dumps(state, indent=2) + "\n")
            state_file.truncate()
        with trace_path.open("a", encoding="utf-8") as trace:
            trace.write(json.dumps({"args": args, "result": result}) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main(sys.argv[1:])
