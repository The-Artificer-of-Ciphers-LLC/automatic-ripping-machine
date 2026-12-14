"""Root Click CLI entrypoint for Automatic Ripping Machine."""

from __future__ import annotations

import click

from arm.cli.commands_drives import drives_cmd, eject_cmd
from arm.cli.commands_setup import config_group, doctor_cmd, init_cmd


@click.group(help="Automatic Ripping Machine (ARM) command-line interface.")
def cli() -> None:
    """Root command group for ARM."""


cli.add_command(init_cmd)
cli.add_command(doctor_cmd)
cli.add_command(config_group)
cli.add_command(drives_cmd)
cli.add_command(eject_cmd)


if __name__ == "__main__":
    cli()
