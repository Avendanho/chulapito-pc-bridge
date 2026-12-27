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

    interface JsonCallback {
        void onResult(boolean ok, int code, JSONObject json, String message);
    }

    static final class SyncResult {
        final boolean ok;
        final int code;
        final JSONObject json;
        final String message;

        SyncResult(boolean ok, int code, JSONObject json, String message) {
            this.ok = ok;
            this.code = code;
            this.json = json;
            this.message = message;
        }
    }

    private BridgeClient() {}

    static void postCommand(Context context, JSONObject payload, Callback callback) {
        request(context, "/command", "POST", payload, 8000, 15000, EXECUTOR,
                (ok, code, json, msg) -> {
                    if (callback != null) callback.onResult(ok, msg);
                });
    }

    /** Caminho rápido para widget e controles rápidos (timeout total <= 7,5s, abaixo do limite de ANR). */
    static void postCommandFast(Context context, JSONObject payload, Callback callback) {
        request(context, "/command", "POST", payload, 3000, 4500, EXECUTOR_FAST,
                (ok, code, json, msg) -> {
                    if (callback != null) callback.onResult(ok, msg);
                });
    }

    static void postCommandRaw(Context context, JSONObject payload, JsonCallback callback) {
        request(context, "/command", "POST", payload, 8000, 15000, EXECUTOR, callback);
    }

    static void getJson(Context context, String path, JsonCallback callback) {
        request(context, path, "GET", null, 8000, 15000, EXECUTOR, callback);
    }

    static void testConnection(Context context, Callback callback) {
        request(context, "/estado", "GET", null, 8000, 15000, EXECUTOR,
                (ok, code, json, msg) -> {
                    if (callback != null) callback.onResult(ok, msg);
                });
    }

    /** Requisição síncrona para execução em thread de fundo (ex.: JobService). */
    static SyncResult getJsonSync(Context context, String path, int connectTimeoutMs, int readTimeoutMs) {
        return requestSync(context, path, "GET", null, connectTimeoutMs, readTimeoutMs);
    }

    private static void request(Context context, String path, String method,
                                JSONObject payload, int connectTimeoutMs, int readTimeoutMs,
                                ExecutorService executor, JsonCallback callback) {
        Context appContext = context.getApplicationContext();
        executor.execute(() -> {
            SyncResult res = requestSync(appContext, path, method, payload, connectTimeoutMs, readTimeoutMs);
            deliverJson(callback, res.ok, res.code, res.json, res.message);
        });
    }

    private static SyncResult requestSync(Context context, String path, String method,
                                          JSONObject payload, int connectTimeoutMs, int readTimeoutMs) {
        Context appContext = context.getApplicationContext();
        String token = TokenStore.getToken(appContext);
        if (token == null || token.trim().isEmpty()) {
            return new SyncResult(false, 0, null, "Cole o token no app Ver no PC primeiro.");
        }
        if (path == null || !path.startsWith("/")) {
            return new SyncResult(false, 0, null, "Caminho inválido.");
        }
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
            JSONObject json = tryParseJson(response);
            if (code >= 200 && code < 300) {
                return new SyncResult(true, code, json, friendlySuccess(path, response));
            } else if (code == 401 || code == 403) {
                return new SyncResult(false, code, json, "Token recusado pela ponte. Confira o token no app.");
            } else {
                String err = json != null ? json.optString("error", "") : "";
                String detail = err.isEmpty() ? shortText(response) : shortText(err);
                return new SyncResult(false, code, json, "A ponte respondeu erro " + code + ". " + detail);
            }
        } catch (Exception e) {
            return new SyncResult(false, 0, null,
                    "Notebook dormindo ou sem resposta. Confira o Tailscale no celular.");
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private static JSONObject tryParseJson(String text) {
        if (text == null || text.trim().isEmpty()) return null;
        try {
            return new JSONObject(text);
        } catch (Exception ignored) {
            return null;
        }
    }

    private static String friendlySuccess(String path, String response) {
        if ("/estado".equals(path)) return "Conexão ok. Notebook alcançável pela rede privada.";
        if ("/clipboard".equals(path)) return "Texto trazido do notebook.";
        if (path != null && path.startsWith("/avisos")) return "Avisos verificados.";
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
            while ((read = reader.read(buffer)) != -1 && builder.length() < 32768) {
                builder.append(buffer, 0, Math.min(read, 32768 - builder.length()));
            }
        }
        return builder.toString();
    }

    private static String shortText(String text) {
        if (text == null) return "";
        String clean = text.replaceAll("\\s+", " ").trim();
        return clean.length() > 180 ? clean.substring(0, 180) : clean;
    }

    private static void deliverJson(JsonCallback callback, boolean ok, int code, JSONObject json, String message) {
        if (callback != null) {
            MAIN.post(() -> callback.onResult(ok, code, json, message));
        }
    }

    static void toast(Context context, String message) {
        MAIN.post(() -> Toast.makeText(context.getApplicationContext(), message, Toast.LENGTH_LONG).show());
    }
}
