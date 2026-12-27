package br.avendanho.chulapito;

import android.Manifest;
import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONObject;

import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private static final int REQ_POST_NOTIFICATIONS = 301;
    private static final int MAX_CLIPBOARD_CHARS = 2000;

    // Paleta Direção B ("Console Tátil")
    private static final int BG_PAGE = Color.rgb(18, 19, 21);       // #121315
    private static final int BG_CARD = Color.rgb(28, 30, 34);       // #1C1E22
    private static final int BG_INPUT = Color.rgb(20, 22, 25);      // #141619
    private static final int BORDER_CARD = Color.rgb(46, 50, 56);   // #2E3238
    private static final int ACCENT_GOLD = Color.rgb(226, 183, 75); // #E2B74B
    private static final int TEXT_MAIN = Color.rgb(242, 244, 247);  // #F2F4F7
    private static final int TEXT_MUTED = Color.rgb(164, 172, 184); // #A4ACB8

    private TextView statusView;
    private TextView permissionView;
    private TextView clipStatusView;
    private TextView alertsStatusView;
    private Button alertsToggleBtn;
    private EditText tokenInput;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(buildUi());
        refreshStatus();
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshStatus();
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_POST_NOTIFICATIONS) {
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            if (granted) {
                AlertsNotifier.setEnabled(this, true);
                BridgeClient.toast(this, "Avisos do notebook ativados.");
            } else {
                AlertsNotifier.setEnabled(this, false);
                BridgeClient.toast(this, "Permissão de notificações negada. Avisos continuam desligados.");
            }
            refreshStatus();
        }
    }

    private ScrollView buildUi() {
        int pad = dp(16);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(pad, dp(20), pad, dp(28));
        root.setBackgroundColor(BG_PAGE);

        root.addView(text("Ver no PC", 30, ACCENT_GOLD, true));
        root.addView(text("Controle privado do notebook: vídeos, área de transferência, downloads e avisos.",
                15, TEXT_MUTED, false));
        root.addView(spacer(10));

        statusView = text("", 14, TEXT_MAIN, false);
        LinearLayout statusCard = card();
        statusCard.addView(statusView);
        root.addView(statusCard, cardParams());

        // 1. Token
        LinearLayout tokenCard = card();
        tokenCard.addView(text("1. Token da ponte", 18, TEXT_MAIN, true));
        tokenCard.addView(text("Cole uma vez. Fica criptografado neste celular e só sai pela rede privada Tailscale.",
                14, TEXT_MUTED, false));
        tokenInput = new EditText(this);
        tokenInput.setHint("Cole o token aqui");
        tokenInput.setTextColor(TEXT_MAIN);
        tokenInput.setHintTextColor(Color.rgb(120, 128, 138));
        tokenInput.setSingleLine(true);
        tokenInput.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        tokenInput.setBackground(rounded(BG_INPUT, BORDER_CARD, 10));
        tokenInput.setPadding(dp(12), dp(12), dp(12), dp(12));
        tokenCard.addView(tokenInput, matchWrap());
        tokenCard.addView(primaryButton("Salvar token", v -> saveToken()));
        tokenCard.addView(secondaryButton("Testar conexão", v -> testConnection()));
        tokenCard.addView(secondaryButton("Abrir painel do notebook", v -> openPanel()));
        root.addView(tokenCard, cardParams());

        // 2. Área de transferência 2 sentidos
        LinearLayout clipCard = card();
        clipCard.addView(text("2. Área de transferência (2 sentidos)", 18, TEXT_MAIN, true));
        clipCard.addView(text("Copie texto puro até 2.000 caracteres entre celular e notebook. Nada é executado automaticamente nem salvo no histórico.",
                14, TEXT_MUTED, false));
        clipStatusView = text("Pronto para transferir.", 13, ACCENT_GOLD, false);
        clipCard.addView(clipStatusView);
        LinearLayout clipRow = new LinearLayout(this);
        clipRow.setOrientation(LinearLayout.HORIZONTAL);
        Button sendClip = primaryButton("Celular → PC", v -> sendClipboardToPc());
        Button pullClip = secondaryButton("PC → Celular", v -> pullClipboardFromPc());
        LinearLayout.LayoutParams halfLeft = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        halfLeft.rightMargin = dp(6);
        halfLeft.topMargin = dp(8);
        LinearLayout.LayoutParams halfRight = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        halfRight.leftMargin = dp(6);
        halfRight.topMargin = dp(8);
        clipRow.addView(sendClip, halfLeft);
        clipRow.addView(pullClip, halfRight);
        clipCard.addView(clipRow, matchWrap());
        root.addView(clipCard, cardParams());

        // 3. Avisos do notebook no celular
        LinearLayout alertsCard = card();
        alertsCard.addView(text("3. Avisos do notebook no celular", 18, TEXT_MAIN, true));
        alertsStatusView = text("", 14, TEXT_MAIN, false);
        alertsCard.addView(alertsStatusView);
        alertsCard.addView(text("Desligado por padrão. Quando ativo, consulta a ponte em segundo plano pelo JobScheduler (intervalo mínimo de 15 min no Android) e mostra avisos escolhidos sem conteúdo pessoal.",
                13, TEXT_MUTED, false));
        alertsToggleBtn = primaryButton("Ativar avisos neste celular", v -> toggleAlertsMirror());
        alertsCard.addView(alertsToggleBtn);
        alertsCard.addView(secondaryButton("Verificar avisos agora", v -> checkAlertsNow()));
        root.addView(alertsCard, cardParams());

        // 4. Identificar o vídeo atual
        LinearLayout mediaCard = card();
        mediaCard.addView(text("4. Identificar o vídeo atual", 18, TEXT_MAIN, true));
        permissionView = text("", 14, TEXT_MAIN, false);
        mediaCard.addView(permissionView);
        mediaCard.addView(text("O Android só deixa ler título, canal e posição do vídeo tocando se você permitir o acesso a notificações. O app não lê nem guarda suas notificações pessoais.",
                14, TEXT_MUTED, false));
        mediaCard.addView(secondaryButton("Permitir acesso a notificações", v -> openNotificationSettings()));
        mediaCard.addView(primaryButton("Enviar vídeo atual agora", v -> MediaFinder.sendCurrentToPc(this)));
        root.addView(mediaCard, cardParams());

        // 5. Controles rápidos, widget e compartilhar
        LinearLayout extrasCard = card();
        extrasCard.addView(text("5. Controles rápidos, widget e Compartilhar", 18, TEXT_MAIN, true));
        extrasCard.addView(text("Controles rápidos: adicione Ver no PC, Modo Cinema, Modo Jogo (pede confirmação) e Bloquear PC (pede confirmação).",
                14, TEXT_MAIN, false));
        extrasCard.addView(text("Widget 4×2 na tela inicial: modos, volume e pausa com um toque (duplo toque em 5s para confirmar Modo Jogo).",
                14, TEXT_MAIN, false));
        extrasCard.addView(text("Compartilhar → Ver no PC: links de YouTube, Prime Video e Crunchyroll abrem no 2º monitor; outros links https:// vão para o gerenciador de downloads seguro (bloqueia executáveis por padrão).",
                14, TEXT_MUTED, false));
        root.addView(extrasCard, cardParams());

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(BG_PAGE);
        scroll.addView(root);
        return scroll;
    }

    private void refreshStatus() {
        if (statusView == null) return;
        boolean hasToken = TokenStore.hasToken(this);
        statusView.setText(hasToken
                ? "Token criptografado salvo · Host: " + BridgeClient.HOST
                : "Falta salvar o token · Host: " + BridgeClient.HOST);
        if (permissionView != null) {
            permissionView.setText(MediaFinder.hasNotificationAccess(this)
                    ? "Acesso a notificações de mídia: permitido."
                    : "Acesso a notificações de mídia: não permitido.");
        }
        if (alertsStatusView != null && alertsToggleBtn != null) {
            boolean enabled = AlertsNotifier.isEnabled(this);
            alertsStatusView.setText(enabled
                    ? "Espelho de avisos: ativo (verifica a cada 15 min aprox.)."
                    : "Espelho de avisos: desligado.");
            alertsToggleBtn.setText(enabled ? "Desligar avisos neste celular" : "Ativar avisos neste celular");
        }
    }

    private void saveToken() {
        String token = tokenInput.getText().toString().trim();
        if (token.isEmpty()) {
            BridgeClient.toast(this, "Cole o token antes de salvar.");
            return;
        }
        try {
            TokenStore.saveToken(this, token);
            tokenInput.setText("");
            refreshStatus();
            BridgeClient.toast(this, "Token salvo e criptografado neste celular.");
        } catch (Exception e) {
            BridgeClient.toast(this, "Não consegui salvar o token neste celular.");
        }
    }

    private void testConnection() {
        statusView.setText("Testando conexão com o notebook...");
        BridgeClient.testConnection(this, (ok, message) -> {
            statusView.setText(message);
            BridgeClient.toast(this, message);
        });
    }

    private void sendClipboardToPc() {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm == null || !cm.hasPrimaryClip() || cm.getPrimaryClip() == null || cm.getPrimaryClip().getItemCount() == 0) {
            clipStatusView.setText("Área de transferência do celular está vazia.");
            return;
        }
        CharSequence cs = cm.getPrimaryClip().getItemAt(0).coerceToText(this);
        String value = cs == null ? "" : cs.toString();
        if (value.isEmpty()) {
            clipStatusView.setText("Nenhum texto encontrado na área de transferência.");
            return;
        }
        if (value.length() > MAX_CLIPBOARD_CHARS) {
            clipStatusView.setText("Texto passa de 2.000 caracteres (" + value.length() + "). Encurte antes de enviar.");
            return;
        }
        clipStatusView.setText("Enviando " + value.length() + " caracteres...");
        try {
            JSONObject payload = new JSONObject();
            payload.put("command", "enviar_texto");
            payload.put("texto", value);
            payload.put("colar", false);
            BridgeClient.postCommand(this, payload, (ok, message) -> {
                String msg = ok ? "Copiado para o notebook (" + value.length() + " car.)." : message;
                clipStatusView.setText(msg);
                BridgeClient.toast(this, msg);
            });
        } catch (Exception e) {
            clipStatusView.setText("Não consegui preparar o texto.");
        }
    }

    private void pullClipboardFromPc() {
        clipStatusView.setText("Trazendo texto do notebook...");
        BridgeClient.getJson(this, "/clipboard", (ok, code, json, message) -> {
            if (!ok || json == null) {
                clipStatusView.setText(message);
                BridgeClient.toast(this, message);
                return;
            }
            if (!json.optBoolean("has_text", false)) {
                clipStatusView.setText("A área de transferência do notebook está vazia ou sem texto.");
                return;
            }
            String texto = json.optString("texto", "");
            ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            if (cm != null) {
                cm.setPrimaryClip(ClipData.newPlainText("Chulapito", texto));
            }
            String preview = texto.replaceAll("\\s+", " ").trim();
            if (preview.length() > 70) preview = preview.substring(0, 70) + "…";
            String msg = "Copiado para este celular (" + texto.length() + " car.): " + preview;
            clipStatusView.setText(msg);
            BridgeClient.toast(this, "Texto copiado do notebook (" + texto.length() + " car.).");
        });
    }

    private void toggleAlertsMirror() {
        if (AlertsNotifier.isEnabled(this)) {
            AlertsNotifier.setEnabled(this, false);
            refreshStatus();
            BridgeClient.toast(this, "Avisos do notebook desligados neste celular.");
            return;
        }
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_POST_NOTIFICATIONS);
            return;
        }
        AlertsNotifier.setEnabled(this, true);
        refreshStatus();
        BridgeClient.toast(this, "Avisos ativados. Sincronização automática a cada ~15 min.");
        checkAlertsNow();
    }

    private void checkAlertsNow() {
        alertsStatusView.setText("Verificando avisos...");
        Context app = getApplicationContext();
        Executors.newSingleThreadExecutor().execute(() -> {
            String summary = AlertsNotifier.syncNowBlocking(app, true);
            runOnUiThread(() -> {
                alertsStatusView.setText(summary);
                BridgeClient.toast(app, summary);
            });
        });
    }

    private void openPanel() {
        Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse(BridgeClient.BASE_URL + "/painel"));
        startActivity(intent);
    }

    private void openNotificationSettings() {
        Intent intent = new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS);
        startActivity(intent);
    }

    private LinearLayout card() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        int p = dp(16);
        box.setPadding(p, p, p, p);
        box.setBackground(rounded(BG_CARD, BORDER_CARD, 14));
        return box;
    }

    private LinearLayout.LayoutParams cardParams() {
        LinearLayout.LayoutParams p = matchWrap();
        p.topMargin = dp(14);
        return p;
    }

    private GradientDrawable rounded(int fillColor, int strokeColor, int radiusDp) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(fillColor);
        d.setCornerRadius(dp(radiusDp));
        d.setStroke(dp(1), strokeColor);
        return d;
    }

    private TextView text(String value, int sizeSp, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(sizeSp);
        view.setTextColor(color);
        view.setLineSpacing(0, 1.2f);
        if (bold) view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        LinearLayout.LayoutParams params = matchWrap();
        params.bottomMargin = dp(6);
        view.setLayoutParams(params);
        return view;
    }

    private Button primaryButton(String label, View.OnClickListener listener) {
        Button button = new Button(this);
        button.setText(label);
        button.setAllCaps(false);
        button.setTextSize(15);
        button.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        button.setTextColor(Color.rgb(18, 19, 21));
        button.setBackground(rounded(ACCENT_GOLD, ACCENT_GOLD, 10));
        button.setGravity(Gravity.CENTER);
        button.setMinHeight(dp(50));
        button.setOnClickListener(listener);
        LinearLayout.LayoutParams params = matchWrap();
        params.topMargin = dp(10);
        button.setLayoutParams(params);
        return button;
    }

    private Button secondaryButton(String label, View.OnClickListener listener) {
        Button button = new Button(this);
        button.setText(label);
        button.setAllCaps(false);
        button.setTextSize(15);
        button.setTextColor(TEXT_MAIN);
        button.setBackground(rounded(BG_INPUT, BORDER_CARD, 10));
        button.setGravity(Gravity.CENTER);
        button.setMinHeight(dp(50));
        button.setOnClickListener(listener);
        LinearLayout.LayoutParams params = matchWrap();
        params.topMargin = dp(10);
        button.setLayoutParams(params);
        return button;
    }

    private View spacer(int heightDp) {
        View view = new View(this);
        view.setLayoutParams(new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(heightDp)));
        return view;
    }

    private LinearLayout.LayoutParams matchWrap() {
        return new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
