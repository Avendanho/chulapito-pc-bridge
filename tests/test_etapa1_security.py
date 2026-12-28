"""Testes de seguranca e contrato da Etapa 1: voz em lista fechada, widget e tiles Android."""

import json
import pathlib
import re
import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"


class Etapa1SecurityTests(unittest.TestCase):
    def test_voice_parser_contract_and_security(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node nao disponivel neste ambiente")

        html = (REPO_ROOT / "web" / "painel.html").read_text(encoding="utf-8")
        m = re.search(
            r"(function parseVoiceCommand\(rawText\) \{.*?\n      \})\n      window\.__chulapitoParseVoice",
            html,
            re.DOTALL,
        )
        self.assertIsNotNone(m, "Funcao parseVoiceCommand nao encontrada em web/painel.html")
        parser_js = "const VOICE_MAX_CHARS = 160;\n" + m.group(1)

        cfg = json.loads((REPO_ROOT / "config.example.json").read_text(encoding="utf-8"))
        allowlist = sorted(cfg["commands"].keys())

        harness = r"""
const assert = require("assert");
""" + parser_js + r"""
const ALLOWLIST = new Set(""" + json.dumps(allowlist) + r""");
const FORBIDDEN = new Set([
  "fechar_janela", "enviar_texto", "digitar_texto", "enviar_link",
  "abrir_prime_video", "historico_limpar", "backup_criar",
  "rotina_salvar", "rotina_alternar", "rotina_excluir", "avisos_configurar",
  "tela_viva_configurar", "tela_viva_item_salvar", "tela_viva_item_excluir",
  "jogo_perfil_salvar", "jogo_perfil_excluir", "convidado_criar",
  "audio_contexto_configurar", "audio_eq_restaurar"
]);

const expectMatch = [
  ["aumentar volume", "volume_mais", false],
  ["abaixar volume", "volume_menos", false],
  ["mutar", "volume_mudo", false],
  ["volume 0", "volume_definir", false, 0],
  ["colocar volume em 40%", "volume_definir", false, 40],
  ["volume 100", "volume_definir", false, 100],
  ["pausar", "midia_play_pause", false],
  ["play", "midia_play_pause", false],
  ["proxima musica", "midia_proxima", false],
  ["faixa anterior", "midia_anterior", false],
  ["tela cheia", "tela_cheia_alternar", false],
  ["pular abertura", "pular_abertura", false],
  ["abrir youtube", "abrir_youtube", false],
  ["abrir prime video", "abrir_prime_video_app", false],
  ["abrir crunchyroll", "abrir_crunchyroll", false],
  ["modo cinema", "modo_cinema", false],
  ["modo cinema crunchyroll", "modo_cinema", false],
  ["sair do modo cinema", "sair_modo_cinema", false],
  ["modo estudo", "modo_estudo", false],
  ["brilho minimo", "brilho_minimo", false],
  ["restaurar brilho", "brilho_restaurar", false],
  ["desfazer ultimo modo", "desfazer_ultimo_modo", false],
  ["status", "status", false],
  ["modo jogo", "modo_jogo", true],
  ["bloquear pc", "bloquear", true],
  ["desligar notebook", "desligar", true],
  ["reiniciar notebook", "reiniciar", true],
  ["dormir em 30 minutos", "modo_dormir", true],
  ["modo dormir desligar em 45 minutos", "modo_dormir", true],
  ["sair da call", "discord_sair_call", true],
  ["modo foco", "modo_foco_iniciar", true],
  ["modo foco 45 minutos", "modo_foco_iniciar", true],
  ["pausar foco", "modo_foco_pausar", false],
  ["retomar foco", "modo_foco_retomar", false],
  ["encerrar foco", "modo_foco_encerrar", false],
  ["ligar tela viva", "tela_viva_ligar", false],
  ["desligar tela viva", "tela_viva_desligar", false],
  ["saude do notebook", "saude_verificar", false],
  ["desligar presenca", "presenca_configurar", false],
  ["ligar presenca", "presenca_configurar", true],
  ["revogar convidado", "convidado_revogar", false],
  ["encerrar acessos de convidado", "convidado_revogar", false],
  ["mutar microfone", "microfone_mudo", false],
  ["abrir microfone", "microfone_mudo", false],
  ["perfil grave forte", "audio_perfil_eq", false],
  ["eq pagode ao vivo", "audio_perfil_eq", false],
  ["saida fone", "audio_saida_definir", false],
  ["volume spotify 35", "audio_app_volume", false],
  ["volume do discord 80", "audio_app_volume", false],
];

for (const [text, expectedCmd, expectedConfirm, expectedVol] of expectMatch) {
  const res = parseVoiceCommand(text);
  assert(res !== null, "Esperava match para: " + text);
  assert.strictEqual(res.command, expectedCmd, "Comando incorreto para: " + text);
  assert.strictEqual(Boolean(res.requiresConfirm), expectedConfirm, "requiresConfirm incorreto para: " + text);
  assert(ALLOWLIST.has(res.command), "Comando fora da allowlist: " + res.command);
  assert(!FORBIDDEN.has(res.command), "Comando proibido mapeado na voz: " + res.command);
  if (expectedVol !== undefined) {
    assert.strictEqual(res.extra.volume, expectedVol, "Volume incorreto para: " + text);
  }
}

const expectReject = [
  "",
  "volume 500",
  "volume -10",
  "volume 101",
  "volume 50.5",
  "modo dormir 999 minutos",
  "modo dormir 0 minutos",
  "apagar tudo && calc.exe",
  "fechar chrome",
  "fechar janela",
  "encerrar chrome",
  "modo foco 4 minutos",
  "modo foco 181 minutos",
  "criar convidado",
  "eq ../peace.txt",
  "volume spotify 101",
  "ligar som por contexto",
  "restaurar equalizador",
  "digitar minha senha",
  "abrir https://evil.example.com",
  "<img src=x onerror=alert(1)> desligar",
  "a".repeat(5000),
];
for (const bad of expectReject) {
  const res = parseVoiceCommand(bad);
  assert.strictEqual(res, null, "Esperava rejeicao para: " + bad.slice(0, 60));
}
console.log("VOICE_CONTRACT_OK:" + expectMatch.length + ":" + expectReject.length);
"""
        proc = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, f"Falha no harness JS:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}")
        self.assertIn("VOICE_CONTRACT_OK:", proc.stdout)

    def test_android_manifest_xml_and_security_invariants(self):
        android_main = REPO_ROOT / "android" / "app" / "src" / "main"
        manifest_path = android_main / "AndroidManifest.xml"
        tree = ET.parse(manifest_path)
        root = tree.getroot()

        # Todos os XMLs de res/ devem ser validos
        res_dir = android_main / "res"
        for xml_file in res_dir.rglob("*.xml"):
            ET.parse(xml_file)

        # RemoteViews proibe <View> generico
        widget_layout = ET.parse(res_dir / "layout" / "widget_chulapito.xml").getroot()
        tags = {elem.tag for elem in widget_layout.iter()}
        self.assertNotIn("View", tags, "RemoteViews nao suporta <View>")
        self.assertNotIn("ConstraintLayout", tags)

        app = root.find("application")
        self.assertIsNotNone(app)
        self.assertEqual(app.attrib.get(ANDROID_NS + "allowBackup"), "false")
        self.assertEqual(app.attrib.get(ANDROID_NS + "usesCleartextTraffic"), "false")

        # Contrato enxuto do APK Android v1.5: apenas INTERNET e ACCESS_NETWORK_STATE
        perms = {p.attrib.get(ANDROID_NS + "name") for p in root.findall("uses-permission")}
        self.assertEqual(
            perms,
            {"android.permission.INTERNET", "android.permission.ACCESS_NETWORK_STATE"},
            f"APK enxuto deve pedir somente INTERNET e ACCESS_NETWORK_STATE, encontrou: {perms}",
        )
        self.assertNotIn("android.permission.POST_NOTIFICATIONS", perms)
        self.assertNotIn("android.permission.RECEIVE_BOOT_COMPLETED", perms)

        activities = {a.attrib.get(ANDROID_NS + "name"): a for a in app.findall("activity")}
        self.assertIn(".ClipboardTransferActivity", activities)
        clip_act = activities[".ClipboardTransferActivity"]
        self.assertEqual(clip_act.attrib.get(ANDROID_NS + "exported"), "false")
        self.assertEqual(clip_act.attrib.get(ANDROID_NS + "excludeFromRecents"), "true")
        self.assertEqual(clip_act.attrib.get(ANDROID_NS + "noHistory"), "true")

        services = {s.attrib.get(ANDROID_NS + "name"): s for s in app.findall("service")}
        self.assertNotIn(".AlertsSyncJobService", services)
        for tile_name in (
            ".VerNoPcTileService",
            ".ModoCinemaTileService",
            ".ModoJogoTileService",
            ".BloquearPcTileService",
            ".TransferirCopiaTileService",
        ):
            self.assertIn(tile_name, services, f"Tile ausente no manifest: {tile_name}")
            s = services[tile_name]
            self.assertEqual(s.attrib.get(ANDROID_NS + "exported"), "true")
            self.assertEqual(s.attrib.get(ANDROID_NS + "permission"), "android.permission.BIND_QUICK_SETTINGS_TILE")
            metas = {m.attrib.get(ANDROID_NS + "name"): m.attrib.get(ANDROID_NS + "value") for m in s.findall("meta-data")}
            self.assertEqual(metas.get("android.service.quicksettings.ACTIVE_TILE"), "true")

        receivers = {r.attrib.get(ANDROID_NS + "name"): r for r in app.findall("receiver")}
        self.assertIn(".ChulapitoWidgetProvider", receivers)
        wp = receivers[".ChulapitoWidgetProvider"]
        self.assertEqual(wp.attrib.get(ANDROID_NS + "exported"), "true")
        wp_actions = [a.attrib.get(ANDROID_NS + "name") for a in wp.findall(".//action")]
        self.assertEqual(wp_actions, ["android.appwidget.action.APPWIDGET_UPDATE"])

        self.assertIn(".WidgetActionReceiver", receivers)
        wr = receivers[".WidgetActionReceiver"]
        self.assertEqual(wr.attrib.get(ANDROID_NS + "exported"), "false")

        # Checagens estaticas nos arquivos Java
        java_dir = android_main / "java" / "br" / "avendanho" / "chulapito"
        cfg = json.loads((REPO_ROOT / "config.example.json").read_text(encoding="utf-8"))
        allowlist = set(cfg["commands"].keys())

        bc_src = (java_dir / "BridgeClient.java").read_text(encoding="utf-8")
        self.assertIn('static final String HOST = "seu-pc.sua-rede.ts.net";', bc_src)

        # Garantir remocao de arquivos/funcoes fora do APK enxuto
        self.assertFalse((java_dir / "AlertsNotifier.java").exists())
        self.assertFalse((java_dir / "AlertsSyncJobService.java").exists())
        share_src = (java_dir / "ShareActivity.java").read_text(encoding="utf-8")
        self.assertNotIn("download_iniciar", share_src)
        self.assertNotIn("confirmar_bloqueado", share_src)

        for java_file in java_dir.glob("*.java"):
            src = java_file.read_text(encoding="utf-8")
            self.assertNotIn("putExtra(\"token", src)
            self.assertNotIn("AlertsNotifier", src)
            self.assertNotIn("AlertsSyncJobService", src)
            if "PendingIntent.get" in src:
                self.assertIn("FLAG_IMMUTABLE", src, f"{java_file.name} usa PendingIntent sem FLAG_IMMUTABLE")

        base_tile_src = (java_dir / "BaseCommandTileService.java").read_text(encoding="utf-8")
        self.assertIn("unlockAndRun(", base_tile_src)
        self.assertIn("showDialog(", base_tile_src)

        for confirm_tile in ("ModoJogoTileService.java", "BloquearPcTileService.java"):
            tsrc = (java_dir / confirm_tile).read_text(encoding="utf-8")
            self.assertIn("requiresConfirmation() { return true; }", tsrc)

        wr_src = (java_dir / "WidgetActionReceiver.java").read_text(encoding="utf-8")
        self.assertIn("goAsync(", wr_src)
        self.assertIn("pending.finish()", wr_src)
        self.assertIn("consumeGameConfirmWindow(", wr_src)
        for cmd_match in re.findall(r'command\s*=\s*"([^"]+)"', wr_src):
            self.assertIn(cmd_match, allowlist, f"Widget referencia comando fora da allowlist: {cmd_match}")

        for tile_file in ("ModoCinemaTileService.java", "ModoJogoTileService.java", "BloquearPcTileService.java"):
            tsrc = (java_dir / tile_file).read_text(encoding="utf-8")
            for cmd_match in re.findall(r'commandName\(\)\s*\{\s*return\s*"([^"]+)"', tsrc):
                self.assertIn(cmd_match, allowlist, f"Tile referencia comando fora da allowlist: {cmd_match}")


if __name__ == "__main__":
    unittest.main()
