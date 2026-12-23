package io.github.onestop.hehecells;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.net.Uri;
import android.os.Bundle;
import android.widget.Toast;

/** Tapping the widget: opens Hehe.. Cells, and looks for changes a few times while you tick things off. */
public class OpenActivity extends Activity {
  @Override protected void onCreate(Bundle b) {
    super.onCreate(b);
    if (Store.connected(this)) { FetchJob.soon(this); openApp(this, "#today"); }
    else startActivity(new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
    finish();
  }

  static void openApp(Context c, String hash) {
    Uri page = Uri.parse(Store.APP + hash);
    String pkg = installedApp(c);
    if (pkg != null) {
      if (go(c, new Intent(Intent.ACTION_VIEW, page).setPackage(pkg))) return;
      Intent i = c.getPackageManager().getLaunchIntentForPackage(pkg);
      if (i != null && go(c, i)) return;
    }
    if (!go(c, new Intent(Intent.ACTION_VIEW, page))) Toast.makeText(c, "Couldn't open " + Store.APP, Toast.LENGTH_LONG).show();
  }

  private static boolean go(Context c, Intent i) {
    try { c.startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); return true; }
    catch (ActivityNotFoundException | SecurityException e) { return false; }
  }

  /** An installed web app is a small package made by the browser, with its web address noted inside. */
  private static String installedApp(Context c) {
    PackageManager pm = c.getPackageManager();
    for (ResolveInfo r : pm.queryIntentActivities(new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)) {
      String p = r.activityInfo.packageName;
      if (!p.contains("webapk")) continue;
      try {
        Bundle d = pm.getApplicationInfo(p, PackageManager.GET_META_DATA).metaData;
        String at = d == null ? null : d.getString("org.chromium.webapk.shell_apk.startUrl");
        if (at != null && at.startsWith(Store.APP)) return p;
      } catch (PackageManager.NameNotFoundException e) { /* just removed */ }
    }
    return null;
  }
}
