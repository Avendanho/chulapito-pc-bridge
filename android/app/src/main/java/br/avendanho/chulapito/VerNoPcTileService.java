package br.avendanho.chulapito;

import android.graphics.drawable.Icon;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

public final class VerNoPcTileService extends TileService {
    @Override
    public void onStartListening() {
        super.onStartListening();
        Tile tile = getQsTile();
        if (tile != null) {
            tile.setLabel("Ver no PC");
            tile.setContentDescription("Enviar o vídeo atual para o notebook");
            tile.setIcon(Icon.createWithResource(this, R.drawable.ic_tile_hat));
            tile.setState(Tile.STATE_INACTIVE);
            tile.updateTile();
        }
    }

    @Override
    public void onClick() {
        super.onClick();
        MediaFinder.sendCurrentToPc(this);
    }
}
