# ESPHome Plus

ESPHome Plus is an extension of the popular [ESPHome](https://esphome.io/) framework, designed to enhance the management of ESPHome YAML configurations and devices. It offers all the commands available in ESPHome and adds a new `reconcile` command to simplify the process of updating device configurations. This tool allows you to compare the YAML configurations on your device with the local files and apply any differences interactively.

## Features

- Supports all commands available in ESPHome.
- Introduces a new `reconcile` command for easy configuration management.
- Provides a convenient way to sync device configurations with local YAML files.

## Installation

Make sure you have [Python](https://www.python.org/) and [Poetry](https://python-poetry.org/) installed. Then, you can install ESPHome Plus using Poetry:

```bash
poetry install esphome-plus
```

## Usage

ESPHome Plus offers all the commands available in ESPHome. You can use these commands just like in ESPHome. In addition, ESPHome Plus introduces the `reconcile` command.

## Reconcile

The `reconcile` command in ESPHome Plus is designed to simplify the management of your ESPHome YAML configurations and devices. This tool is specifically created to use with gitops model. You can point it to your desired config and it will update the devices as required. It identifies any differences between your local YAML files and the device's configurations and allows you to interactively apply these changes.

Your device needs to be configured to serve the device config at `/config.yaml`. You can use the [Backup Component by Dentra](https://github.com/dentra/esphome-components/tree/master/components/backup) by including the following in your device config:

```yaml
external_components:
  - source: github://dentra/esphome-components

backup:
```

### Command Syntax

To use the `reconcile` command, follow the syntax below:

```shell
esphome-plus reconcile [OPTIONS] CONFIG_PATH [ARGS]...
```

- `CONFIG_PATH`: This is the path to the YAML configuration file or directory containing YAML files you want to reconcile with the device.

- `ARGS` (Additional Arguments): You can include additional arguments to be passed to the esphome run command when reconciling your configurations. This allows you to customize and fine-tune the reconciliation process to suit your specific needs.

### Description

The `reconcile` command works by reading the YAML file(s) at `CONFIG_PATH` and comparing them to the configurations currently running on your device. If there are any variations or differences, the tool will prompt you to decide whether to apply these changes to your device. You have the flexibility to review and select which updates to apply and which ones to skip.

### Options

The following options are available when using the `reconcile` command:

- `-q, --quiet`: Use this option to hide verbose output.
- `-a, --ask`: Use this option to ask for confirmation before applying changes.
- `-d, --dry-run`: Use this option to preview changes without actually applying them.
- `-v, --verbose`: Show the full traceback for every error. Unexpected errors (anything other than config, device-fetch and ESPHome errors) always show their exception type and traceback.

### Example

Here's an example of how to use the `reconcile` command:

```shell
esphome-plus reconcile /path/to/your/config.yaml -a
```

In this example, the tool will reconcile the configuration in the specified YAML file interactively.

The `reconcile` command in ESPHome Plus offers an efficient way to keep your device configurations in sync with your local YAML files, making it easier to manage and maintain your ESPHome devices.

## Encrypted secrets

Inspired by [Rails encrypted credentials](https://guides.rubyonrails.org/security.html#custom-credentials), ESPHome Plus can read encrypted YAML so you can commit your secrets alongside your configs.

Whenever ESPHome asks for a YAML file that doesn't exist, ESPHome Plus looks for the same path with an `.enc` suffix (`secrets.yaml` → `secrets.yaml.enc`) and decrypts it in memory. This works for `secrets.yaml`, device configs, and any file pulled in with `!include` or local `packages:`. If both the plaintext and the `.enc` file exist, the plaintext file wins.

### Master key

Files are encrypted with AES-256-GCM using a master key: 64 hex characters. Provide it either way:

- `--master-key PATH`: a file containing the key, e.g. `esphome-plus --master-key master.key reconcile /config`
- `ESPHOME_PLUS_MASTER_KEY`: the key itself, e.g. `-e ESPHOME_PLUS_MASTER_KEY=...` for the container

The key file takes precedence. **Never commit the key**: add your key file to `.gitignore`.

### Managing encrypted files

```shell
# Create a key (written with mode 0600)
esphome-plus encrypted generate-key -o master.key

# Encrypt an existing file to secrets.yaml.enc and delete the plaintext
esphome-plus --master-key master.key encrypted encrypt secrets.yaml --remove

# Edit in $EDITOR (creates the file if it doesn't exist)
esphome-plus --master-key master.key encrypted edit secrets.yaml

# Print the decrypted contents
esphome-plus --master-key master.key encrypted decrypt secrets.yaml
```

Like `rails credentials:edit`, `edit` hands your editor a temporary plaintext copy, removed afterwards.

### What this protects

Encryption protects secrets at rest in your repository. Decryption happens in memory, but ESPHome's own build output (the generated `main.cpp` under `.esphome/build/` and the validated-config cache under `.esphome/storage/`) still contains secrets in plaintext, exactly as it does without encryption.

### Limitations

- `.enc` files inside **remote (git) packages** aren't supported: ESPHome checks the file exists before loading it.
- `!include_dir_*` and templated `!include` paths only match `*.yaml` files, so they don't pick up `.enc` files.
- The `dashboard` command starts its own `esphome` processes, which don't decrypt.

---

Thank you for using ESPHome Plus! We hope this tool makes managing your ESPHome devices easier and more efficient. If you encounter any issues or have suggestions for improvements, please let us know. Your feedback is valuable to us.
