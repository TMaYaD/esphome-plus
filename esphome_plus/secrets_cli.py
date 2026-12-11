import contextlib
import os
from pathlib import Path

import click
import yaml
from esphome.core import EsphomeError

from .encrypted import (
    decrypt_file,
    encrypt_to_file,
    encrypted_path,
    generate_key,
    get_master_key,
    plain_path,
)


class _AnyTagLoader(yaml.SafeLoader):
    """Accepts every ``!tag`` (``!secret``, ``!include``, ``!lambda``...); only
    used to check an edited file is well-formed YAML."""


_AnyTagLoader.add_multi_constructor("!", lambda loader, suffix, node: None)


@contextlib.contextmanager
def _click_errors():
    try:
        yield
    except EsphomeError as e:
        raise click.ClickException(str(e)) from e


@click.group("secrets")
def secrets_group():
    """Manage encrypted YAML files (e.g. secrets.yaml.enc).

    Any YAML file ESPHome asks for that doesn't exist is read from the same
    path with an .enc suffix, decrypted in memory with the master key. Pass
    the key file with `esphome-plus --master-key PATH ...` or put the key
    itself in ESPHOME_PLUS_MASTER_KEY.
    """


@secrets_group.command("generate-key")
@click.option(
    "--output",
    "-o",
    type=click.Path(dir_okay=False),
    help="Write the key to this file (mode 0600) instead of printing it",
)
def generate_key_command(output):
    """Generate a new master key."""
    key = generate_key()
    if output is None:
        click.echo(key)
        return

    try:
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as e:
        raise click.ClickException(f"{output} already exists; not overwriting") from e
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(key + "\n")
    click.echo(f"Wrote master key to {output}. Keep it out of git.", err=True)


@secrets_group.command()
@click.argument("path", type=click.Path(dir_okay=False))
def edit(path):
    """Edit an encrypted file in $EDITOR, creating it if needed.

    PATH can name the plaintext (secrets.yaml) or encrypted (secrets.yaml.enc)
    file; the result is always written encrypted. Like `rails credentials:edit`,
    the editor works on a temporary plaintext copy, removed afterwards.
    """
    plain, enc = plain_path(path), encrypted_path(plain_path(path))

    with _click_errors():
        if enc.exists():
            text = decrypt_file(enc)
        elif plain.exists():
            raise click.UsageError(
                f"{plain} is not encrypted; use `esphome-plus secrets encrypt {plain}`"
            )
        else:
            # Fail on a missing key before opening the editor, not after.
            get_master_key(needed_for=enc)
            text = ""

        while True:
            edited = click.edit(text, extension=".yaml", require_save=True)
            if edited is None:
                click.echo("No changes made.", err=True)
                return
            try:
                yaml.load(edited, Loader=_AnyTagLoader)  # noqa: S506 - validation only
                break
            except yaml.YAMLError as e:
                click.echo(f"Invalid YAML: {e}", err=True)
                if not click.confirm("Edit again?", default=True, err=True):
                    raise click.ClickException("Aborted; nothing saved") from e
                text = edited

        encrypt_to_file(enc, edited)
    click.echo(f"Saved {enc}", err=True)


@secrets_group.command()
@click.argument("path", type=click.Path(exists=True, dir_okay=False))
@click.option("--remove", is_flag=True, help="Delete the plaintext file afterwards")
def encrypt(path, remove):
    """Encrypt a plaintext YAML file to PATH.enc."""
    enc = encrypted_path(path)
    if enc == Path(path):
        raise click.UsageError(f"{path} is already encrypted")
    if enc.exists():
        click.confirm(f"{enc} exists. Overwrite?", abort=True, err=True)

    with open(path, encoding="utf-8") as f:
        text = f.read()
    with _click_errors():
        encrypt_to_file(enc, text)
    click.echo(f"Wrote {enc}", err=True)

    if remove:
        os.remove(path)
        click.echo(f"Removed {path}", err=True)
    else:
        click.echo(
            f"{path} is still there in plaintext: delete it or add it to .gitignore.",
            err=True,
        )


@secrets_group.command()
@click.argument("path", type=click.Path(dir_okay=False))
def decrypt(path):
    """Print the decrypted contents of PATH (or PATH.enc) to stdout."""
    enc = encrypted_path(path)
    if not enc.exists():
        raise click.ClickException(f"{enc} does not exist")
    with _click_errors():
        click.echo(decrypt_file(enc), nl=False)
