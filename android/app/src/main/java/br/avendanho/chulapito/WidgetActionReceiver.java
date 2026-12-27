package br.avendanho.chulapito;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;

import org.json.JSONObject;

/**
 * Receiver interno (exported="false") das acoes fixas do widget.
 * Nunca aceita comando livre nem token vindos de extras do Intent.
 */
public final class WidgetActionReceiver extends BroadcastReceiver {
    static final String ACTION_MODO_CINEMA = "br.avendanho.chulapito.WIDGET_MODO_CINEMA";
    static final String ACTION_MODO_JOGO = "br.avendanho.chulapito.WIDGET_MODO_JOGO";
    static final String ACTION_MODO_ESTUDO = "br.avendanho.chulapito.WIDGET_MODO_ESTUDO";
    static final String ACTION_VOL_MENOS = "br.avendanho.chulapito.WIDGET_VOL_MENOS";
    static final String ACTION_VOL_MUDO = "br.avendanho.chulapito.WIDGET_VOL_MUDO";
    static final String ACTION_VOL_MAIS = "br.avendanho.chulapito.WIDGET_VOL_MAIS";
    static final String ACTION_PLAY_PAUSE = "br.avendanho.chulapito.WIDGET_PLAY_PAUSE";

    private static final String PREFS = "chulapito_widget_state";
    private static final String KEY_GAME_ARMED_AT = "modo_jogo_armed_at";
    private static final long CONFIRM_WINDOW_MS = 5000L;

    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent == null || intent.getAction() == null) return;
        final String action = intent.getAction();
        final Context appContext = context.getApplicationContext();

        final String command;
        final String busyLabel;
        final String okLabel;
        switch (action) {
            case ACTION_MODO_CINEMA:
                command = "modo_cinema";
                busyLabel = "Ligando modo cinema...";
                okLabel = "Modo cinema ativado";
                break;
            case ACTION_MODO_JOGO:
                if (!consumeGameConfirmWindow(appContext)) {
                    ChulapitoWidgetProvider.updateStatus(
                            appContext, "CONFIRMAR", R.drawable.widget_led_warn,
                            "Toque em Jogo de novo (5s) para confirmar");
                    BridgeClient.toast(appContext, "Toque em Jogo novamente para confirmar (fecha apps de trabalho).");
                    return;
                }
                command = "modo_jogo";
                busyLabel = "Preparando modo jogo...";
                okLabel = "Modo jogo ativado";
                break;
            case ACTION_MODO_ESTUDO:
                command = "modo_estudo";
                busyLabel = "Ligando modo estudo...";
                okLabel = "Modo estudo ativado";
                break;
            case ACTION_VOL_MENOS:
                command = "volume_menos";
                busyLabel = "Diminuindo volume...";
                okLabel = "Volume diminuído";
                break;
            case ACTION_VOL_MUDO:
                command = "volume_mudo";
                busyLabel = "Alternando som...";
                okLabel = "Som alternado";
                break;
            case ACTION_VOL_MAIS:
                command = "volume_mais";
                busyLabel = "Aumentando volume...";
                okLabel = "Volume aumentado";
                break;
            case ACTION_PLAY_PAUSE:
                command = "midia_play_pause";
                busyLabel = "Enviando pausa/play...";
                okLabel = "Play / Pause enviado";
                break;
            default:
                return;
        }

        if (!TokenStore.hasToken(appContext)) {
            ChulapitoWidgetProvider.updateStatus(
                    appContext, "SEM ACESSO", R.drawable.widget_led_warn,
                    "Configure o token no app primeiro");
            BridgeClient.toast(appContext, "Cole o token no app Ver no PC primeiro.");
            return;
        }

        ChulapitoWidgetProvider.updateStatus(
                appContext, "ENVIANDO", R.drawable.widget_led_off, busyLabel);

        final PendingResult pending = goAsync();
        try {
            JSONObject payload = new JSONObject();
            payload.put("command", command);
            BridgeClient.postCommandFast(appContext, payload, (ok, message) -> {
                try {
                    if (ok) {
                        ChulapitoWidgetProvider.updateStatus(
                                appContext, "ONLINE", R.drawable.widget_led_ok, okLabel);
                    } else {
                        String shortMsg = message != null && message.contains("Token")
                                ? "Token recusado — confira no app"
                                : "Notebook dormindo ou sem rede";
                        ChulapitoWidgetProvider.updateStatus(
                                appContext, "DORMINDO", R.drawable.widget_led_warn, shortMsg);
                        BridgeClient.toast(appContext, message);
                    }
                } finally {
                    pending.finish();
                }
            });
        } catch (Exception e) {
            try {
                ChulapitoWidgetProvider.updateStatus(
                        appContext, "ERRO", R.drawable.widget_led_warn, "Não foi possível enviar");
            } finally {
                pending.finish();
            }
        }
    }

    private static boolean consumeGameConfirmWindow(Context context) {
        SharedPreferences prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        long now = System.currentTimeMillis();
        long armedAt = prefs.getLong(KEY_GAME_ARMED_AT, 0L);
        if (armedAt > 0L && (now - armedAt) <= CONFIRM_WINDOW_MS) {
            prefs.edit().remove(KEY_GAME_ARMED_AT).apply();
            return true;
        }
        prefs.edit().putLong(KEY_GAME_ARMED_AT, now).apply();
        return false;
    }
}
