# Pocket Native Monitor for macOS

Native SwiftUI desktop interface for the Pocket Native build and SFTP queue. Uses dark mode and macOS Liquid Glass. The bundled worker handles compilations and transfers locally.

## Features

- Select a ROM folder and queue multiple Nintendo 3DS builds.
- Use the bundled Pocket Native 0.6.5 kit or select another unpacked kit.
- Filter ROMs, follow build and transfer progress, inspect job logs, and reveal outputs in Finder.
- Detect SSH by IP on ports 22 and 2022, or enter a custom port.
- Transfer to muOS, another compatible Linux firmware, or an Android import folder.
- Confirm the host key on first connection. The saved key is reused for the same host and port. A changed key blocks the connection.

Requires Apple Silicon and macOS 26 or later. Releases use ad hoc signing unless stated otherwise.

## Build

Install PyInstaller and the dependencies in `requirements.txt`. Pass the parent directory containing the prepared `pocket-native-0.6.5` kit to `./build-macos.sh`. The distributable ZIP is generated in `dist/`.

## Credits

Pocket Native is maintained by [whovian64](https://github.com/whovian64/pocket-native) and is based on Zakuro and 3dsrecomp by fearkov. The bundled kit carries the upstream license notices.
