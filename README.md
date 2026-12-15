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
