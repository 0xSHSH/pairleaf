package com.pairleaf.helper;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

// The manifest restricts this explicit broadcast to privileged callers such as adb shell.
public final class ModeReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        if (!"com.pairleaf.helper.MODE".equals(intent.getAction()) || !intent.hasExtra("tcpip")) return;
        KeeperService.setTcpipMode(context, intent.getBooleanExtra("tcpip", false));
        setResultCode(1);
    }
}
