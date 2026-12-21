package io.github.shovonmandal.homecctv;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** Starts the motion alerts again after a phone restart or an app update, and looks in on them
 *  every few minutes, in case Android stopped them. */
public class BootReceiver extends BroadcastReceiver {
    static final String CHECK = "io.github.shovonmandal.homecctv.CHECK";

    @Override
    public void onReceive(Context ctx, Intent intent) {
        String a = intent == null ? null : intent.getAction();
        if (Intent.ACTION_BOOT_COMPLETED.equals(a) || Intent.ACTION_MY_PACKAGE_REPLACED.equals(a) || CHECK.equals(a)) {
            AlertService.start(ctx);
        }
    }
}
