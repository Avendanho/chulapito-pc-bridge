package br.avendanho.chulapito;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;

import org.json.JSONObject;

import java.net.URI;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Alvo de compartilhamento enxuto: envia apenas links permitidos de YouTube, Prime Video e Crunchyroll. */
public final class ShareActivity extends Activity {
    private static final Pattern URL_PATTERN = Pattern.compile("https://[^\\s<>\"']+");

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        handleShare(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleShare(intent);
    }

    private void handleShare(Intent intent) {
        String text = intent == null ? null : intent.getStringExtra(Intent.EXTRA_TEXT);
        if (text == null || text.trim().isEmpty()) {
            finishWith("Nenhum link foi compartilhado.");
            return;
        }
        Matcher matcher = URL_PATTERN.matcher(text);
        while (matcher.find()) {
            String candidate = cleanUrl(matcher.group());
            String service = serviceForUrl(candidate);
            if (service != null) {
                sendVideoUrl(service, candidate);
                return;
            }
        }
        finishWith("Compartilhe um link https:// do YouTube, Prime Video ou Crunchyroll.");
    }

    private void sendVideoUrl(String service, String url) {
        if (!TokenStore.hasToken(this)) {
            finishWith("Cole o token no app Ver no PC primeiro.");
            return;
        }
        try {
            JSONObject payload = new JSONObject();
            payload.put("command", "abrir_video_do_celular");
            payload.put("servico", service);
            payload.put("url", url);
            BridgeClient.toast(this, "Mandando o link para o notebook...");
            BridgeClient.postCommand(this, payload, (ok, message) -> {
                BridgeClient.toast(this, ok ? "Link enviado. Deve abrir no segundo monitor." : message);
                finish();
            });
        } catch (Exception e) {
            finishWith("Não consegui enviar esse link.");
        }
    }

    private void finishWith(String message) {
        BridgeClient.toast(this, message);
        finish();
    }

    private static String cleanUrl(String url) {
        String clean = url.trim();
        while (!clean.isEmpty() && ").,;:!?]}".indexOf(clean.charAt(clean.length() - 1)) >= 0) {
            clean = clean.substring(0, clean.length() - 1);
        }
        return clean;
    }

    private static String serviceForUrl(String url) {
        try {
            URI uri = new URI(url);
            if (!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost() == null) return null;
            String host = uri.getHost().toLowerCase(Locale.ROOT);
            if (host.equals("youtu.be") || host.equals("youtube.com")
                    || host.endsWith(".youtube.com")
                    || host.equals("youtube-nocookie.com")
                    || host.endsWith(".youtube-nocookie.com")) {
                return "youtube";
            }
            if (host.equals("primevideo.com") || host.endsWith(".primevideo.com")
                    || host.equals("amazon.com") || host.endsWith(".amazon.com")
                    || host.equals("amazon.com.br") || host.endsWith(".amazon.com.br")) {
                return "prime_video";
            }
            if (host.equals("crunchyroll.com") || host.endsWith(".crunchyroll.com")) {
                return "crunchyroll";
            }
            return null;
        } catch (Exception ignored) {
            return null;
        }
    }
}
