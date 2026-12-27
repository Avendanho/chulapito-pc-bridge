package br.avendanho.chulapito;

import android.app.PendingIntent;
import android.content.Intent;
import android.graphics.drawable.Icon;
import android.os.Build;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

/** Botão nos controles rápidos que abre um diálogo leve em foco para transferir texto (Celular ↔ PC). */
public final class TransferirCopiaTileService extends TileService {
    private static final int REQ_CLIPBOARD_TILE = 401;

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
        tile.setLabel("Transferir cópia");
        tile.setContentDescription("Transferir área de transferência entre celular e notebook");
        tile.setIcon(Icon.createWithResource(this, R.drawable.ic_tile_clipboard));
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            tile.setSubtitle("Celular ↔ PC");
        }
        tile.setState(Tile.STATE_INACTIVE);
        tile.updateTile();
    }

    @Override
    public void onClick() {
        super.onClick();
        Runnable action = this::openTransferDialog;
        if (isLocked()) {
            unlockAndRun(action);
        } else {
            action.run();
        }
    }

    private void openTransferDialog() {
        Intent intent = new Intent(this, ClipboardTransferActivity.class);
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        if (Build.VERSION.SDK_INT >= 34) {
            PendingIntent pendingIntent = PendingIntent.getActivity(
                    this,
                    REQ_CLIPBOARD_TILE,
                    intent,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            startActivityAndCollapse(pendingIntent);
        } else {
            startActivityLegacy(intent);
        }
    }

    @SuppressWarnings("deprecation")
    private void startActivityLegacy(Intent intent) {
        startActivityAndCollapse(intent);
    }
}
