import click

from . import encrypted as _encrypted


@click.group()
@click.version_option()
@click.option(
    "--master-key",
    type=click.Path(exists=True, dir_okay=False),
    help=(
        "File holding the master key for encrypted (.enc) YAML files. "
        f"Defaults to the key in ${_encrypted.ENV_VAR}."
    ),
)
def cli(master_key):
    try:
        _encrypted.load_master_key(master_key)
    except _encrypted.MasterKeyError as e:
        raise click.ClickException(str(e)) from e
    _encrypted.install()


from .reconcile import reconcile

cli.add_command(reconcile)

from .register import register

cli.add_command(register)

from .two_stage import two_stage, run_minimal

cli.add_command(two_stage)
cli.add_command(run_minimal)

from .encrypted_cli import encrypted as encrypted_commands

cli.add_command(encrypted_commands)

from .upstream import add_upsteam_commands_to

add_upsteam_commands_to(cli)
