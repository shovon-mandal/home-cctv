package io.github.shovonmandal.homecctv;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.media.AudioAttributes;
import android.media.RingtoneManager;
import android.net.ConnectivityManager;
import android.net.Network;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;
import android.os.SystemClock;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.Calendar;
import java.util.HashMap;
import java.util.Map;

/**
 * Motion alerts on the phone, straight from your own CCTV server: no other app or company in between.
 *
 * One request to the server (GET /api/alerts) stays open until a camera sees motion, then the next one
 * is opened. It uses the home address when that answers, else the outside one. The server remembers
 * nothing: the phone sends back where it stopped ("cursor"), so motion missed while the phone was
 * offline is reported afterwards, as one quiet line per camera.
 *
 * Android only lets an app wait in the background while it shows a small notification
 * ("Watching your cameras"), so this is a foreground service.
 */
public class AlertService extends Service {
    static final String PREFS = "alerts";
    static final String K_ON = "on";
    static final String K_TOKEN = "token";
    static final String K_USER = "user";
    static final String K_CURSOR = "cursor";
    static final String K_STATE = "state";          // off | connecting | ok | offline | login | blocked | noserver
    static final String K_LAST_OK = "last_ok";      // when the server last answered (ms)
    static final String K_OPTS = "opts";            // choices from the dashboard, see Opts

    static final int WAIT_S = 90;                   // the server answers at least this often
    private static final long LATE_MS = 10 * 60_000L;
    private static final int RUN_ID = 1, LOGIN_ID = 2;

    private volatile boolean running;
    private volatile Thread worker;
    private volatile HttpURLConnection conn;
    private volatile boolean preferHome = true;
    private volatile long lastOk;                    // elapsedRealtime of the last answer
    private String lastBase;
    private ConnectivityManager.NetworkCallback netCallback;
    private final Object napLock = new Object();

    // ------------------------------------------------------------------ choices
    /** What the person chose in the dashboard ("Phone alerts"). */
    static final class Opts {
        final JSONArray off;           // cameras without alerts (a new camera alerts by itself)
        final int gap;                 // minutes of silence per camera after an alert
        final int from, to;            // alert only between these minutes of the day; from == to: always
        final boolean sound, vibrate;
        final String lang;

        Opts(String json) {
            JSONObject o;
            try { o = new JSONObject(json); } catch (Exception e) { o = new JSONObject(); }
            JSONArray a = o.optJSONArray("off");
            off = a != null ? a : new JSONArray();
            gap = Math.max(0, Math.min(1440, o.optInt("gap", 5)));
            from = Math.floorMod(o.optInt("from", 0), 1440);
            to = Math.floorMod(o.optInt("to", 0), 1440);
            sound = o.optBoolean("sound", false);
            vibrate = o.optBoolean("vibrate", true);
            lang = o.optString("lang", "en");
        }

        boolean wants(String cam) {
            for (int i = 0; i < off.length(); i++) if (cam.equals(off.optString(i))) return false;
            return true;
        }

        boolean inHours(long ms) {
            if (from == to) return true;
            Calendar c = Calendar.getInstance();
            c.setTimeInMillis(ms);
            int m = c.get(Calendar.HOUR_OF_DAY) * 60 + c.get(Calendar.MINUTE);
            return from < to ? m >= from && m < to : m >= from || m < to;      // 22:00-06:00 goes over midnight
        }
    }

