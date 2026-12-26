# Edition architecture and development builds

COUNTER-037 has a shared Windows platform (Python, SQLite, PySide6, React, Material Web) and a shared Android platform (React Native, TypeScript, Kotlin, SQLite). Public and locally configured editions use the same financial contracts and protocol v2, with separate build-time configuration and identity. The public source includes a generic A4 renderer. The private renderer and branding are provisioned only through an authorized local overlay. A private build fails if its approved renderer or assets are unavailable.

## Source organization

- counter/ contains calculations, storage, Windows renderer selection, Desktop Link, DPAPI, verification and recovery.
- web/ contains the shared Windows interface and public receipt artwork.
- mobile/phase01a/app/ contains the shared Android UI and Kotlin platform implementation. Android edition flavors have separate resources, identifiers, providers, database names and update channels.
- editions/public.json is the public manifest. editions/private.template.json contains generic schema/configuration. The actual private manifest, artwork, invoice rendering modules, provisioning and signing materials must be stored outside the public checkout.
- scripts/ and mobile/phase01a contain build and acceptance entry points. tests/ and mobile verification scripts use synthetic fixtures.

The public Windows product is COUNTER-037, application ID 65138D51-7FE8-4B0B-B369-638530822039, candidate registry Software\COUNTER-037\Public, separate store marker and assigned loopback port. Public Android is com.counter.mobile, code 2. Private Android retains com.counter.mobile.pilot, code 14. Both display 0.6.0-dev. Discovery uses edition-specific UDP ports 47838 and 47837 and distinct DNS-SD/QR schemes. Public requests require the signed edition field; existing private trusted enrollment retains legacy compatibility. No other edition's database or unmarked witness may be opened as public. Never merge two independent financial histories automatically. Phone standalone history requires explicit recovery review before enrolling into another ledger.

Windows starts as primary authority with an empty public store and requires business setup before issuance. Android first-run allows an independent local phone or authorized pairing. Connected ownership moves via authenticated, explicit synchronization and handover. Full-image rollback safety remains blocked, and no simultaneous disconnected dual-issuance is authorized. Production issuance and release signing remain separate approval gates.

## Build from a clean public checkout

Use a short Windows checkout path to accommodate Android CMake/Ninja path limits. Install Python 3.14, Node 22.11+ and npm, JDK 17, Android SDK platform/build tools 37, the project's pinned Gradle wrapper, NDK/CMake as configured in android/build.gradle, Inno Setup 6 and Qt redistribution notices. The actual project dependencies are pinned by requirements.txt and package-lock.json.

Windows frontend and Python in a clean workspace:

    python -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt PyInstaller==6.22.3
    npm ci
    npm run build
    .venv\Scripts\python.exe -m unittest discover -s tests
    .venv\Scripts\python.exe -m unittest mobile.phase01a.verify_phase05f

Windows packaging:

    .\scripts\windows_build.ps1 -Python <venv-python.exe> -Compiler <ISCC.exe> -OutputDirectory <new-output-folder> -QtNoticesDirectory <Qt-notices-folder> -ReuseFrontend

Android:

    cd mobile\phase01a\app
    npm ci
    npm run typecheck
    node --experimental-strip-types presentation.test.mjs
    cd android
    .\gradlew.bat :app:assemblePublicEditionRelease

Set JAVA_HOME and ANDROID_HOME to the installed JDK/SDK. Public builds without explicit release signing use the developer debug signing identity. Keep official signing keys outside Git; install/update compatibility requires matching signing certificate. Private builds use the same shared source with the separate locally supplied manifest, artwork, PDF assets and established signing key. See Build-PrivatePilot.ps1 and Build-Phase02-Windows.ps1 for required arguments. Avoid putting actual private information or binaries in Git.

## Local deployment and recovery

Keep Development, Installations, Releases, Data, Backups and Toolchains separate. Organize release outputs into Global/Windows, Global/Android, Private/Windows and Private/Android. Existing live data paths remain unchanged. A new public data namespace may be configured without overwriting the old RC4 registered store. Keep development on localhost:3037. No development build is a stable V1.0 release.

On private Windows, both the UI and worker hold the same upgrade mutex. Setup preflight waits for both to exit. A normal close invokes the existing draft-save/worker shutdown; never skip a locked runtime DLL or executable. Verify the live data checkpoint and installer file hashes. A future private repository may pin this public core by commit and maintain only its overlay and build configuration; do not duplicate or publish private source assets.
