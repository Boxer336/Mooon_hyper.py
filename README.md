# MOON.03 Android Starter

This is a starter Android APK project for a basic Moon chat UI. It is not yet the complete phone-action agent.

## Build on GitHub (phone-only workflow)
1. Create a GitHub repository and upload the contents of this folder.
2. Open the repo's **Actions** tab.
3. Select **Build MOON APK**, then **Run workflow**.
4. Wait for the workflow to finish successfully.
5. Open the run and download **MOON03-debug-apk** from Artifacts.
6. Extract the ZIP and install the APK on your Android phone.

This starter connects directly to Anthropic's Messages API. Enter your API key into the app's key field; do not commit keys into the repository. API access may require paid credits.

Features not yet implemented in this starter: voice input/output, Android app-opening intents, contacts/calls, flashlight, permission panel, plugin system, kill-switch. These require native Android integration and are separate next steps.