    static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences(PREFS, MODE_PRIVATE);
    }

    static Opts opts(Context c) {
        return new Opts(prefs(c).getString(K_OPTS, "{}"));
    }

    private static String tx(Context c, String en) {
        return "bn".equals(opts(c).lang) ? Bn.t(en) : en;
    }

    private String tx(String en) {
        return tx(this, en);
    }

    // ------------------------------------------------------------------ on / off
    static boolean enabled(Context c) {
        SharedPreferences p = prefs(c);
        return p.getBoolean(K_ON, false) && !p.getString(K_TOKEN, "").isEmpty();
    }

    static void turnOn(Context c, String token, String user, String opts) {
        SharedPreferences p = prefs(c);
        SharedPreferences.Editor e = p.edit().putBoolean(K_ON, true).putString(K_TOKEN, token)
                .putString(K_USER, user).putString(K_OPTS, opts);
        if (!p.getBoolean(K_ON, false) || !user.equals(p.getString(K_USER, ""))) e.remove(K_CURSOR);   // from now on
        if (!token.equals(p.getString(K_TOKEN, ""))) e.putString(K_STATE, "connecting");
        e.apply();
        channels(c);
        start(c);
    }

    static void turnOff(Context c) {
        prefs(c).edit().putBoolean(K_ON, false).remove(K_TOKEN).remove(K_CURSOR).putString(K_STATE, "off").apply();
        c.stopService(new Intent(c, AlertService.class));
        AlarmManager am = (AlarmManager) c.getSystemService(ALARM_SERVICE);
        if (am != null) am.cancel(checkIntent(c));
    }

    static void start(Context c) {
        if (!enabled(c)) return;
        schedule(c);
        try {
            c.startForegroundService(new Intent(c, AlertService.class));
        } catch (Exception e) {                 // Android refuses this from the background at times
            state(c, "blocked");
        }
    }

    private static PendingIntent checkIntent(Context c) {
        return PendingIntent.getBroadcast(c, 0, new Intent(c, BootReceiver.class).setAction(BootReceiver.CHECK),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    /** Look in again in about 10 minutes, also while the phone sleeps. */
    private static void schedule(Context c) {
        AlarmManager am = (AlarmManager) c.getSystemService(ALARM_SERVICE);
        if (am != null) am.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP,
                SystemClock.elapsedRealtime() + 10 * 60_000L, checkIntent(c));
    }

    static void state(Context c, String s) {
        prefs(c).edit().putString(K_STATE, s).apply();
    }

    @Override
    public IBinder onBind(Intent i) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        channels(this);
        try {
            Notification n = runningNotification();
            if (Build.VERSION.SDK_INT >= 34) startForeground(RUN_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_REMOTE_MESSAGING);
            else startForeground(RUN_ID, n);
        } catch (Exception e) {
            state(this, "blocked");
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!enabled(this)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!running) {
            running = true;
            lastOk = SystemClock.elapsedRealtime();
            worker = new Thread(this::loop, "cctv-alerts");
            worker.start();
            watchNetwork();
        } else if (SystemClock.elapsedRealtime() - lastOk > (WAIT_S + 60) * 1000L) {
            reconnect();                        // the connection died without a word while the phone slept
        } else {
            wake();                             // new choices or a new login: don't sit out a pause
        }
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        running = false;
        reconnect();
        if (netCallback != null) {
            try {
                getSystemService(ConnectivityManager.class).unregisterNetworkCallback(netCallback);
            } catch (Exception ignored) { }
        }
        super.onDestroy();
    }

    /** Home Wi-Fi <-> mobile data: the old connection is dead, and the other address may be the right one. */
    private void watchNetwork() {
        netCallback = new ConnectivityManager.NetworkCallback() {
            private Network now;

            @Override
            public void onAvailable(Network n) {
                boolean changed = now != null && !now.equals(n);
                now = n;
                preferHome = true;
                if (changed) reconnect(); else wake();
            }
        };
        try {
            getSystemService(ConnectivityManager.class).registerDefaultNetworkCallback(netCallback);
        } catch (Exception e) {
            netCallback = null;
        }
    }

    private void reconnect() {
        HttpURLConnection c = conn;
        if (c != null) new Thread(c::disconnect).start();      // closing a socket is not allowed on the main thread
        wake();
    }

    private void wake() {
        synchronized (napLock) { napLock.notifyAll(); }
    }

    private void nap(long ms) {
        synchronized (napLock) {
            if (!running) return;
            try { napLock.wait(ms); } catch (InterruptedException ignored) { }
        }
    }

    // ------------------------------------------------------------------ the connection
    private static final class LoginNeeded extends Exception { }

    private void loop() {
        long pause = 2000;
        while (running) {
            SharedPreferences main = getSharedPreferences(MainActivity.PREFS, MODE_PRIVATE);
            String home = main.getString(MainActivity.KEY_HOME, ""), remote = main.getString(MainActivity.KEY_REMOTE, "");
            if (home.isEmpty() && remote.isEmpty()) {
                state(this, "noserver");
                nap(60_000);
                continue;
            }
            boolean homeFirst = !home.isEmpty() && (preferHome || remote.isEmpty() || home.equals(lastBase));
            preferHome = false;
            String[] order = homeFirst ? new String[]{home, remote} : new String[]{remote, home};
            boolean ok = false, login = false;
            for (String base : order) {
                if (!running) return;
                if (base.isEmpty()) continue;
                try {
                    ask(base, base.equals(home) ? 3000 : 12000);
                    lastBase = base;
                    ok = true;
                    break;
                } catch (LoginNeeded e) {
                    login = true;                   // or some other device has that address here: try the other one
                } catch (Exception e) {
                    // not reachable there: try the other address
                } finally {
                    conn = null;
                }
            }
            if (!running) return;
            if (ok) {
                pause = 2000;
            } else if (login) {
                loginNotification();
                state(this, "login");
                nap(30 * 60_000L);              // opening the app logs in again and wakes this up
            } else {
                state(this, "offline");
                nap(pause);
                pause = Math.min(pause * 2, 60_000);
            }
        }
    }

    private HttpURLConnection open(String url, int connectMs, int readMs) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(connectMs);
        c.setReadTimeout(readMs);
        c.setInstanceFollowRedirects(false);        // the key goes to the CCTV server only
        c.setRequestProperty("Authorization", "Bearer " + prefs(this).getString(K_TOKEN, ""));
        return c;
    }

    private static byte[] body(HttpURLConnection c, int max) throws Exception {
        try (InputStream in = c.getInputStream()) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[16384];
            for (int n; (n = in.read(buf)) > 0; ) {
                out.write(buf, 0, n);
                if (out.size() > max) throw new Exception("too large");
            }
            return out.toByteArray();
        }
    }

    /** One long request: returns when there was motion, or after WAIT_S quiet seconds. */
    private void ask(String base, int connectMs) throws Exception {
        SharedPreferences p = prefs(this);
        String cursor = p.getString(K_CURSOR, ""), token = p.getString(K_TOKEN, "");
        // the first answer after a (re)connect comes at once, so "connected" is known right away
        boolean first = !"ok".equals(p.getString(K_STATE, "")) || !base.equals(lastBase);
        HttpURLConnection c = open(base + "/api/alerts?wait=" + (first ? 0 : WAIT_S) + "&since=" + URLEncoder.encode(cursor, "UTF-8"),
                connectMs, ((first ? 0 : WAIT_S) + 20) * 1000);
        conn = c;
        try {
            int code = c.getResponseCode();
            if (code == 401) {
                if (!token.equals(p.getString(K_TOKEN, ""))) return;      // a new login arrived meanwhile
                throw new LoginNeeded();
            }
            if (code != 200) throw new Exception("HTTP " + code);
            JSONObject r = new JSONObject(new String(body(c, 1 << 20), StandardCharsets.UTF_8));
            String next = r.getString("next");             // missing: this is not a CCTV server
            if (!running) return;
            lastOk = SystemClock.elapsedRealtime();
            PowerManager.WakeLock wl = stayAwake(20_000);
            try {
                if (!token.equals(p.getString(K_TOKEN, ""))) return;      // turned off or another login
                p.edit().putString(K_CURSOR, next).putString(K_STATE, "ok").putLong(K_LAST_OK, System.currentTimeMillis()).apply();
                getSystemService(NotificationManager.class).cancel(LOGIN_ID);
                handle(base, r);
            } finally {
                if (wl.isHeld()) wl.release();
            }
        } catch (Exception e) {
            c.disconnect();
            throw e;
        }
    }

    private PowerManager.WakeLock stayAwake(long ms) {
        PowerManager.WakeLock wl = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "homecctv:alert");
        wl.acquire(ms);
        return wl;
    }

    // ------------------------------------------------------------------ what to show
    private void handle(String base, JSONObject r) {
        JSONArray evs = r.optJSONArray("events");
        if (evs == null || evs.length() == 0) return;
        SharedPreferences p = prefs(this);
        Opts o = opts(this);
        double serverNow = r.optDouble("now", System.currentTimeMillis() / 1000.0);
        long phoneNow = System.currentTimeMillis();
        Map<String, Integer> missed = new HashMap<>();
        Map<String, JSONObject> lastMissed = new HashMap<>();
        for (int i = 0; i < evs.length(); i++) {
            JSONObject e = evs.optJSONObject(i);
            if (e == null) continue;
            String cam = e.optString("cam");
            // the server's clock can be off: how long ago is what counts
            long age = Math.max(0, (long) ((serverNow - e.optDouble("t", serverNow)) * 1000)), at = phoneNow - age;
            if (e.optBoolean("test")) {
                show(9, tx("Test alert"), tx("Alerts work. This is how motion will show up."), null, at, e, false, null, false);
                continue;
            }
            if (!cam.matches("cam\\d{1,6}") || !o.wants(cam) || !o.inHours(at)) continue;
            if (age > LATE_MS) {
                Integer n = missed.get(cam);
                missed.put(cam, n == null ? 1 : n + 1);
                lastMissed.put(cam, e);
                continue;
            }
            String gapKey = "last_" + cam;
            long before = p.getLong(gapKey, 0);
            if (before <= at && at - before < o.gap * 60_000L) continue;
            p.edit().putLong(gapKey, at).apply();
            String name = e.optString("name", cam);
            int id = 100 + Integer.parseInt(cam.substring(3));
            show(id, name, tx("Motion detected"), null, at, e, false, name, false);
            if (r.optBoolean("pics")) picture(base, id, name, at, e);
        }
        for (Map.Entry<String, JSONObject> m : lastMissed.entrySet()) {
            JSONObject e = m.getValue();
            long at = phoneNow - (long) ((serverNow - e.optDouble("t", serverNow)) * 1000);
            String name = e.optString("name", m.getKey());
            show(1_000_100 + Integer.parseInt(m.getKey().substring(3)), name,
                    tx("Motion while the phone was offline: ") + missed.get(m.getKey()) + "×", null, at, e, true, name, false);
        }
    }

    /** The snapshot is written a moment after the motion starts: ask a few times, then add it silently.
     *  On its own thread, so the next alert is not held up. */
    private void picture(String base, int id, String name, long at, JSONObject e) {
        PowerManager.WakeLock wl = stayAwake(60_000);
        new Thread(() -> {
            try {
                addPicture(base, id, name, at, e);
            } finally {
                if (wl.isHeld()) wl.release();
            }
        }, "cctv-alert-pic").start();
    }

    private void addPicture(String base, int id, String name, long at, JSONObject e) {
        for (long wait : new long[]{700, 1500, 3000, 6000, 10000}) {
            SystemClock.sleep(wait);
            HttpURLConnection c = null;
            try {
                if (!running) return;
                c = open(base + "/api/alerts/pic?cam=" + e.optString("cam") + "&t=" + e.optString("t"), 5000, 15000);
                int code = c.getResponseCode();
                if (code == 404) continue;
                if (code != 200) return;
                byte[] b = body(c, 4 << 20);
                Bitmap pic = BitmapFactory.decodeByteArray(b, 0, b.length);
                if (pic == null || !running) return;
                if (prefs(this).getLong("last_" + e.optString("cam"), 0) != at || !visible(id)) return;   // newer alert, or swiped away
                show(id, name, tx("Motion detected"), pic, at, e, false, name, true);
                return;
            } catch (Exception ignored) {
            } finally {
                if (c != null) c.disconnect();
            }
        }
    }

    private boolean visible(int id) {
        for (android.service.notification.StatusBarNotification s : getSystemService(NotificationManager.class).getActiveNotifications()) {
            if (s.getId() == id) return true;
        }
        return false;
    }

    // ------------------------------------------------------------------ notifications
    /** Android fixes sound and vibration when a channel is made, so each combination has its own. */
    static String motionChannel(Context c) {
        Opts o = opts(c);
        return "motion_" + (o.sound ? "s1" : "s0") + (o.vibrate ? "v1" : "v0");
    }

    static void channels(Context c) {
        NotificationManager nm = c.getSystemService(NotificationManager.class);
        Opts o = opts(c);
        NotificationChannel run = new NotificationChannel("running", tx(c, "Watching your cameras"), NotificationManager.IMPORTANCE_MIN);
        run.setShowBadge(false);
        nm.createNotificationChannel(run);
        NotificationChannel late = new NotificationChannel("late", tx(c, "Missed while offline"), NotificationManager.IMPORTANCE_LOW);
        nm.createNotificationChannel(late);
        String id = motionChannel(c);
        NotificationChannel m = new NotificationChannel(id, tx(c, "Motion alerts"), NotificationManager.IMPORTANCE_HIGH);
        if (o.sound) {
            m.setSound(RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION), new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_NOTIFICATION).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build());
        } else {
            m.setSound(null, null);
        }
        m.enableVibration(o.vibrate);
        if (o.vibrate) m.setVibrationPattern(new long[]{0, 400, 200, 400});
        nm.createNotificationChannel(m);
        for (NotificationChannel old : nm.getNotificationChannels()) {
            if (old.getId().startsWith("motion_") && !old.getId().equals(id)) nm.deleteNotificationChannel(old.getId());
        }
    }

    private PendingIntent openApp(int req, JSONObject e) {
        Intent i = new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        if (e != null && !e.optBoolean("test")) {
            i.putExtra("cam", e.optString("cam")).putExtra("date", e.optString("date")).putExtra("t", e.optDouble("t", 0));
        }
        return PendingIntent.getActivity(this, req, i, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private Notification runningNotification() {
        return new Notification.Builder(this, "running").setSmallIcon(R.drawable.ic_stat_camera).setColor(0xFF3FB950)
                .setContentTitle(tx("Watching your cameras")).setContentText(tx("You get an alert when a camera sees motion"))
                .setOngoing(true).setShowWhen(false).setContentIntent(openApp(0, null)).build();
    }

    private void loginNotification() {
        if ("login".equals(prefs(this).getString(K_STATE, ""))) return;        // said once
        post(LOGIN_ID, new Notification.Builder(this, "late").setSmallIcon(R.drawable.ic_stat_camera).setColor(0xFFD29922)
                .setContentTitle(tx("Camera alerts have stopped")).setContentText(tx("Open the app and log in again."))
                .setAutoCancel(true).setContentIntent(openApp(LOGIN_ID, null)).build());
    }

    private void show(int id, String title, String text, Bitmap pic, long at, JSONObject e, boolean late, String cam, boolean update) {
        Notification.Builder b = new Notification.Builder(this, late ? "late" : motionChannel(this))
                .setSmallIcon(R.drawable.ic_stat_camera).setColor(late ? 0xFF8B949E : 0xFFDA3633)
                .setContentTitle(title).setContentText(text).setWhen(at).setShowWhen(true).setAutoCancel(true)
                .setCategory(Notification.CATEGORY_EVENT).setVisibility(Notification.VISIBILITY_PRIVATE)
                .setOnlyAlertOnce(update).setContentIntent(openApp(id, e));
        if (pic != null) {
            b.setLargeIcon(pic).setStyle(new Notification.BigPictureStyle().bigPicture(pic).bigLargeIcon((Bitmap) null));
        }
        post(id, b.build());
    }

    private void post(int id, Notification n) {
        try {
            getSystemService(NotificationManager.class).notify(id, n);
        } catch (Exception ignored) { }                                         // not allowed: the dashboard says so
    }
}
