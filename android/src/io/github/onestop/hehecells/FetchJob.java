package io.github.onestop.hehecells;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.SharedPreferences;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import org.json.JSONException;
import org.json.JSONObject;

/** Reads the list the app keeps at users/{uid}/widget/today. Android runs it once there is internet. */
public class FetchJob extends JobService {
  // the key names the Firebase project; it isn't a secret (see cloud.js)
  static final String TOKEN_URL = "https://securetoken.googleapis.com/v1/token?key=AIzaSyBi-vXIdpNdFlbssGM5c9HWbGqzhbYSSMs";
  static final String DOC_URL = "https://firestore.googleapis.com/v1/projects/hehecells/databases/(default)/documents/users/%s/widget/today";

  /** now, or several times over the next minutes (after opening the app, when things get ticked off) */
  static void now(Context c) { plan(c, 1, 0); }
  static void soon(Context c) { plan(c, 2, 45); plan(c, 3, 120); plan(c, 4, 300); plan(c, 5, 720); }

  private static void plan(Context c, int id, int seconds) {
    if (!Store.connected(c)) return;
    JobInfo.Builder b = new JobInfo.Builder(id, new ComponentName(c, FetchJob.class)).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY);
    if (seconds == 0) b.setExpedited(true);
    else b.setMinimumLatency(seconds * 1000L).setOverrideDeadline(seconds * 1000L + 60000);
    JobScheduler s = c.getSystemService(JobScheduler.class);
    if (s.schedule(b.build()) != JobScheduler.RESULT_SUCCESS && seconds == 0)
      s.schedule(new JobInfo.Builder(id, new ComponentName(c, FetchJob.class)).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).build());
  }

  @Override public boolean onStartJob(JobParameters p) {
    new Thread(() -> {
      SharedPreferences s = Store.of(this);
      String key = s.getString("key", ""), problem = "";
      boolean again = false;
      try {
        String j = fetch(key);
        if (key.equals(s.getString("key", ""))) s.edit().putString("data", j).putLong("at", System.currentTimeMillis()).commit();
      } catch (Stop e) {
        problem = e.getMessage();
      } catch (IOException | JSONException | RuntimeException e) {
        problem = "Can't connect right now";
        again = p.getJobId() == 1;
      }
      if (key.equals(s.getString("key", ""))) s.edit().putString("problem", problem).commit();
      TodayWidget.draw(this);
      jobFinished(p, again);
    }).start();
    return true;
  }

  @Override public boolean onStopJob(JobParameters p) { return p.getJobId() == 1; }

  /** something only the owner can fix; the text is shown on the widget */
  static final class Stop extends Exception { Stop(String m) { super(m); } }

  static String fetch(String key) throws IOException, JSONException, Stop {
    HttpURLConnection c = open(TOKEN_URL);
    c.setRequestMethod("POST");
    c.setDoOutput(true);
    c.getOutputStream().write(("grant_type=refresh_token&refresh_token=" + URLEncoder.encode(key, "UTF-8")).getBytes("UTF-8"));
    if (c.getResponseCode() == 400) throw new Stop("Signed out. Connect again");
    JSONObject t = new JSONObject(read(c));
    c = open(String.format(DOC_URL, t.getString("user_id")));
    c.setRequestProperty("Authorization", "Bearer " + t.getString("id_token"));
    int code = c.getResponseCode();
    if (code == 404) throw new Stop("Open the app once to fill this in");
    if (code == 403) throw new Stop("No access. Check the account");
    String j = new JSONObject(read(c)).getJSONObject("fields").getJSONObject("j").getString("stringValue");
    new JSONObject(j).getJSONArray("items"); // only keep something readable
    return j;
  }

  private static HttpURLConnection open(String u) throws IOException {
    HttpURLConnection c = (HttpURLConnection) new URL(u).openConnection();
    c.setConnectTimeout(15000);
    c.setReadTimeout(15000);
    c.setUseCaches(false);
    return c;
  }

  private static String read(HttpURLConnection c) throws IOException {
    if (c.getResponseCode() != 200) throw new IOException("HTTP " + c.getResponseCode());
    try (InputStream in = c.getInputStream()) {
      ByteArrayOutputStream out = new ByteArrayOutputStream();
      byte[] b = new byte[8192];
      for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n);
      return out.toString("UTF-8");
    } finally { c.disconnect(); }
  }
}
