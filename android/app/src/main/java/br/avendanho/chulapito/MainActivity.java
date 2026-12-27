package br.avendanho.chulapito;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Bundle;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

public final class MainActivity extends Activity {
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
        int pad = dp(20);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(pad, pad, pad, pad);
        root.setBackgroundColor(Color.rgb(16, 20, 24));

        TextView title = text("Ver no PC", 32, Color.rgb(232, 199, 102), true);
        root.addView(title);
        root.addView(text("Manda o vídeo do celular para o notebook, no segundo monitor e em tela cheia.",
                17, Color.WHITE, false));
        root.addView(spacer(18));

        statusView = text("", 16, Color.rgb(190, 205, 220), false);
        root.addView(statusView);
        root.addView(spacer(18));

        root.addView(text("1. Token da ponte", 20, Color.WHITE, true));
        root.addView(text("Cole uma vez. Ele fica criptografado neste celular e só é enviado para o notebook pela rede privada Tailscale.",
                15, Color.rgb(190, 205, 220), false));
        tokenInput = new EditText(this);
        tokenInput.setHint("Cole o token aqui");
        tokenInput.setTextColor(Color.WHITE);
        tokenInput.setHintTextColor(Color.rgb(150, 160, 170));
        tokenInput.setSingleLine(true);
        tokenInput.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        tokenInput.setBackgroundColor(Color.rgb(28, 34, 42));
        tokenInput.setPadding(dp(14), dp(12), dp(14), dp(12));
        root.addView(tokenInput, matchWrap());
        root.addView(button("Salvar token", v -> saveToken()));
        root.addView(button("Testar conexão", v -> testConnection()));
        root.addView(button("Abrir painel do notebook", v -> openPanel()));
        root.addView(spacer(20));

        root.addView(text("2. Identificar o vídeo atual", 20, Color.WHITE, true));
        permissionView = text("", 15, Color.rgb(190, 205, 220), false);
        root.addView(permissionView);
        root.addView(text("O Android só deixa ler título, canal e posição do vídeo tocando se você permitir o acesso a notificações. O app Ver no PC não lê nem guarda suas notificações.",
                15, Color.rgb(190, 205, 220), false));
        root.addView(button("Permitir acesso a notificações", v -> openNotificationSettings()));
        root.addView(button("Enviar vídeo atual agora", v -> MediaFinder.sendCurrentToPc(this)));
        root.addView(spacer(20));

        root.addView(text("3. Botões nos controles rápidos e widget", 20, Color.WHITE, true));
        root.addView(text("Arraste de cima para baixo duas vezes, toque em editar e adicione os botões Ver no PC, Modo Cinema, Modo Jogo e Bloquear PC. Modo Jogo e Bloquear PC sempre pedem confirmação na tela antes de executar.",
                16, Color.rgb(230, 236, 242), false));
        root.addView(spacer(14));
        root.addView(text("Widget na tela inicial: segure em um espaço vazio da tela inicial, toque em Widgets, procure por Chulapito (4×2) e adicione para controlar modos, volume e pausa com um toque.",
                16, Color.rgb(230, 236, 242), false));
        root.addView(spacer(16));
        root.addView(text("Também funciona pelo Compartilhar: no YouTube, Prime Video ou Crunchyroll, toque em Compartilhar e escolha Ver no PC. Assim vai o link exato.",
                16, Color.rgb(230, 236, 242), false));
        root.addView(spacer(16));
        root.addView(text("Limite honesto: pelo botão dos controles rápidos, o celular manda título, canal e posição. Se o notebook não tiver o link exato, ele abre a busca para você escolher. Pelo Compartilhar, vai o link exato.",
                15, Color.rgb(190, 205, 220), false));

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.addView(root);
        return scroll;
    }

    private void refreshStatus() {
        if (statusView == null) return;
        boolean hasToken = TokenStore.hasToken(this);
        statusView.setText(hasToken
                ? "Token salvo neste celular. Host fixo: " + BridgeClient.HOST
                : "Falta salvar o token. Host fixo: " + BridgeClient.HOST);
        if (permissionView != null) {
            permissionView.setText(MediaFinder.hasNotificationAccess(this)
                    ? "Acesso a notificações: permitido."
                    : "Acesso a notificações: ainda não permitido.");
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

    private TextView text(String value, int sizeSp, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(sizeSp);
        view.setTextColor(color);
        view.setLineSpacing(0, 1.18f);
        if (bold) view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        LinearLayout.LayoutParams params = matchWrap();
        params.bottomMargin = dp(8);
        view.setLayoutParams(params);
        return view;
    }

    private Button button(String label, android.view.View.OnClickListener listener) {
        Button button = new Button(this);
        button.setText(label);
        button.setAllCaps(false);
        button.setTextSize(16);
        button.setTextColor(Color.rgb(16, 20, 24));
        button.setBackgroundColor(Color.rgb(232, 199, 102));
        button.setGravity(Gravity.CENTER);
        button.setMinHeight(dp(52));
        button.setOnClickListener(listener);
        LinearLayout.LayoutParams params = matchWrap();
        params.topMargin = dp(10);
        button.setLayoutParams(params);
        return button;
    }

    private android.view.View spacer(int heightDp) {
        android.view.View view = new android.view.View(this);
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
