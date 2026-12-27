package com.pairleaf.helper;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.Settings;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.ScrollView;
import android.graphics.drawable.GradientDrawable;
import android.widget.LinearLayout;
import android.widget.Switch;
import android.widget.TextView;

public class MainActivity extends Activity {
    private TextView status;
    private final Handler handler = new Handler(Looper.getMainLooper());

    private final Runnable refresh = new Runnable() {
        @Override public void run() {
            updateStatus();
            handler.postDelayed(this, 1000);
        }
    };

    @Override protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        int pad = (int) (20 * getResources().getDisplayMetrics().density);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(pad, pad * 2, pad, pad * 2);
        ScrollView page = new ScrollView(this);
        page.setFillViewport(true);
        page.setBackgroundColor(Color.rgb(12, 30, 33));
        page.addView(root);
        getWindow().setStatusBarColor(Color.rgb(12, 30, 33));

        TextView title = new TextView(this);
        title.setText("Pairleaf");
        title.setTextColor(Color.rgb(176, 247, 205));
        title.setTypeface(android.graphics.Typeface.DEFAULT_BOLD);
        title.setTextSize(36);
        title.setPadding(0, 0, 0, pad / 2);
        root.addView(title);

        TextView sub = new TextView(this);
        sub.setText("Keeps wireless debugging switched on so your Mac can always reconnect. "
                + "Android turns it off on every Wi-Fi drop; this app turns it back on.");
        sub.setTextSize(16);
        sub.setTextColor(Color.rgb(193, 211, 212));
        sub.setPadding(0, 0, 0, pad);
        root.addView(sub);

        Switch sw = new Switch(this);
        sw.setText("Keep wireless debugging on");
        sw.setTextSize(17);
        sw.setTextColor(Color.WHITE);
        sw.setPadding(0, pad, 0, pad);
        sw.setChecked(KeeperService.isEnabled(this));
        sw.setOnCheckedChangeListener((b, on) -> {
            KeeperService.setEnabled(this, on);
            Intent i = new Intent(this, KeeperService.class);
            if (on) startForegroundService(i);
            updateStatus();
        });
        root.addView(sw);

        status = new TextView(this);
        status.setTextSize(15);
        status.setPadding(pad, pad, pad, pad);
        status.setLineSpacing(pad / 3f, 1f);
        GradientDrawable card = new GradientDrawable();
        card.setCornerRadius(pad);
        card.setColor(Color.rgb(25, 52, 54));
        status.setBackground(card);
        status.setTextIsSelectable(true);
        root.addView(status);

        Button battery = new Button(this);
        battery.setText("Allow background use (battery)");
        battery.setOnClickListener(v -> {
            try {
                Intent i = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                        Uri.parse("package:" + getPackageName()));
                startActivity(i);
            } catch (Throwable t) {
                startActivity(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));
            }
        });
        root.addView(battery);

        Button dev = new Button(this);
        dev.setText("Open Developer options (trust this Wi-Fi)");
        dev.setOnClickListener(v -> {
            try {
                startActivity(new Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS));
            } catch (Throwable ignored) {
            }
        });
        root.addView(dev);

        if (Build.VERSION.SDK_INT >= 31) {
            java.util.ArrayList<String> missing = new java.util.ArrayList<>();
            if (checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) != android.content.pm.PackageManager.PERMISSION_GRANTED)
                missing.add(Manifest.permission.BLUETOOTH_CONNECT);
            if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED)
                missing.add(Manifest.permission.POST_NOTIFICATIONS);
            if (!missing.isEmpty()) requestPermissions(missing.toArray(new String[0]), 1);
        }

        if (KeeperService.isEnabled(this)) {
            try { startForegroundService(new Intent(this, KeeperService.class)); } catch (Throwable ignored) {}
        }

        for (Button action : new Button[]{battery, dev}) {
            action.setAllCaps(false);
            action.setBackgroundTintList(android.content.res.ColorStateList.valueOf(Color.rgb(173, 241, 201)));
            action.setTextColor(Color.rgb(12, 30, 33));
            action.setMinHeight(3 * pad);
        }
        TextView credit = new TextView(this);
        credit.setText("Pairleaf edition by Shanmukh Sharma");
        credit.setPadding(0, pad, 0, 0);
        credit.setTextColor(Color.rgb(163, 192, 190));
        root.addView(credit);
        setContentView(page);
    }

    private void updateStatus() {
        boolean granted = checkCallingOrSelfPermission(Manifest.permission.WRITE_SECURE_SETTINGS)
                == android.content.pm.PackageManager.PERMISSION_GRANTED;
        boolean wifi = StatusServer.wifiConnected(this);
        int adbWifi = StatusServer.adbWifiEnabled(this);
        int port = StatusServer.adbPort();
        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        boolean ignoringBattery = pm != null && pm.isIgnoringBatteryOptimizations(getPackageName());

        StringBuilder sb = new StringBuilder();
        sb.append("Permission: ").append(granted ? "OK" : "MISSING (grant WRITE_SECURE_SETTINGS from the Mac)").append('\n');
        sb.append("Wi-Fi: ").append(wifi ? "connected" : "not connected");
        if (wifi) sb.append(" (").append(StatusServer.wifiSsid(this)).append(')');
        sb.append('\n');
        sb.append("Wireless debugging: ").append(adbWifi == 1 ? "ON" : "off");
        if (port > 0) sb.append(" (adb port ").append(port).append(')');
        sb.append('\n');
        sb.append("Background: ").append(ignoringBattery ? "unrestricted" : "may be limited by battery saver").append('\n');
        sb.append("Mac helper endpoint: port ").append(StatusServer.PORT);
        status.setText(sb.toString());
        status.setTextColor(granted ? Color.rgb(195, 253, 218) : Color.rgb(255, 196, 152));
    }

    @Override protected void onResume() {
        super.onResume();
        handler.post(refresh);
    }

    @Override protected void onPause() {
        super.onPause();
        handler.removeCallbacks(refresh);
    }
}
