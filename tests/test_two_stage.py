import importlib

import pytest
from click.testing import CliRunner

# The package re-exports the `two_stage` command under the module's name
two_stage = importlib.import_module("esphome_plus.two_stage")
from esphome_plus import cli

MINIMAL = {
    "esphome": {"name": "dev"},
    "wifi": {"use_address": "dev.local"},
    "ota": [{"port": 3232}],
}


@pytest.fixture
def calls(monkeypatch, tmp_path):
    """Stub the device side: record esphome runs and OTA waits."""
    calls = {"run": [], "wait": []}
    monkeypatch.setattr(
        two_stage.MinimalEsphome, "minimal_config", property(lambda self: MINIMAL)
    )
    monkeypatch.setattr(two_stage, "run_esphome", calls["run"].append)
    monkeypatch.setattr(
        two_stage, "wait_for_ota", lambda host, port: calls["wait"].append((host, port))
    )
    (tmp_path / "dev.yaml").write_text("")
    return calls


def test_install_minimal_waits_for_reboot_and_forwards_args(calls, tmp_path):
    config = str(tmp_path / "dev.yaml")

    two_stage.install_minimal_esphome(config, "--device", "dev.local")

    assert calls["run"] == [
        ["esphome", "run", str(tmp_path / ".dev.minimal.yaml"), "--no-logs", "--device", "dev.local"]
    ]
    assert calls["wait"] == [("dev.local", 3232)]
    assert not (tmp_path / ".dev.minimal.yaml").exists()


def test_install_minimal_cleans_up_on_failure(calls, tmp_path, monkeypatch):
    def fail(argv):
        raise RuntimeError("upload failed")

    monkeypatch.setattr(two_stage, "run_esphome", fail)

    with pytest.raises(RuntimeError):
        two_stage.install_minimal_esphome(str(tmp_path / "dev.yaml"))

    assert not (tmp_path / ".dev.minimal.yaml").exists()


def test_run_minimal_command_forwards_args_without_waiting(calls, tmp_path):
    result = CliRunner().invoke(
        cli, ["run-minimal", str(tmp_path / "dev.yaml"), "--device", "dev.local"]
    )

    assert result.exit_code == 0, result.output
    assert calls["run"][0][-2:] == ["--device", "dev.local"]
    assert calls["wait"] == []


def test_two_stage_falls_back_to_minimal_on_binary_size_error(calls, tmp_path, monkeypatch):
    runs = []

    def run_esphome(argv):
        runs.append(argv)
        if len(runs) == 1:
            raise two_stage.OTABinarySizeError("too big")

    monkeypatch.setattr(two_stage, "run_esphome", run_esphome)
    config = str(tmp_path / "dev.yaml")

    two_stage.perform_two_stage(config, ("--no-logs",))

    assert [argv[2] for argv in runs] == [
        config,
        str(tmp_path / ".dev.minimal.yaml"),
        config,
    ]
    assert calls["wait"] == [("dev.local", 3232)]
