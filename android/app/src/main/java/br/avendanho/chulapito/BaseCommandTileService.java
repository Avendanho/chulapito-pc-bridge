package br.avendanho.chulapito;

import android.app.AlertDialog;
import android.content.Context;
import android.graphics.drawable.Icon;
import android.os.Build;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

import org.json.JSONObject;

/** Base compartilhada para blocos nos controles rápidos com verificação de bloqueio e confirmação. */
abstract class BaseCommandTileService extends TileService {
    protected abstract String tileLabel();
    protected abstract String tileSubtitle();
    protected abstract int tileIconRes();
    protected abstract String commandName();
    protected abstract String successToast();

    protected boolean requiresConfirmation() {
        return false;
    }

    protected String confirmTitle() {
        return "";
    }

    protected String confirmMessage() {
        return "";
    }

    protected String confirmButtonText() {
        return "Confirmar";
    }

    @Override
    public void onTileAdded() {
        super.onTileAdded();
        refreshTile();
    }

    @Override
    public void onStartListening() {
        super.onStartListening();
        refreshTile();
    }

    private void refreshTile() {
        Tile tile = getQsTile();
        if (tile == null) return;
        tile.setLabel(tileLabel());
        tile.setContentDescription(tileLabel());
        tile.setIcon(Icon.createWithResource(this, tileIconRes()));
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            tile.setSubtitle(tileSubtitle());
        }
        tile.setState(Tile.STATE_INACTIVE);
        tile.updateTile();
    }

    @Override
    public void onClick() {
        super.onClick();
        Runnable action = this::handleUnlockedClick;
        if (isLocked()) {
            unlockAndRun(action);
        } else {
            action.run();
        }
    }

    private void handleUnlockedClick() {
        if (!TokenStore.hasToken(getApplicationContext())) {
            BridgeClient.toast(getApplicationContext(), "Cole o token no app Ver no PC primeiro.");
            return;
        }
        if (requiresConfirmation()) {
            showConfirmDialog();
        } else {
            dispatchCommand();
        }
    }

    private void showConfirmDialog() {
        AlertDialog dialog = new AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
                .setTitle(confirmTitle())
                .setMessage(confirmMessage())
                .setNegativeButton("Cancelar", null)
                .setPositiveButton(confirmButtonText(), (d, w) -> dispatchCommand())
                .create();
        showDialog(dialog);
    }

    private void dispatchCommand() {
        Context app = getApplicationContext();
        try {
            JSONObject payload = new JSONObject();
            payload.put("command", commandName());
            BridgeClient.postCommandFast(app, payload, (ok, message) -> {
                if (ok) {
                    BridgeClient.toast(app, successToast());
                } else {
                    BridgeClient.toast(app, message);
                }
            });
        } catch (Exception e) {
            BridgeClient.toast(app, "Não consegui enviar o comando agora.");
        }
    }
}
