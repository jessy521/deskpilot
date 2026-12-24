# Lapwing mobile (Flutter)

```bash
flutter create . --project-name deskpilot --org com.jessy521 --platforms ios,android   # generates ios/ android/ (keeps lib/)
flutter pub get
flutter run --dart-define=API_BASE=http://<mac-lan-ip>:8080
```

Platform setup needed by `livekit_client`:
- **iOS** `ios/Runner/Info.plist`: add `NSCameraUsageDescription` and `NSMicrophoneUsageDescription` (required by the WebRTC plugin even when only receiving); set the platform to iOS 13+ in the Podfile.
- **Android** `android/app/build.gradle`: `minSdkVersion 21`. In `AndroidManifest.xml`, add `INTERNET` and `ACCESS_NETWORK_STATE`.
- For plain `http://` in dev: on Android set `android:usesCleartextTraffic="true"`; on iOS add an ATS exception. Use HTTPS in production.

```
lib/
  main.dart                     app root, auth gate
  core/config.dart              API_BASE + ws URL builder
  core/api_client.dart          REST + token (secure storage)
  core/control_socket.dart      WS with reconnect
  models/                       Envelope, Device, ChatMessage, ToolEvent, ApprovalRequest
  features/auth/                login
  features/devices/             laptop list, revoke
  features/pairing/             6-digit pairing sheet
  features/chat/                session screen (split view), controller, chat UI
  features/screen/              LiveKit screen viewer (pinch-zoom)
  features/approvals/           approve/deny bottom sheet
```
