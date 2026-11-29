# Pocket Native Monitor for macOS

Queue Pocket Native builds and send them to your handheld from a native SwiftUI app. The window uses dark mode and Liquid Glass and puts your ROM library and build queue side by side.

[Download for Apple Silicon](https://github.com/rola45/pocket-native-monitor-macos/releases/latest) · Requires macOS 26 or later. The distributed app is ad hoc signed.

## Open on macOS

Download the ZIP from [GitHub Releases](https://github.com/rola45/pocket-native-monitor-macos/releases/latest), extract it, and open **Pocket Native Monitor.app**.

If macOS says it can't verify the developer or check the app for malicious software, and you trust the download:

1. Try to open the app once and dismiss the alert.
2. Open **System Settings → Privacy & Security**, scroll to **Security**, and click **Open Anyway** (**Abrir de todos modos**).
3. Authenticate if prompted, then confirm **Open**.

This approval applies to the app you opened. An explicit malware detection or damaged-app alert is a different case. See [Apple's guide to opening apps safely](https://support.apple.com/en-us/102445).

## Screenshots

![Pocket Native Monitor showing an empty ROM library and the Start compilation button](docs/screenshots/build-queue.png)

![Native connection sheet showing the SFTP host, port, and handheld system controls](docs/screenshots/handheld-connection.png)

## Main features

- **ROM library.** Choose your own Nintendo 3DS ROM folder, filter the list, and select several files at once.
- **Manual batch start.** Use **Add to queue** to stage selected ROMs. Use **Start compilation** when ready to build the queue, or build the current selection directly when the queue is empty.
- **Pocket Native 0.6.5 included.** Use the bundled kit or select a different version from the **Kit** menu.
- **Live queue and history.** Follow builds and SFTP transfers, expand a job to see its log, and reveal build files in Finder.
- **Connect by IP or hostname.** Detect SSH on ports 22 and 2022 or enter a custom port. Confirm the host key on first connection. Subsequent connections to the saved endpoint reuse it.
- **Handheld transfers.** Install on muOS, choose a Ports directory on another supported Linux firmware, or copy a package for import in the Android Pocket Native app.

## First build

1. Open the app and choose your ROM folder.
2. Select ROMs, then click **Add to queue**.
3. Click **Start compilation**. For a completed job, connect your handheld and click **Copy to handheld**.

## Build from source

Install the dependencies in `requirements.txt`. Pass the parent directory containing the prepared `pocket-native-0.6.5` kit to `./build-macos.sh`. The distributable ZIP is generated in `dist/`.

## Credits

[Pocket Native](https://github.com/whovian64/pocket-native) is maintained by **whovian64** and is based on Zakuro and 3dsrecomp by fearkov. The bundled kit carries the upstream license notices.
