import os
import stat
from pathlib import Path

import click
import pytest
from click.testing import CliRunner
from esphome import yaml_util
from esphome.core import CORE

from esphome_plus import cli, encrypted
from esphome_plus.reconcile import get_config_files
from esphome_plus.two_stage import MinimalEsphome

KEY = encrypted.generate_key()


@pytest.fixture(autouse=True)
def master_key(monkeypatch):
    """Each test starts with KEY in the environment and the hook installed."""
    monkeypatch.setenv(encrypted.ENV_VAR, KEY)
    encrypted.load_master_key()
    encrypted.install()
    yield
    encrypted._master_key = None  # pylint: disable=protected-access


def write_enc(path: Path, text: str):
    path.with_name(path.name + ".enc").write_text(
        encrypted.encrypt(text, bytes.fromhex(KEY))
    )


def load(path: Path, **kwargs):
    CORE.config_path = path
    return yaml_util.load_yaml(path, **kwargs)


# --- Crypto and keys -----------------------------------------------------


def test_round_trip():
    key = bytes.fromhex(KEY)
    blob = encrypted.encrypt("wifi: hunter2\n", key)
    assert "hunter2" not in blob
    assert blob.startswith("esphome-plus:v1:")
    assert encrypted.decrypt(blob, key) == "wifi: hunter2\n"


def test_wrong_key():
    blob = encrypted.encrypt("a: 1\n", bytes.fromhex(KEY))
    with pytest.raises(encrypted.DecryptionError, match="wrong master key"):
        encrypted.decrypt(blob, bytes.fromhex(encrypted.generate_key()))


def test_not_an_encrypted_file():
    with pytest.raises(encrypted.DecryptionError, match="not an esphome-plus"):
        encrypted.decrypt("a: 1\n", bytes.fromhex(KEY))


def test_key_file_wins_over_env_and_is_exported(tmp_path, monkeypatch):
    other = encrypted.generate_key()
    key_file = tmp_path / "master.key"
    key_file.write_text(other + "\n")

    encrypted.load_master_key(key_file)

    assert encrypted.get_master_key() == bytes.fromhex(other)
    assert os.environ[encrypted.ENV_VAR] == other


def test_malformed_key_file_names_the_file(tmp_path):
    key_file = tmp_path / "master.key"
    key_file.write_text("not-a-key")
    with pytest.raises(encrypted.MasterKeyError, match=str(key_file)):
        encrypted.load_master_key(key_file)


def test_malformed_env_key(monkeypatch):
    monkeypatch.setenv(encrypted.ENV_VAR, "abcd")
    with pytest.raises(encrypted.MasterKeyError, match=encrypted.ENV_VAR):
        encrypted.load_master_key()


# --- YAML loading --------------------------------------------------------


def test_secret_from_encrypted_secrets(tmp_path):
    write_enc(tmp_path / "secrets.yaml", "wifi_password: hunter2\n")
    device = tmp_path / "device.yaml"
    device.write_text("wifi:\n  password: !secret wifi_password\n")

    assert load(device)["wifi"]["password"] == "hunter2"


def test_include_from_encrypted_file(tmp_path):
    write_enc(tmp_path / "pkg.yaml", "sensor: dht\n")
    device = tmp_path / "device.yaml"
    device.write_text("pkg: !include pkg.yaml\n")

    assert load(device)["pkg"].load()["sensor"] == "dht"


def test_encrypted_main_config(tmp_path):
    write_enc(tmp_path / "device.yaml", "esphome:\n  name: !secret name\n")
    (tmp_path / "secrets.yaml").write_text("name: kitchen\n")

    assert load(tmp_path / "device.yaml")["esphome"]["name"] == "kitchen"
    # Naming the .enc file directly works too
    assert load(tmp_path / "device.yaml.enc")["esphome"]["name"] == "kitchen"


def test_plaintext_wins(tmp_path):
    (tmp_path / "device.yaml").write_text("source: plain\n")
    write_enc(tmp_path / "device.yaml", "source: encrypted\n")

    assert load(tmp_path / "device.yaml")["source"] == "plain"


def test_fast_loader_resolves_encrypted(tmp_path):
    write_enc(tmp_path / "secrets.yaml", "pw: hunter2\n")
    device = tmp_path / "device.yaml"
    device.write_text("pw: !secret pw\n")

    assert load(device, track_document_range=False)["pw"] == "hunter2"


def test_missing_key(tmp_path):
    write_enc(tmp_path / "secrets.yaml", "pw: hunter2\n")
    device = tmp_path / "device.yaml"
    device.write_text("pw: !secret pw\n")
    encrypted._master_key = None  # pylint: disable=protected-access

    with pytest.raises(Exception, match="needs a master key"):
        load(device)


