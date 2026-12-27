package br.avendanho.chulapito;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Build;

import org.json.JSONArray;
import org.json.JSONObject;

/** Espelho local de avisos da ponte via cursor ?desde=<id>. Desligado por padrão, sem conteúdo pessoal. */
final class AlertsNotifier {
    static final String PREFS_NAME = "chulapito_alerts_prefs";
    private static final String KEY_ENABLED = "alerts_mirror_enabled";
    private static final String KEY_LAST_ID = "last_seen_alert_id";
    static final String CHANNEL_DEFAULT = "chulapito_avisos";
    static final String CHANNEL_PRIORITY = "chulapito_prioridade";

    private AlertsNotifier() {}

    static boolean isEnabled(Context context) {
        SharedPreferences sp = context.getApplicationContext()
                .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        return sp.getBoolean(KEY_ENABLED, false);
    }

    static void setEnabled(Context context, boolean enabled) {
        SharedPreferences sp = context.getApplicationContext()
                .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        sp.edit().putBoolean(KEY_ENABLED, enabled).apply();
        if (enabled) {
            ensureChannels(context);
            AlertsSyncJobService.schedule(context);
        } else {
            AlertsSyncJobService.cancel(context);
        }
    }

    static long getLastSeenId(Context context) {
        SharedPreferences sp = context.getApplicationContext()
                .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        return sp.getLong(KEY_LAST_ID, 0L);
    }

    private static void setLastSeenId(Context context, long id) {
        SharedPreferences sp = context.getApplicationContext()
                .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        sp.edit().putLong(KEY_LAST_ID, Math.max(0L, id)).apply();
    }

    static void ensureChannels(Context context) {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationManager nm = (NotificationManager) context.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return;

        NotificationChannel def = new NotificationChannel(
                CHANNEL_DEFAULT,
                "Avisos do notebook",
                NotificationManager.IMPORTANCE_DEFAULT
        );
        def.setDescription("Downloads concluídos, chamadas no Discord e avisos da ponte.");
        def.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
        nm.createNotificationChannel(def);

        NotificationChannel prio = new NotificationChannel(
                CHANNEL_PRIORITY,
                "Alertas importantes",
                NotificationManager.IMPORTANCE_HIGH
        );
        prio.setDescription("Bateria baixa, temperatura alta ou despertar inesperado do notebook.");
        prio.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
        nm.createNotificationChannel(prio);
    }

    private static boolean isPriorityType(String type) {
        return "bateria_baixa".equals(type)
                || "temperatura_alta".equals(type)
                || "despertar_inesperado".equals(type)
                || "modo_dormir_iminente".equals(type)
                || "presenca_bloqueio_iminente".equals(type);
    }

    private static String friendlyTitle(String type) {
        if ("chamada_discord".equals(type)) return "Chamada no Discord";
        if ("reuniao_comecando".equals(type)) return "Reunião aberta no notebook";
        if ("steam_download".equals(type)) return "Download da Steam concluído";
        if ("download_concluido".equals(type)) return "Download concluído";
        if ("bateria_baixa".equals(type)) return "Bateria baixa";
        if ("bateria_cheia".equals(type)) return "Bateria cheia";
        if ("temperatura_alta".equals(type)) return "Notebook quente";
        if ("despertar_inesperado".equals(type)) return "Notebook acordou";
        if ("ponte_reiniciada".equals(type)) return "Ponte voltou ao ar";
        if ("modo_dormir_iminente".equals(type)) return "Timer de sono";
        if ("presenca_bloqueio_iminente".equals(type)) return "Bloqueio por ausência";
        if ("foco_concluido".equals(type)) return "Sessão de foco concluída";
        return "Aviso do notebook";
    }

    static void showAlert(Context context, long id, String type, String title, String message) {
        Context app = context.getApplicationContext();
        ensureChannels(app);
        NotificationManager nm = (NotificationManager) app.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return;

        Intent openIntent = new Intent(app, MainActivity.class);
        openIntent.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent pi = PendingIntent.getActivity(
                app,
                (int) (id % 10000),
                openIntent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );

        String channel = isPriorityType(type) ? CHANNEL_PRIORITY : CHANNEL_DEFAULT;
        Notification.Builder builder = new Notification.Builder(app, channel)
                .setSmallIcon(R.drawable.ic_tile_hat)
                .setContentTitle(title != null && !title.isEmpty() ? title : friendlyTitle(type))
                .setContentText(message != null ? message : "Evento registrado na ponte.")
                .setStyle(new Notification.BigTextStyle().bigText(message != null ? message : ""))
                .setVisibility(Notification.VISIBILITY_PRIVATE)
                .setContentIntent(pi)
                .setAutoCancel(true);

        int notifId = 5000 + (int) (Math.abs(id) % 500);
        nm.notify(notifId, builder.build());
    }

    static String syncNowBlocking(Context context, boolean allowToast) {
        Context app = context.getApplicationContext();
        if (!TokenStore.hasToken(app)) {
            return "Salve o token primeiro.";
        }
        long lastId = getLastSeenId(app);
        BridgeClient.SyncResult res = BridgeClient.getJsonSync(app, "/avisos?desde=" + lastId, 5000, 10000);
        if (!res.ok || res.json == null) {
            return res.message != null ? res.message : "Não consegui verificar avisos agora.";
        }

        JSONArray arr = res.json.optJSONArray("avisos");
        if (arr == null) arr = new JSONArray();
        long maxId = lastId;
        long latestField = res.json.optLong("latest_id", res.json.optLong("ultimo_id", 0L));
        if (latestField > maxId) maxId = latestField;

        int posted = 0;
        boolean firstBootstrap = (lastId == 0L);
        for (int i = 0; i < arr.length(); i++) {
            JSONObject item = arr.optJSONObject(i);
            if (item == null) continue;
            long id = item.optLong("id", 0L);
            if (id > maxId) maxId = id;
            if (!firstBootstrap) {
                String tipo = item.optString("tipo", item.optString("type", "aviso"));
                String texto = item.optString("texto", item.optString("message", ""));
                if (!texto.isEmpty()) {
                    showAlert(app, id, tipo, friendlyTitle(tipo), texto);
                    posted++;
                }
            }
        }
        if (maxId > lastId) {
            setLastSeenId(app, maxId);
        }
        if (firstBootstrap) {
            return "Avisos sincronizados. Novos eventos passarão a notificar aqui.";
        }
        if (posted == 0) {
            return "Nenhum aviso novo desde a última verificação.";
        }
        return posted + (posted == 1 ? " aviso novo recebido." : " avisos novos recebidos.");
    }
}
