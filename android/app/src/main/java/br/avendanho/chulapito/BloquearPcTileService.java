package br.avendanho.chulapito;

public final class BloquearPcTileService extends BaseCommandTileService {
    @Override protected String tileLabel() { return "Bloquear PC"; }
    @Override protected String tileSubtitle() { return "Tela do notebook"; }
    @Override protected int tileIconRes() { return R.drawable.ic_tile_lock; }
    @Override protected String commandName() { return "bloquear"; }
    @Override protected String successToast() { return "Notebook bloqueado."; }
    @Override protected boolean requiresConfirmation() { return true; }
    @Override protected String confirmTitle() { return "Bloquear o notebook?"; }
    @Override protected String confirmMessage() {
        return "A tela do notebook será bloqueada na hora e o brilho volta ao normal antes.";
    }
    @Override protected String confirmButtonText() { return "Bloquear agora"; }
}
