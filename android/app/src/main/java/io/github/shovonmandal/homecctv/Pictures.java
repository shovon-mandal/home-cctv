package io.github.shovonmandal.homecctv;

import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.media.MediaScannerConnection;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;

/** Puts a snapshot from the dashboard into the phone's gallery: Pictures/Home CCTV. */
final class Pictures {
    static final String FOLDER = "Home CCTV";
    private static final byte[] PNG = {(byte) 0x89, 'P', 'N', 'G', 13, 10, 26, 10};

    static boolean isPng(byte[] b) {
        if (b == null || b.length <= PNG.length) return false;
        for (int i = 0; i < PNG.length; i++) if (b[i] != PNG[i]) return false;
        return true;
    }

    /** The page names the file; only a plain .png name inside our own folder is allowed. */
    static String safeName(String name) {
        String n = (name == null ? "" : name).replaceAll("(?i)\\.png$", "").replaceAll("[^\\p{L}\\p{M}\\p{N}_-]+", "_");
        if (n.length() > 80) n = n.substring(n.length() - 80);          // the end holds the date and time
        return (n.isEmpty() ? "snapshot" : n) + ".png";
    }

    static void save(Context c, String name, byte[] png) throws IOException {
        if (!isPng(png)) throw new IOException("not a picture");
        name = safeName(name);
        if (Build.VERSION.SDK_INT >= 29) saveToMediaStore(c, name, png);
        else saveToFile(c, name, png);
    }

    private static void saveToMediaStore(Context c, String name, byte[] png) throws IOException {
        ContentResolver r = c.getContentResolver();
        ContentValues v = new ContentValues();
        v.put(MediaStore.Images.Media.DISPLAY_NAME, name);
        v.put(MediaStore.Images.Media.MIME_TYPE, "image/png");
        v.put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/" + FOLDER);
        v.put(MediaStore.Images.Media.IS_PENDING, 1);                   // hidden until it is complete
        Uri u = r.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, v);
        if (u == null) throw new IOException("no storage");
        try {
            try (OutputStream o = r.openOutputStream(u)) {
                if (o == null) throw new IOException("no storage");
                o.write(png);
            }
            ContentValues done = new ContentValues();
            done.put(MediaStore.Images.Media.IS_PENDING, 0);
            r.update(u, done, null, null);
        } catch (IOException | RuntimeException e) {
            try { r.delete(u, null, null); } catch (RuntimeException ignored) { }
            throw e;
        }
    }

    /** Android 8 and 9: needs the storage permission. */
    @SuppressWarnings("deprecation")
    private static void saveToFile(Context c, String name, byte[] png) throws IOException {
        File dir = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_PICTURES), FOLDER);
        if (!dir.isDirectory() && !dir.mkdirs()) throw new IOException("no storage");
        File f = new File(dir, name);
        try (FileOutputStream o = new FileOutputStream(f)) {
            o.write(png);
        } catch (IOException e) {
            f.delete();
            throw e;
        }
        MediaScannerConnection.scanFile(c, new String[]{f.getPath()}, new String[]{"image/png"}, null);
    }

    private Pictures() { }
}
