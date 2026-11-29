# Pocket Native Monitor for macOS

Build Nintendo 3DS game packages with Pocket Native and send them to your handheld from your Mac.

**[Download Pocket Native Monitor](https://github.com/rola45/pocket-native-monitor-macos/releases/latest)** · Apple Silicon · macOS 26 or later

![Pocket Native Monitor showing the ROM library and build queue](docs/screenshots/build-queue.png)

## Build and transfer a game

1. Download and extract the ZIP, then open **Pocket Native Monitor.app**.
2. Click **Choose ROM folder** and select the folder that contains your Nintendo 3DS game dumps.
3. Select one or more games, click **Add to queue**, then click **Start compilation**. Follow the progress in **Queue & history**.
4. For a finished build, connect your handheld and click **Copy to handheld**. You can also open the build folder in Finder from the job details.

## What you can do

- **Build several games in one batch.** Filter your library, select your games, and start the queue when you're ready.
- **Choose your Pocket Native version.** The app includes Pocket Native 0.6.5. Use the **Kit** menu to select another version.
- **Builds stay available when an external drive is missing.** If the saved output folder is unavailable when the app opens, it uses the Pocket Native Builds folder in your home directory.
- **Manage builds and transfers.** Follow progress, cancel a queued or active job, retry a failed build, and open logs or output in Finder.
- **Remember your handhelds.** Switch between saved SFTP host settings, destinations, and verified host keys.
- **Send games over SFTP.** Install to muOS or a compatible Linux handheld, or copy a package for import in the Android Pocket Native app.

## Connect your handheld

Enable SFTP on the handheld, then click **Connect handheld**. Enter its IP address or network name and use **Detect by IP** to check ports 22 and 2022, or enter the SFTP port yourself. Confirm the host key the first time you connect.

For muOS the app uses the secondary card. For other Linux systems, select the Ports folder as seen over SFTP. On Android, send the package to a shared folder and import it from **Add game** in Pocket Native.

![Pocket Native Monitor showing the SFTP connection settings](docs/screenshots/handheld-connection.png)

## If macOS blocks the first launch

If macOS says it can't verify the developer or check the app for malicious software, and you trust the download from this repository:

1. Try to open the app once and dismiss the alert.
2. Open **System Settings → Privacy & Security** (**Configuración del Sistema → Privacidad y seguridad**).
3. Under **Security**, click **Open Anyway** (**Abrir de todos modos**), then authenticate and confirm if prompted.

This approval applies to the app you opened. An explicit malware detection or damaged-app alert is a different case. See [Apple’s guide to opening apps safely](https://support.apple.com/en-us/102445).

## Credits

[Pocket Native](https://github.com/whovian64/pocket-native) is maintained by **whovian64** and is based on Zakuro and 3dsrecomp by fearkov. The bundled kit includes the upstream license notices.

<details>
<summary>Build from source</summary>

Install the dependencies in `requirements.txt`. Run `./build-macos.sh` with the path to the folder containing the prepared `pocket-native-0.6.5` kit. The resulting ZIP is in `dist/`.

### Sign and notarize a release

Install a **Developer ID Application** signing identity in Keychain and configure a `notarytool` Keychain profile for the Apple Developer team. Set both `PN_SIGN_IDENTITY` (identity name or certificate hash) and `PN_NOTARY_PROFILE` (profile name) when running `build-macos.sh`. The build signs nested macOS binaries with Hardened Runtime, submits the app, attaches the accepted ticket, and checks distribution policy before writing the release ZIP. See [Apple’s notarization guide](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution).

</details>
