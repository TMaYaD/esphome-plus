"""Encrypted YAML files, in the spirit of Rails encrypted credentials.

Any YAML file ESPHome asks for that doesn't exist is looked up with an
``.enc`` suffix (``secrets.yaml`` -> ``secrets.yaml.enc``) and decrypted in
memory with the master key. The plaintext file wins when both exist.

The master key is 32 random bytes written as 64 hex characters. It comes from
a file given with ``esphome-plus --master-key PATH`` or, failing that, from the
``ESPHOME_PLUS_MASTER_KEY`` environment variable (which holds the key itself).
"""

import base64
import functools
import io
import os
import secrets
import sys
from pathlib import Path

import click
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from esphome import yaml_util
from esphome.core import EsphomeError

ENV_VAR = "ESPHOME_PLUS_MASTER_KEY"
ENC_SUFFIX = ".enc"
YAML_SUFFIX = ".yaml"

_HEADER = "esphome-plus:v1:"
# Binds the ciphertext to the format version.
_AAD = _HEADER.encode()
_NONCE_SIZE = 12
_KEY_SIZE = 32

_master_key: bytes | None = None


class MasterKeyError(EsphomeError):
    """The master key is malformed."""


class MasterKeyMissing(EsphomeError):
    """An encrypted file was requested but no master key is configured."""


class DecryptionError(EsphomeError):
    """An encrypted file could not be decrypted."""


# --- Keys ---------------------------------------------------------------


def generate_key() -> str:
    return secrets.token_hex(_KEY_SIZE)


def parse_key(text: str, source: str) -> bytes:
    text = text.strip()
    try:
        key = bytes.fromhex(text)
    except ValueError:
        key = b""
    if len(key) != _KEY_SIZE:
        raise MasterKeyError(
            f"Invalid master key in {source}: expected {_KEY_SIZE * 2} hex characters"
        )
    return key


def load_master_key(key_file: str | os.PathLike | None = None) -> None:
    """Load the master key from ``key_file`` or the environment.

    A key read from a file is also exported to the environment, so ESPHome's
    child processes (one per config when given several) inherit it. Having no
    key at all is fine until an encrypted file is actually needed.
    """
    global _master_key  # pylint: disable=global-statement

    if key_file is not None:
        try:
            text = Path(key_file).read_text(encoding="utf-8")
        except OSError as e:
            raise MasterKeyError(f"Could not read master key file {key_file}: {e}") from e
        _master_key = parse_key(text, str(key_file))
        os.environ[ENV_VAR] = _master_key.hex()
    elif os.environ.get(ENV_VAR):
        _master_key = parse_key(os.environ[ENV_VAR], f"${ENV_VAR}")
    else:
        _master_key = None


def has_master_key() -> bool:
    return _master_key is not None


def get_master_key(needed_for: str | os.PathLike = "an encrypted file") -> bytes:
    if _master_key is None:
        raise MasterKeyMissing(
            f"{needed_for} needs a master key; set {ENV_VAR} "
            "or pass --master-key PATH"
        )
    return _master_key


# --- Encryption ---------------------------------------------------------


def encrypt(plaintext: str, key: bytes) -> str:
    nonce = os.urandom(_NONCE_SIZE)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), _AAD)
    return _HEADER + base64.urlsafe_b64encode(nonce + ciphertext).decode() + "\n"


def decrypt(blob: str, key: bytes, source: str = "data") -> str:
    blob = blob.strip()
    if not blob.startswith(_HEADER):
        raise DecryptionError(f"{source} is not an esphome-plus encrypted file")
    try:
        raw = base64.urlsafe_b64decode(blob[len(_HEADER) :])
        nonce, ciphertext = raw[:_NONCE_SIZE], raw[_NONCE_SIZE:]
        return AESGCM(key).decrypt(nonce, ciphertext, _AAD).decode("utf-8")
    except (InvalidTag, ValueError) as e:
        raise DecryptionError(
            f"Could not decrypt {source}: wrong master key or corrupted file"
        ) from e


