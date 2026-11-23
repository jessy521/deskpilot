# Releasing the Android app on Google Play

Package name: `com.jessy521.deskpilot` (it can never change once the app is on Play).

## 1. Create the upload key (once)

Run this yourself and choose a strong password. Store the password in your password manager, and back up
the `.jks` file somewhere safe that isn't the git repo (for example an encrypted USB stick and a cloud drive).

```bash
keytool -genkey -v -keystore ~/lapwing-upload.jks -keyalg RSA -keysize 2048 -validity 10000 -alias upload
```

Then create `mobile/android/key.properties`. Git already ignores this file, so it is never committed.

```properties
storeFile=/Users/<you>/lapwing-upload.jks
storePassword=<the password you chose>
keyAlias=upload
keyPassword=<the password you chose>
```

If `key.properties` is missing, release builds are signed with the debug key. That's fine for
`flutter run --release` on your own phone, but Play rejects it.

With **Play App Signing** (turned on by default), Google holds the real app signing key. If you lose the
upload key, you can ask Google to reset it. You can't do that for the app signing key, so leave it with Google.

## 2. Build

1. Raise the version in `mobile/pubspec.yaml`. The number after `+` must go up on every upload:
   `0.1.0+1` → `0.1.1+2`.
2. Build the bundle:

   ```bash
   cd mobile && flutter build appbundle --release
   ```

   Upload `mobile/build/app/outputs/bundle/release/app-release.aab`.

The app talks to `https://deskpilot.duckdns.org` by default (`lib/core/config.dart`).

## 3. Put the privacy and deletion pages online

The backend serves both pages, so they always match what the server actually stores:

- Privacy policy: `https://deskpilot.duckdns.org/privacy`
- Account deletion: `https://deskpilot.duckdns.org/delete-account`

Before you deploy:

1. Set `DP_CONTACT_EMAIL` in the server's `.env` to a support address. Both pages show it, and Play
   requires a contact address.
2. Deploy the new backend.
3. Open both URLs to check they load.

The privacy policy says the code is open source. Make the GitHub repo public, with a LICENSE, before you
publish. If you don't, remove that section from `backend/internal/httpapi/pages/privacy.html`.

## 4. Play Console: set up the app

Go to **Create app**: name *Lapwing*, App, Free. Then fill in everything under **Policy → App content**:

| Section | What to enter |
|---|---|
| Privacy policy | `https://deskpilot.duckdns.org/privacy` |
| App access | "All or some functionality is restricted". Give reviewers a demo account (email and password) and explain that the app controls the user's own laptop, which must run the Lapwing agent. A short screen-recording link of pairing and chatting helps a lot. |
| Ads | No ads |
| Content rating | Fill in the questionnaire (utility app, no user-to-user content shared with strangers) |
| Target audience | 18+ (keeps it out of the Families policy) |
| Data safety | See the table below |
| Account deletion | In the app: account icon → Delete account. Web: `https://deskpilot.duckdns.org/delete-account` |
| Government / financial / health | No |

**Permissions:** camera and microphone are ordinary runtime permissions, so they need no special Play
declaration. The privacy policy explains both: camera for the pairing QR code, microphone for voice input.

### Data safety answers

| Question | Answer |
|---|---|
| Does the app collect or share user data? | Yes (collects; doesn't share) |
| Personal info → Email address | Collected, required, purpose: **Account management** |
| Messages, photos, audio, screen video | Not collected. They're end-to-end encrypted between the user's phone and laptop, and the server can't read them. Check this against Google's current Data safety guidance on end-to-end encryption when you fill in the form. |
| Is data encrypted in transit? | Yes |
| Can users request deletion? | Yes |

## 5. Closed test (required for new personal accounts)

Personal developer accounts created after 13 Nov 2023 must run a **closed test with at least 12 testers who stay
opted in for 14 days in a row** before they can apply for production.

1. **Testing → Closed testing → Create track.** Upload the AAB.
2. Add testers by email list or a Google Group. Each tester opens the opt-in link and installs from Play.
3. Keep at least 12 people opted in for 14 full days. Push one or two updates during this time, since Google
   looks for an active test.
4. **Dashboard → Apply for production access**, and answer the questions about your testing.

## 6. The APK on your own website

Don't upload an APK you signed with the upload key. Play installs are signed with Google's app signing key,
and Android refuses to update between two copies signed with different keys. Instead:

**Play Console → Test and release → App bundle explorer** → pick the version → **Downloads → Signed,
universal APK**.

That APK has the same signature as the Play version, so users can switch between your website and Play
and keep updating.
