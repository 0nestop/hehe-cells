package io.github.onestop.hehecells;

import android.content.Context;
import android.content.SharedPreferences;

/** What the widget remembers: the sign-in passed on by the app (private to this app) and the last list it read. */
final class Store {
  static final String APP = "https://0nestop.github.io/hehe-cells/";

  static SharedPreferences of(Context c) { return c.getSharedPreferences("widget", Context.MODE_PRIVATE); }

  static boolean connected(Context c) { return !of(c).getString("key", "").isEmpty(); }

  static void connect(Context c, String key, String email) {
    of(c).edit().clear().putString("key", key).putString("email", email == null ? "" : email).commit();
  }
}
