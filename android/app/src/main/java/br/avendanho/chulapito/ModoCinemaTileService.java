package br.avendanho.chulapito;

public final class ModoCinemaTileService extends BaseCommandTileService {
    @Override protected String tileLabel() { return "Modo Cinema"; }
    @Override protected String tileSubtitle() { return "2º monitor"; }
    @Override protected int tileIconRes() { return R.drawable.ic_tile_cinema; }
    @Override protected String commandName() { return "modo_cinema"; }
    @Override protected String successToast() { return "Modo cinema ativado."; }
}
