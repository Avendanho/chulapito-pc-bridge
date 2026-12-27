package br.avendanho.chulapito;

import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.widget.RemoteViews;

/** Widget 4x2 da tela inicial com modos, volume, pausa e feedback amigavel. */
public final class ChulapitoWidgetProvider extends AppWidgetProvider {
    @Override
    public void onUpdate(Context context, AppWidgetManager manager, int[] appWidgetIds) {
        String status = TokenStore.hasToken(context) ? "PRONTO" : "SEM ACESSO";
        int ledRes = TokenStore.hasToken(context) ? R.drawable.widget_led_off : R.drawable.widget_led_warn;
        String feedback = TokenStore.hasToken(context) ? "Pronto para usar" : "Configure o token no app";
        for (int widgetId : appWidgetIds) {
            manager.updateAppWidget(widgetId, buildViews(context, status, ledRes, feedback));
        }
    }

    static RemoteViews buildViews(Context context, String statusText, int ledRes, String feedbackText) {
        RemoteViews views = new RemoteViews(context.getPackageName(), R.layout.widget_chulapito);
        views.setTextViewText(R.id.widget_status, statusText);
        views.setImageViewResource(R.id.widget_status_led, ledRes);
        views.setTextViewText(R.id.widget_feedback, feedbackText);

        // Toque no cabecalho abre o app para configurar token ou abrir o painel completo.
        Intent openApp = new Intent(context, MainActivity.class);
        openApp.setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent openPi = PendingIntent.getActivity(
                context, 100, openApp, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        views.setOnClickPendingIntent(R.id.widget_header, openPi);

        // Cada botao usa acao fixa unica + requestCode unico em receiver nao exportado (exported=false).
        views.setOnClickPendingIntent(R.id.btn_mode_cinema,
                actionIntent(context, WidgetActionReceiver.ACTION_MODO_CINEMA, 201));
        views.setOnClickPendingIntent(R.id.btn_mode_jogo,
                actionIntent(context, WidgetActionReceiver.ACTION_MODO_JOGO, 202));
        views.setOnClickPendingIntent(R.id.btn_mode_estudo,
                actionIntent(context, WidgetActionReceiver.ACTION_MODO_ESTUDO, 203));
        views.setOnClickPendingIntent(R.id.btn_vol_down,
                actionIntent(context, WidgetActionReceiver.ACTION_VOL_MENOS, 204));
        views.setOnClickPendingIntent(R.id.btn_vol_mute,
                actionIntent(context, WidgetActionReceiver.ACTION_VOL_MUDO, 205));
        views.setOnClickPendingIntent(R.id.btn_vol_up,
                actionIntent(context, WidgetActionReceiver.ACTION_VOL_MAIS, 206));
        views.setOnClickPendingIntent(R.id.btn_media_play,
                actionIntent(context, WidgetActionReceiver.ACTION_PLAY_PAUSE, 207));
        return views;
    }

    private static PendingIntent actionIntent(Context context, String action, int requestCode) {
        Intent intent = new Intent(context, WidgetActionReceiver.class);
        intent.setAction(action);
        intent.addFlags(Intent.FLAG_RECEIVER_FOREGROUND);
        return PendingIntent.getBroadcast(
                context,
                requestCode,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    static void updateStatus(Context context, String statusText, int ledRes, String feedbackText) {
        Context app = context.getApplicationContext();
        AppWidgetManager manager = AppWidgetManager.getInstance(app);
        int[] ids = manager.getAppWidgetIds(new ComponentName(app, ChulapitoWidgetProvider.class));
        if (ids == null || ids.length == 0) return;
        RemoteViews views = buildViews(app, statusText, ledRes, feedbackText);
        manager.updateAppWidget(ids, views);
    }
}
