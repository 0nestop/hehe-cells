package io.github.onestop.hehecells;

import android.app.Activity;
import android.appwidget.AppWidgetManager;
import android.content.ComponentName;
import android.content.Intent;
import android.os.Bundle;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

/** The one screen: connect to the app, then put the widget on the home screen. */
public class MainActivity extends Activity {
  private TextView state;
  private Button connect, add;

  @Override protected void onCreate(Bundle b) {
    super.onCreate(b);
    int p = Math.round(24 * getResources().getDisplayMetrics().density);
    LinearLayout l = new LinearLayout(this);
    l.setOrientation(LinearLayout.VERTICAL);
    l.setPadding(p, p, p, p);
    state = new TextView(this);
    state.setTextSize(17);
    state.setPadding(0, 0, 0, p);
    l.addView(state);
    connect = button(l, v -> OpenActivity.openApp(this, "#widget=phone"));
    add = button(l, v -> {
      AppWidgetManager m = getSystemService(AppWidgetManager.class);
      if (!m.isRequestPinAppWidgetSupported() || !m.requestPinAppWidget(new ComponentName(this, TodayWidget.class), null, null))
        Toast.makeText(this, "Hold an empty spot on your home screen, choose Widgets, then Hehe Cells widget.", Toast.LENGTH_LONG).show();
    });
    add.setText("2. Add to home screen");
    setContentView(l);
    if (b == null) take(getIntent());
    show();
  }

  @Override protected void onNewIntent(Intent i) { super.onNewIntent(i); take(i); show(); }

  private Button button(LinearLayout l, View.OnClickListener what) {
    Button b = new Button(this);
    b.setAllCaps(false);
    b.setOnClickListener(what);
    l.addView(b);
    return b;
  }

  private void take(Intent i) {
    if (!Intent.ACTION_VIEW.equals(i.getAction())) return;
    String key = i.getStringExtra("key");
    if (key == null || key.isEmpty()) return;
    Store.connect(this, key, i.getStringExtra("email"));
    i.removeExtra("key");
    TodayWidget.draw(this);
    FetchJob.now(this);
  }

  private void show() {
    boolean on = Store.connected(this);
    state.setText(on ? "Connected to " + Store.of(this).getString("email", "") + " ✦\n\nNow add the widget to your home screen. Tap it any time to open Hehe.. Cells."
        : "This widget shows today's tasks from Hehe.. Cells.\n\nFirst connect it: this opens the app, where you tap Connect. If nothing pops up there, go to Settings → Widgets.");
    connect.setText(on ? "1. Connect again" : "1. Connect");
    add.setEnabled(on);
  }
}
