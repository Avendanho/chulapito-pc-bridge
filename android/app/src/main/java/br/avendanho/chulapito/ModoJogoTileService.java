package br.avendanho.chulapito;

public final class ModoJogoTileService extends BaseCommandTileService {
    @Override protected String tileLabel() { return "Modo Jogo"; }
    @Override protected String tileSubtitle() { return "Discord e Steam"; }
    @Override protected int tileIconRes() { return R.drawable.ic_tile_game; }
    @Override protected String commandName() { return "modo_jogo"; }
    @Override protected String successToast() { return "Modo jogo ativado."; }
    @Override protected boolean requiresConfirmation() { return true; }
    @Override protected String confirmTitle() { return "Ativar Modo Jogo?"; }
    @Override protected String confirmMessage() {
        return "Fecha Chrome, VS Code, Teams e Office educadamente e abre Discord, Steam, Spotify e NitroSense.";
    }
    @Override protected String confirmButtonText() { return "Ativar agora"; }
}
