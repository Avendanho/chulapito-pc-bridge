package br.avendanho.chulapito;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.os.Bundle;

import org.json.JSONObject;

/** Diálogo translúcido em foco para ler/enviar texto puro (<= 2.000 car.) via cortina rápida no Android 14+. */
public final class ClipboardTransferActivity extends Activity {
    private static final int MAX_CLIPBOARD_CHARS = 2000;
    private boolean actionStarted = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (!TokenStore.hasToken(this)) {
            BridgeClient.toast(this, "Cole o token no app Ver no PC primeiro.");
            finish();
            return;
        }
        showChooser();
    }

    private void showChooser() {
        if (isFinishing() || isDestroyed()) {
            return;
        }
        AlertDialog dialog = new AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
                .setTitle("Transferir cópia")
                .setMessage("Escolha o sentido para transferir texto puro (até 2.000 caracteres). Nada é executado automaticamente.")
                .setPositiveButton("Celular → PC", (d, w) -> {
                    actionStarted = true;
                    sendClipboardToPc();
                })
                .setNeutralButton("PC → Celular", (d, w) -> {
                    actionStarted = true;
                    pullClipboardFromPc();
                })
                .setNegativeButton("Fechar", (d, w) -> finish())
                .setOnDismissListener(d -> {
                    if (!actionStarted && !isFinishing()) {
                        finish();
                    }
                })
                .setOnCancelListener(d -> finish())
                .create();
        dialog.show();
    }

    private void sendClipboardToPc() {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm == null || !cm.hasPrimaryClip() || cm.getPrimaryClip() == null
                || cm.getPrimaryClip().getItemCount() == 0) {
            BridgeClient.toast(this, "Área de transferência do celular está vazia.");
            finish();
            return;
        }
        CharSequence cs = cm.getPrimaryClip().getItemAt(0).coerceToText(this);
        String value = cs == null ? "" : cs.toString();
        if (value.isEmpty()) {
            BridgeClient.toast(this, "Nenhum texto encontrado na área de transferência.");
            finish();
            return;
        }
        if (value.length() > MAX_CLIPBOARD_CHARS) {
            BridgeClient.toast(this, "Texto passa de 2.000 caracteres (" + value.length() + "). Encurte antes de enviar.");
            finish();
            return;
        }
        try {
            JSONObject payload = new JSONObject();
            payload.put("command", "enviar_texto");
            payload.put("texto", value);
            payload.put("colar", false);
            BridgeClient.postCommandFast(this, payload, (ok, message) -> {
                String msg = ok ? "Copiado para o notebook (" + value.length() + " car.)." : message;
                BridgeClient.toast(getApplicationContext(), msg);
                finish();
            });
        } catch (Exception e) {
            BridgeClient.toast(this, "Não consegui preparar o texto.");
            finish();
        }
    }

    private void pullClipboardFromPc() {
        Context app = getApplicationContext();
        BridgeClient.getJson(app, "/clipboard", (ok, code, json, message) -> {
            if (!ok || json == null) {
                BridgeClient.toast(app, message);
                finish();
                return;
            }
            if (!json.optBoolean("has_text", false)) {
                BridgeClient.toast(app, "A área de transferência do notebook está vazia.");
                finish();
                return;
            }
            String texto = json.optString("texto", "");
            if (texto.length() > MAX_CLIPBOARD_CHARS) {
                BridgeClient.toast(app, "Texto do notebook passa de 2.000 caracteres.");
                finish();
                return;
            }
            ClipboardManager cm = (ClipboardManager) app.getSystemService(Context.CLIPBOARD_SERVICE);
            if (cm != null) {
                cm.setPrimaryClip(ClipData.newPlainText("Chulapito", texto));
            }
            BridgeClient.toast(app, "Texto copiado do notebook (" + texto.length() + " car.).");
            finish();
        });
    }
}
