package br.avendanho.chulapito;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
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

/** App Android enxuto (v1.5): token, widget 4×2 e 5 botões na cortina rápida. Tudo mais vive no painel web. */
public final class MainActivity extends Activity {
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

    private ScrollView buildUi() {
        int pad = dp(16);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(pad, dp(20), pad, dp(28));
        root.setBackgroundColor(BG_PAGE);

        root.addView(text("Ver no PC", 30, ACCENT_GOLD, true));
        root.addView(text("Companheiro enxuto: chave privada, widget e botões da cortina rápida.",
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
        tokenCard.addView(secondaryButton("Abrir painel completo", v -> openPanel()));
        root.addView(tokenCard, cardParams());

        // 2. Identificar o vídeo atual (para o botão Ver no PC)
        LinearLayout mediaCard = card();
        mediaCard.addView(text("2. Botão Ver no PC", 18, TEXT_MAIN, true));
        permissionView = text("", 14, TEXT_MAIN, false);
        mediaCard.addView(permissionView);
        mediaCard.addView(text("O Android só deixa ler título, canal e posição do vídeo tocando se você permitir o acesso a notificações. O app não lê nem guarda suas notificações pessoais.",
                14, TEXT_MUTED, false));
        mediaCard.addView(secondaryButton("Permitir acesso a notificações", v -> openNotificationSettings()));
        mediaCard.addView(primaryButton("Enviar vídeo atual agora", v -> MediaFinder.sendCurrentToPc(this)));
        root.addView(mediaCard, cardParams());

        // 3. Widget e botões da cortina rápida
        LinearLayout extrasCard = card();
        extrasCard.addView(text("3. Widget e cortina rápida", 18, TEXT_MAIN, true));
        extrasCard.addView(text("Cortina rápida (5 botões): Ver no PC, Modo Cinema, Modo Jogo (confirma antes), Bloquear PC (confirma antes) e Transferir cópia (Celular ↔ PC).",
                14, TEXT_MUTED, false));
        extrasCard.addView(text("Widget 4×2 na tela inicial: Cinema, Jogo (duplo toque em 5s para confirmar), Estudo, volume (−, Mudo, +) e Pausar.",
                14, TEXT_MUTED, false));
        extrasCard.addView(text("Compartilhar → Ver no PC: links de YouTube, Prime Video e Crunchyroll abrem no 2º monitor em tela cheia.",
                14, TEXT_MUTED, false));
        extrasCard.addView(text("Saúde, presença, modo convidado, downloads, capturas, tela viva e foco vivem todos no painel web.",
                13, ACCENT_GOLD, false));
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