def decrypt_file(path: str | os.PathLike) -> str:
    key = get_master_key(needed_for=path)
    try:
        blob = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise EsphomeError(f"Error reading file {path}: {e}") from e
    return decrypt(blob, key, source=str(path))


def encrypt_to_file(path: str | os.PathLike, plaintext: str) -> None:
    key = get_master_key(needed_for=path)
    Path(path).write_text(encrypt(plaintext, key), encoding="utf-8")


# --- Paths --------------------------------------------------------------


def encrypted_path(path: str | os.PathLike) -> Path:
    path = Path(path)
    return path if path.name.endswith(ENC_SUFFIX) else Path(f"{path}{ENC_SUFFIX}")


def plain_path(path: str | os.PathLike) -> Path:
    """``x.yaml.enc`` -> ``x.yaml``; anything else unchanged."""
    path = Path(path)
    if path.name.endswith(ENC_SUFFIX):
        return path.with_name(path.name.removesuffix(ENC_SUFFIX))
    return path


def resolve_encrypted(path: str | os.PathLike) -> Path | None:
    """The encrypted file to read in place of ``path``, if any.

    That is ``path`` itself when it names an ``.enc`` file, or ``path.enc``
    when ``path`` is missing.
    """
    path = Path(path)
    if path.name.endswith(ENC_SUFFIX):
        return path if path.is_file() else None
    if path.exists():
        return None
    enc = encrypted_path(path)
    return enc if enc.is_file() else None


def config_exists(path: str | os.PathLike) -> bool:
    return os.path.exists(path) or resolve_encrypted(path) is not None


def existing_config(ctx, param, value):  # pylint: disable=unused-argument
    """Click callback: like ``click.Path(exists=True)``, but a config that only
    exists encrypted counts, and ``x.yaml.enc`` is passed on as ``x.yaml``."""
    if not config_exists(value):
        raise click.BadParameter(f"Path '{value}' does not exist.")
    return value if os.path.isdir(value) else str(plain_path(value))


def yaml_names(directory: str | os.PathLike) -> list[str]:
    """Visible ``*.yaml`` names in ``directory``, counting ``x.yaml.enc`` as ``x.yaml``."""
    names = set()
    for name in os.listdir(directory):
        if name.startswith("."):
            continue
        name = name.removesuffix(ENC_SUFFIX)
        if name.endswith(YAML_SUFFIX):
            names.add(name)
    return sorted(names)


# --- ESPHome hook -------------------------------------------------------

_original_load_yaml_internal = None


def _load_yaml_internal(fname: Path, *, track_document_range: bool = True):
    enc = resolve_encrypted(fname)
    if enc is None:
        return _original_load_yaml_internal(
            fname, track_document_range=track_document_range
        )

    # Mirror the original: listeners see the requested name, and parsing keeps
    # it so relative !include / !secret paths and error messages stay right.
    fname = plain_path(fname)
    for listener in tuple(yaml_util.load_listeners):
        listener(fname)
    return yaml_util.parse_yaml(
        fname,
        io.StringIO(decrypt_file(enc)),
        track_document_range=track_document_range,
    )


def install() -> None:
    """Teach ESPHome's YAML loader to read ``.enc`` files. Idempotent."""
    global _original_load_yaml_internal  # pylint: disable=global-statement

    if _original_load_yaml_internal is None:
        _original_load_yaml_internal = yaml_util._load_yaml_internal  # pylint: disable=protected-access
        # load_yaml and parse_yaml look this up by name at call time...
        yaml_util._load_yaml_internal = _load_yaml_internal  # pylint: disable=protected-access
        # ...but this partial captured the original at import time.
        yaml_util._FAST_YAML_LOADER = functools.partial(  # pylint: disable=protected-access
            _load_yaml_internal, track_document_range=False
        )

    # ESPHome runs one subprocess per config when given several; route those
    # through esphome-plus so they get this hook too.
    import esphome.__main__ as esphome_main  # pylint: disable=import-outside-toplevel

    esphome_main.ESPHOME_COMMAND = [sys.executable, "-m", "esphome_plus"]
