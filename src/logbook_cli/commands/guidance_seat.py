"""CLI entry for checking and entering a local guidance seat."""

import json
from pathlib import Path

import click

from logbook_cli.commands.common import resolve_root
from logbook_cli.document import LbError
from logbook_cli.services import guidance_seat as service


def emit(**evidence):
    click.echo(json.dumps(evidence, ensure_ascii=False))


@click.group("guidance-seat")
@click.option("--session", help="Local Herdr session of the calling pane.")
@click.pass_context
def guidance_seat(ctx, session):
    """Verify and enter a local guidance conversation."""
    ctx.obj = session


@guidance_seat.command()
@click.pass_obj
def selection(session):
    """Record actual selection before allocating a guidance tab."""
    seat = service.Seat(session)
    emit(workspace=seat.workspace, selection=seat.selection())


def target_options(function):
    function = click.option("--agent", "runtime", help="Configured native agent type.")(
        function
    )
    function = click.option(
        "--cwd",
        required=True,
        type=click.Path(exists=True, file_okay=False, path_type=Path),
    )(function)
    return click.option(
        "--receipt",
        required=True,
        type=click.Path(exists=True, dir_okay=False, path_type=Path),
        help="File containing the unedited managed tab creation response.",
    )(function)


def target(seat, receipt):
    try:
        raw = json.loads(receipt.read_bytes())
    except (ValueError, UnicodeError):
        service.refuse(
            "invalid creation receipt. Inspect the allocation before launch."
        )
    if not isinstance(raw, dict):
        service.refuse(
            "invalid creation receipt. Inspect the allocation before launch."
        )
    return seat.target(raw)


@guidance_seat.command()
@target_options
@click.option("--native-id", help="Require the previously verified native ID.")
@click.pass_obj
def check(session, receipt, cwd, runtime, native_id):
    """Check receipt and live evidence. Omit --agent before launch."""
    seat = service.Seat(session)
    owned = target(seat, receipt)
    cwd = str(cwd.resolve())
    try:
        identity, gap, visible, token = seat.inspect(owned, cwd, runtime, native_id)
    except LbError as exc:
        service.refuse(f"{owned['pane_id']}: {exc.message}. Recheck the existing pane.")
    next_step = "Inspect visible shell input before launch."
    if runtime is not None:
        next_step = (
            "Inspect visible input before using the verified native session."
            if identity
            else "Inspect visible input and verify eligibility for neutral startup."
        )
    emit(
        target=owned,
        cwd=cwd,
        agent=runtime,
        native_id=identity,
        native_gap=gap,
        input_token=token,
        next=next_step,
    )
    click.echo(visible)


@guidance_seat.command()
@target_options
@click.option("--input-token", required=True, help="Token from a checked empty input.")
@click.option("--native-id", help="Verified native ID for the context turn.")
@click.option("--context", type=click.File("r"), help="Four-field context file.")
@click.option("--timeout", type=click.IntRange(1, 180), default=60, show_default=True)
@click.pass_obj
def turn(session, receipt, cwd, runtime, input_token, native_id, context, timeout):
    """Send one neutral startup or context turn after actual input inspection."""
    if not runtime or (context is None) != (native_id is None):
        raise click.UsageError("Specify --agent and use --context with --native-id.")
    message = context.read() if context is not None else None
    if message is not None and not message.strip():
        raise click.UsageError("Context must contain the four handoff fields.")
    seat = service.Seat(session)
    owned = target(seat, receipt)
    identity, gap, reply, visible, token = seat.turn(
        owned,
        str(cwd.resolve()),
        runtime,
        input_token,
        native_id,
        message,
        timeout,
        root=resolve_root(None),
        receipt_path=receipt,
    )
    emit(
        pane=owned["pane_id"],
        native_id=identity,
        initial_native_gap=gap,
        confirmation="matched",
        input_token=token,
        next=(
            "Verify usable input before the context turn."
            if message is None
            else "Verify all four fields in the reply and usable input before entry."
        ),
    )
    click.echo("Assistant reply")
    click.echo(reply)
    click.echo("Visible input")
    click.echo(visible)


@guidance_seat.command()
@target_options
@click.option("--native-id", required=True)
@click.option(
    "--input-token",
    required=True,
    help="Token from the checked input after acknowledgment.",
)
@click.option("--start", nargs=3, required=True, metavar="WORKSPACE TAB PANE")
@click.pass_obj
def enter(session, receipt, cwd, runtime, native_id, input_token, start):
    """Enter after verifying all four semantic acknowledgments and usable input."""
    if not runtime:
        raise click.UsageError("Specify --agent.")
    seat = service.Seat(session)
    owned = target(seat, receipt)
    mode, selection, visible = seat.enter(
        owned,
        str(cwd.resolve()),
        runtime,
        input_token,
        native_id,
        dict(zip(service.LOCATION, start, strict=True)),
    )
    emit(
        entry=mode,
        selection=selection,
        target=owned,
        native_id=native_id,
        next="Verify usable input in the returned viewport.",
    )
    click.echo(visible)


@guidance_seat.command()
@click.option(
    "--receipt",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
@click.option(
    "--reconciled",
    is_flag=True,
    help="Confirm operator reconciliation of an interrupted attempt before retirement.",
)
@click.pass_obj
def retire(session, receipt, reconciled):
    """Remove this target's attempt record after its terminal is gone."""
    seat = service.Seat(session)
    owned = target(seat, receipt)
    emit(target=owned, retired=seat.retire(resolve_root(None), owned, reconciled))
