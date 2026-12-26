package br.avendanho.chulapito;

import android.content.ComponentName;
import android.content.Context;
import android.media.MediaMetadata;
import android.media.session.MediaController;
import android.media.session.MediaSessionManager;
import android.media.session.PlaybackState;
import android.os.SystemClock;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** Lê somente sessões de mídia ativas, usando a permissão de acesso a notificações. */
final class MediaFinder {
    static final class CurrentMedia {
        final MediaController controller;
        final String service;
        final String title;
        final String channel;
        final long positionSeconds;
        final boolean playing;

        CurrentMedia(MediaController controller, String service, String title,
                     String channel, long positionSeconds, boolean playing) {
            this.controller = controller;
            this.service = service;
            this.title = title;
            this.channel = channel;
            this.positionSeconds = positionSeconds;
            this.playing = playing;
        }

        JSONObject toPayload() throws Exception {
            JSONObject payload = new JSONObject();
            payload.put("command", "abrir_video_do_celular");
            payload.put("servico", service);
            payload.put("titulo", title);
            if (channel != null && !channel.trim().isEmpty()) payload.put("canal", channel.trim());
            if (positionSeconds >= 0) payload.put("posicao_segundos", positionSeconds);
            return payload;
        }
    }

    private MediaFinder() {}

    static boolean hasNotificationAccess(Context context) {
        String enabled = android.provider.Settings.Secure.getString(
                context.getContentResolver(), "enabled_notification_listeners");
        if (enabled == null) return false;
        ComponentName component = new ComponentName(context, MediaNotificationListener.class);
        return enabled.contains(component.flattenToString())
                || enabled.contains(component.flattenToShortString());
    }

    static CurrentMedia findCurrent(Context context) {
        if (!hasNotificationAccess(context)) return null;
        MediaSessionManager manager = (MediaSessionManager)
                context.getSystemService(Context.MEDIA_SESSION_SERVICE);
        if (manager == null) return null;
        ComponentName listener = new ComponentName(context, MediaNotificationListener.class);
        List<MediaController> controllers;
        try {
            controllers = manager.getActiveSessions(listener);
        } catch (SecurityException ignored) {
            return null;
        }
        if (controllers == null || controllers.isEmpty()) return null;

        List<CurrentMedia> candidates = new ArrayList<>();
        for (MediaController controller : controllers) {
            String service = serviceForPackage(controller.getPackageName());
            if (service == null) continue;
            MediaMetadata metadata = controller.getMetadata();
            if (metadata == null) continue;
            String title = firstText(
                    metadata.getString(MediaMetadata.METADATA_KEY_DISPLAY_TITLE),
                    metadata.getString(MediaMetadata.METADATA_KEY_TITLE));
            if (title == null || title.trim().isEmpty()) continue;
            String channel = firstText(
                    metadata.getString(MediaMetadata.METADATA_KEY_DISPLAY_SUBTITLE),
                    metadata.getString(MediaMetadata.METADATA_KEY_ARTIST),
                    metadata.getString(MediaMetadata.METADATA_KEY_ALBUM_ARTIST),
                    metadata.getString(MediaMetadata.METADATA_KEY_AUTHOR));
            PlaybackState state = controller.getPlaybackState();
            boolean playing = state != null && state.getState() == PlaybackState.STATE_PLAYING;
            long positionSeconds = positionSeconds(state);
            candidates.add(new CurrentMedia(controller, service, title.trim(),
                    channel == null ? "" : channel.trim(), positionSeconds, playing));
        }
        if (candidates.isEmpty()) return null;
        Collections.sort(candidates, (a, b) -> {
            if (a.playing != b.playing) return a.playing ? -1 : 1;
            long aUpdate = lastUpdate(a.controller);
            long bUpdate = lastUpdate(b.controller);
            return Long.compare(bUpdate, aUpdate);
        });
        return candidates.get(0);
    }

    static void sendCurrentToPc(Context context) {
        if (!TokenStore.hasToken(context)) {
            BridgeClient.toast(context, "Cole o token no app Ver no PC primeiro.");
            return;
        }
        if (!hasNotificationAccess(context)) {
            BridgeClient.toast(context,
                    "Permita o acesso a notificações do Ver no PC para identificar o vídeo.");
            return;
        }
        CurrentMedia media = findCurrent(context);
        if (media == null) {
            BridgeClient.toast(context,
                    "Nenhum vídeo ativo identificado. Abra o vídeo no YouTube ou compartilhe o link para Ver no PC.");
            return;
        }
        try {
            JSONObject payload = media.toPayload();
            try {
                media.controller.getTransportControls().pause();
            } catch (Exception ignored) {
                // Se o app recusar pausar, ainda enviamos o título identificado.
            }
            BridgeClient.postCommand(context, payload, (ok, message) ->
                    BridgeClient.toast(context, ok
                            ? "Mandando para o notebook: " + media.title
                            : message));
        } catch (Exception e) {
            BridgeClient.toast(context, "Não consegui montar o envio do vídeo atual.");
        }
    }

    private static long positionSeconds(PlaybackState state) {
        if (state == null || state.getPosition() < 0) return -1;
        long positionMs = state.getPosition();
        if (state.getState() == PlaybackState.STATE_PLAYING) {
            long elapsed = SystemClock.elapsedRealtime() - state.getLastPositionUpdateTime();
            if (elapsed > 0) positionMs += (long) (elapsed * state.getPlaybackSpeed());
        }
        return Math.max(0, positionMs / 1000);
    }

    private static long lastUpdate(MediaController controller) {
        PlaybackState state = controller.getPlaybackState();
        return state == null ? 0 : state.getLastPositionUpdateTime();
    }

    private static String firstText(String... values) {
        for (String value : values) {
            if (value != null && !value.trim().isEmpty()) return value;
        }
        return null;
    }

    private static String serviceForPackage(String packageName) {
        if (packageName == null) return null;
        switch (packageName) {
            case "com.google.android.youtube":
            case "com.google.android.apps.youtube.music":
                return "youtube";
            case "com.amazon.avod.thirdpartyclient":
            case "com.amazon.amazonvideo.livingroom":
            case "com.amazon.avod":
                return "prime_video";
            case "com.crunchyroll.crunchyroid":
                return "crunchyroll";
            default:
                return null;
        }
    }
}