def test_missing_file_still_errors(tmp_path):
    with pytest.raises(Exception, match="Error reading file"):
        load(tmp_path / "nope.yaml")


# --- CLI paths ----------------------------------------------------------


def test_get_config_files_lists_encrypted_as_yaml(tmp_path):
    (tmp_path / "a.yaml").write_text("")
    write_enc(tmp_path / "b.yaml", "")
    write_enc(tmp_path / "a.yaml", "")  # both forms: listed once
    write_enc(tmp_path / ".hidden.yaml", "")
    (tmp_path / "notes.txt").write_text("")

    assert get_config_files(str(tmp_path)) == [
        str(tmp_path / "a.yaml"),
        str(tmp_path / "b.yaml"),
    ]
    assert get_config_files(str(tmp_path / "b.yaml.enc")) == [str(tmp_path / "b.yaml")]


def test_minimal_config_written_encrypted(tmp_path):
    minimal = MinimalEsphome(str(tmp_path / "device.yaml"))
    minimal.__dict__["minimal_config"] = {"wifi": {"password": "hunter2"}}
    stale = tmp_path / ".device.minimal.yaml"
    stale.write_text("leftover")

    written = minimal.generate_minimal_config()

    assert written == tmp_path / ".device.minimal.yaml.enc"
    assert not stale.exists()
    assert "hunter2" not in written.read_text()
    assert load(Path(minimal.minimal_config_path))["wifi"]["password"] == "hunter2"


# --- encrypted command group -----------------------------------------------


def run(*args, **kwargs):
    result = CliRunner().invoke(cli, list(args), **kwargs)
    return result


def test_generate_key_to_file(tmp_path):
    key_file = tmp_path / "master.key"

    assert run("encrypted", "generate-key", "-o", str(key_file)).exit_code == 0
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
    encrypted.parse_key(key_file.read_text(), "test")

    again = run("encrypted", "generate-key", "-o", str(key_file))
    assert again.exit_code != 0
    assert "already exists" in again.output


def test_encrypt_and_decrypt(tmp_path):
    plain = tmp_path / "secrets.yaml"
    plain.write_text("pw: hunter2\n")

    assert run("encrypted", "encrypt", str(plain), "--remove").exit_code == 0
    assert not plain.exists()
    assert "hunter2" not in (tmp_path / "secrets.yaml.enc").read_text()

    result = run("encrypted", "decrypt", str(plain))
    assert result.exit_code == 0
    assert result.output == "pw: hunter2\n"


def test_edit_creates_and_updates(tmp_path, monkeypatch):
    path = tmp_path / "secrets.yaml"
    seen = []

    def fake_edit(text, **kwargs):
        seen.append(text)
        return text + "pw: hunter2\n"

    monkeypatch.setattr(click, "edit", fake_edit)

    assert run("encrypted", "edit", str(path)).exit_code == 0
    assert run("encrypted", "edit", str(path) + ".enc").exit_code == 0

    assert seen == ["", "pw: hunter2\n"]
    assert not path.exists()
    assert encrypted.decrypt_file(path.with_name("secrets.yaml.enc")).count("pw:") == 2


def test_edit_rejects_invalid_yaml(tmp_path, monkeypatch):
    path = tmp_path / "secrets.yaml"
    monkeypatch.setattr(click, "edit", lambda text, **kwargs: "a: [unclosed\n")

    result = run("encrypted", "edit", str(path), input="n\n")

    assert result.exit_code != 0
    assert not path.with_name("secrets.yaml.enc").exists()


def test_edit_accepts_esphome_tags(tmp_path, monkeypatch):
    path = tmp_path / "pkg.yaml"
    monkeypatch.setattr(
        click, "edit", lambda text, **kwargs: "a: !include x.yaml\nb: !lambda return 1;\n"
    )

    assert run("encrypted", "edit", str(path)).exit_code == 0


def test_cli_master_key_option(tmp_path, monkeypatch):
    monkeypatch.delenv(encrypted.ENV_VAR)
    key_file = tmp_path / "master.key"
    key_file.write_text(KEY)
    write_enc(tmp_path / "secrets.yaml", "pw: hunter2\n")

    result = run("--master-key", str(key_file), "encrypted", "decrypt", str(tmp_path / "secrets.yaml"))
    assert result.output == "pw: hunter2\n"

    # The key file's key was exported for child processes; drop it again
    monkeypatch.delenv(encrypted.ENV_VAR)
    result = run("encrypted", "decrypt", str(tmp_path / "secrets.yaml"))
    assert result.exit_code != 0
    assert "needs a master key" in result.output
