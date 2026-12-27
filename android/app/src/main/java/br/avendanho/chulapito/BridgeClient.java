package br.avendanho.chulapito;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import javax.net.ssl.HttpsURLConnection;

/** Cliente mínimo da ponte. Host fixo, HTTPS, sem redirecionamento e sem log de token. */
final class BridgeClient {
    static final String HOST = "seu-pc.sua-rede.ts.net";
    static final String BASE_URL = "https://" + HOST;
    private static final ExecutorService EXECUTOR = Executors.newSingleThreadExecutor();
    private static final ExecutorService EXECUTOR_FAST = Executors.newFixedThreadPool(2);
    private static final Handler MAIN = new Handler(Looper.getMainLooper());

    interface Callback {
        void onResult(boolean ok, String message);
    }

    private BridgeClient() {}

    static void postCommand(Context context, JSONObject payload, Callback callback) {
        request(context, "/command", "POST", payload, 8000, 15000, EXECUTOR, callback);
    }

    /** Caminho rápido para widget e controles rápidos (timeout total <= 7,5s, abaixo do limite de ANR). */
    static void postCommandFast(Context context, JSONObject payload, Callback callback) {
        request(context, "/command", "POST", payload, 3000, 4500, EXECUTOR_FAST, callback);
    }

    static void testConnection(Context context, Callback callback) {
        request(context, "/estado", "GET", null, 8000, 15000, EXECUTOR, callback);
    }

    private static void request(Context context, String path, String method,
                                JSONObject payload, int connectTimeoutMs, int readTimeoutMs,
                                ExecutorService executor, Callback callback) {
        Context appContext = context.getApplicationContext();
        String token = TokenStore.getToken(appContext);
        if (token == null || token.trim().isEmpty()) {
            deliver(callback, false, "Cole o token no app Ver no PC primeiro.");
            return;
        }
        executor.execute(() -> {
            HttpsURLConnection connection = null;
            try {
                URL url = new URL(BASE_URL + path);
                if (!HOST.equals(url.getHost()) || !"https".equals(url.getProtocol())) {
                    throw new IllegalStateException("Host inválido");
                }
                connection = (HttpsURLConnection) url.openConnection();
                connection.setInstanceFollowRedirects(false);
                connection.setConnectTimeout(connectTimeoutMs);
                connection.setReadTimeout(readTimeoutMs);
                connection.setRequestMethod(method);
                connection.setRequestProperty("Accept", "application/json");
                connection.setRequestProperty("X-Chulapito-Token", token.trim());
                if (payload != null) {
                    byte[] body = payload.toString().getBytes(StandardCharsets.UTF_8);
                    connection.setDoOutput(true);
                    connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                    connection.setFixedLengthStreamingMode(body.length);
                    try (OutputStream out = connection.getOutputStream()) {
                        out.write(body);
                    }
                }
                int code = connection.getResponseCode();
                String response = readLimited(code >= 200 && code < 300
                        ? connection.getInputStream() : connection.getErrorStream());
                if (code >= 200 && code < 300) {
                    deliver(callback, true, friendlySuccess(path, response));
                } else if (code == 401 || code == 403) {
                    deliver(callback, false, "Token recusado pela ponte. Confira o token no app.");
                } else {
                    deliver(callback, false, "A ponte respondeu erro " + code + ". " + shortText(response));
                }
            } catch (Exception e) {
                deliver(callback, false,
                        "Notebook dormindo ou sem resposta. Confira o Tailscale no celular.");
            } finally {
                if (connection != null) connection.disconnect();
            }
        });
    }

    private static String friendlySuccess(String path, String response) {
        if ("/estado".equals(path)) return "Conexão ok. Notebook alcançável pela rede privada.";
        try {
            JSONObject json = new JSONObject(response);
            String message = json.optString("message", "");
            if (!message.isEmpty()) return message;
            String status = json.optString("status", "");
            if (!status.isEmpty()) return "Enviado para o notebook: " + status;
        } catch (Exception ignored) {
            // Resposta não JSON ainda pode significar sucesso HTTP.
        }
        return "Enviado para o notebook.";
    }

    private static String readLimited(InputStream input) throws Exception {
        if (input == null) return "";
        StringBuilder builder = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(
                new InputStreamReader(input, StandardCharsets.UTF_8))) {
            char[] buffer = new char[1024];
            int read;
            while ((read = reader.read(buffer)) != -1 && builder.length() < 8192) {
                builder.append(buffer, 0, Math.min(read, 8192 - builder.length()));
            }
        }
        return builder.toString();
    }

    private static String shortText(String text) {
        if (text == null) return "";
        String clean = text.replaceAll("\\s+", " ").trim();
        return clean.length() > 180 ? clean.substring(0, 180) : clean;
    }

    private static void deliver(Callback callback, boolean ok, String message) {
        if (callback != null) {
            MAIN.post(() -> callback.onResult(ok, message));
        }
    }

    static void toast(Context context, String message) {
        MAIN.post(() -> Toast.makeText(context.getApplicationContext(), message, Toast.LENGTH_LONG).show());
    }
}
