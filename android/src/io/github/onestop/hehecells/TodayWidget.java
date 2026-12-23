package io.github.onestop.hehecells;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.text.format.DateFormat;
import android.view.View;
import android.widget.RemoteViews;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** The home screen widget. What is due comes from the app; this only sorts it into overdue, today and later. */
public class TodayWidget extends AppWidgetProvider {
  private static final String REFRESH = "io.github.onestop.hehecells.REFRESH", NEW_DAY = "io.github.onestop.hehecells.NEW_DAY";

  @Override public void onUpdate(Context c, AppWidgetManager m, int[] ids) { draw(c); FetchJob.now(c); }

  @Override public void onReceive(Context c, Intent i) {
    super.onReceive(c, i);
    if (REFRESH.equals(i.getAction())) {
      Store.of(c).edit().putString("problem", "Refreshing…").commit();
      draw(c);
      FetchJob.now(c);
    } else if (NEW_DAY.equals(i.getAction())) { draw(c); FetchJob.now(c); }
  }

  private static PendingIntent tell(Context c, String action) {
    return PendingIntent.getBroadcast(c, 0, new Intent(c, TodayWidget.class).setAction(action), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
  }

  static synchronized void draw(Context c) {
    AppWidgetManager m = AppWidgetManager.getInstance(c);
    ComponentName me = new ComponentName(c, TodayWidget.class);
    if (m.getAppWidgetIds(me).length == 0) return;
    m.updateAppWidget(me, build(c));
    long midnight = LocalDate.now().plusDays(1).atStartOfDay(ZoneId.systemDefault()).toInstant().toEpochMilli();
    c.getSystemService(AlarmManager.class).set(AlarmManager.RTC, midnight + 5000, tell(c, NEW_DAY));
  }

  private static RemoteViews build(Context c) {
    SharedPreferences s = Store.of(c);
    boolean on = Store.connected(c);
    String problem = s.getString("problem", "");
    LocalDate today = LocalDate.now();
    List<JSONObject> late = new ArrayList<>(), due = new ArrayList<>(), later = new ArrayList<>();
    LocalDate next = null;
    int done = 0;
    boolean have = false, old = false;
    try {
      JSONObject d = new JSONObject(s.getString("data", ""));
      JSONArray a = d.getJSONArray("items"); // in date order
      have = true;
      old = System.currentTimeMillis() > d.optLong("end");
      if (day(d.optLong("day")).equals(today)) done = d.optInt("done");
      for (int k = 0; k < a.length(); k++) {
        JSONObject i = a.getJSONObject(k);
        LocalDate on1 = day(i.getLong("d"));
        String kind = i.optString("k");
        if (on1.isBefore(today)) { if (!kind.equals("pass") && !kind.equals("conf")) late.add(i); }
        else if (on1.equals(today)) due.add(i);
        else if (ChronoUnit.DAYS.between(today, on1) <= 7 && (next == null || next.equals(on1))) { next = on1; later.add(i); }
      }
    } catch (JSONException e) { /* nothing read yet */ }

    RemoteViews v = new RemoteViews(c.getPackageName(), R.layout.widget);
    v.setTextViewText(R.id.title, today.format(DateTimeFormatter.ofPattern("EEEE d MMMM")));
    String line = !on ? "Tap to connect" : !have ? (problem.isEmpty() ? "Loading…" : problem)
        : (due.isEmpty() ? (done > 0 ? "All done for today ✦" : "Nothing due today ✦") : due.size() + " to do") + (late.isEmpty() ? "" : " · " + late.size() + " overdue")
          + (done > 0 && !due.isEmpty() ? " · " + done + " done" : "");
    if (have && old) line = "Open the app to refresh this";
    else if (have && !problem.isEmpty()) line += " · " + problem;
    v.setTextViewText(R.id.count, line);
    v.setColor(R.id.count, "setTextColor", !late.isEmpty() || (have && old) ? R.color.warn : R.color.muted);
    v.setViewVisibility(R.id.refresh, on ? View.VISIBLE : View.GONE);
    v.setOnClickPendingIntent(R.id.refresh, tell(c, REFRESH));
    Intent open = new Intent(c, OpenActivity.class);
    v.setOnClickPendingIntent(android.R.id.background, PendingIntent.getActivity(c, 1, open, PendingIntent.FLAG_IMMUTABLE));

    RemoteViews.RemoteCollectionItems.Builder rows = new RemoteViews.RemoteCollectionItems.Builder().setViewTypeCount(2);
    long[] n = {0};
    if (!late.isEmpty()) {
      heading(c, rows, n, "Overdue", R.color.warn);
      for (JSONObject i : late) row(c, rows, n, i, day(i.optLong("d")).format(DateTimeFormatter.ofPattern("EEE d MMM")));
      if (!due.isEmpty()) heading(c, rows, n, "Today", R.color.hi);
    }
    for (JSONObject i : due) row(c, rows, n, i, time(c, i));
    if (next != null) {
      heading(c, rows, n, next.equals(today.plusDays(1)) ? "Tomorrow" : next.format(DateTimeFormatter.ofPattern("EEEE d MMMM")), R.color.muted);
      for (JSONObject i : later) row(c, rows, n, i, time(c, i));
    }
    v.setRemoteAdapter(R.id.list, rows.build());
    // rows only add an empty Intent, but Android needs a changeable one for lists; it can only open our own activity
    v.setPendingIntentTemplate(R.id.list, PendingIntent.getActivity(c, 2, open, PendingIntent.FLAG_MUTABLE));
    return v;
  }

  private static LocalDate day(long ms) { return Instant.ofEpochMilli(ms).atZone(ZoneId.systemDefault()).toLocalDate(); }

  private static String time(Context c, JSONObject i) {
    return i.optBoolean("time") ? DateFormat.getTimeFormat(c).format(new Date(i.optLong("d"))) : "";
  }

  private static void heading(Context c, RemoteViews.RemoteCollectionItems.Builder rows, long[] n, String text, int colour) {
    RemoteViews r = new RemoteViews(c.getPackageName(), R.layout.heading);
    r.setTextViewText(R.id.what, text);
    r.setColor(R.id.what, "setTextColor", colour);
    r.setOnClickFillInIntent(R.id.row, new Intent());
    rows.addItem(n[0]++, r);
  }

  private static void row(Context c, RemoteViews.RemoteCollectionItems.Builder rows, long[] n, JSONObject i, String when) {
    RemoteViews r = new RemoteViews(c.getPackageName(), R.layout.row);
    r.setTextViewText(R.id.what, i.optString("t"));
    r.setTextViewText(R.id.owner, i.optString("o"));
    r.setViewVisibility(R.id.owner, i.optString("o").isEmpty() ? View.GONE : View.VISIBLE);
    r.setTextViewText(R.id.when, when);
    r.setColor(R.id.bar, "setBackgroundColor", colour(i.optString("k")));
    r.setOnClickFillInIntent(R.id.row, new Intent());
    rows.addItem(n[0]++, r);
  }

  private static int colour(String k) {
    switch (k) {
      case "media": return R.color.k_media;
      case "treat": return R.color.k_treat;
      case "harv": return R.color.k_harv;
      case "seed": return R.color.k_seed;
      case "conf": return R.color.k_conf;
      case "pass": return R.color.k_pass;
      default: return R.color.k_rem;
    }
  }
}
