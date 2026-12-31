# Hehe.. Cells

A cell culture planner. Made by Claude × Yiting.

Open https://0nestop.github.io/hehe-cells/ and install it (Windows: browser menu → Install; Android: ⋮ → Install app).
Signed out, data is saved on that device only. Sign in with Google (Settings → Sync between devices) to share it between
your own devices; it also works offline.

## For whoever changes the code
- `index.html` is the whole app. `cloud.js` is sign-in and sync (Firebase); `sw.js` stores the app on the device.
- Every release: change the version in `APPV` (index.html) and `C` (sw.js) together, then push to `main`.
- Data: `users/{uid}/{lines|cultures|exps|boxes|vials}/{id}` and `users/{uid}/settings/main`, each `{j: JSON text, t: saved at}`;
  photos in `users/{uid}/photos/{id}`. `firestore.rules` is the access rule, pasted into the Firebase console by hand.
- `vendor/` holds Google's Firebase modules 13.4.0 (from gstatic.com/firebasejs), with their import made local.

## Widgets
- The app writes what's due to `users/{uid}/widget/today` (`shareWidget` in index.html): `{day, end, done, target, cells:[{k, n, s, at, g:[{p, td, at}]}], items:[{d, time, k, t, o}]}`.
  The widgets only read and show that list, so the schedule rules stay in index.html.
- Laptop: `desktop/hehe-widget.pyw` (Python 3 + tkinter + Pillow): the mascot; hover for today as a timeline, click for the full list and what's growing. Settings are in `~/.hehe-widget`; the sign-in is encrypted by Windows.
- Phone: `android/` (Android 12+, plain Java, `build.sh`, no Gradle). A push that changes it is tested on a virtual phone
  (`android/test/run.sh`); on `main` it then becomes a release with `hehe-widget.apk`.
- Connecting (`widgetConnect`): the app hands its sign-in to the widget on the same device, only after a tap on Connect.
