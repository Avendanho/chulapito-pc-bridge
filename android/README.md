# Ver no PC (app Android companheiro — v1.5 enxuto)

App Android minimalista do sistema Chulapito PC Bridge (**versão 1.5**). Por decisão de simplicidade e privacidade, ele mantém **apenas** o essencial; todo o resto (saúde, presença, modo convidado, downloads, capturas, tela viva e foco) vive no painel web.

## O que o app faz

- **Token criptografado**: salvo uma vez no aparelho e enviado exclusivamente por HTTPS para o host privado Tailscale.
- **Widget na tela inicial (4×2)**: atalhos para **Cinema**, **Jogo** (duplo toque em 5s para confirmar), **Estudo**, volume (**−**, **Mudo**, **+**) e **Pausar**, com retorno amigável na própria faixa do widget.
- **5 botões nos controles rápidos (cortina)**:
  - **Ver no PC**: envia o vídeo atual (YouTube, Prime Video ou Crunchyroll) para o 2º monitor em tela cheia.
  - **Modo Cinema**: aciona o modo cinema diretamente.
  - **Modo Jogo**: pede confirmação antes de fechar apps de trabalho.
  - **Bloquear PC**: pede confirmação antes de bloquear a tela do Windows.
  - **Transferir cópia**: abre um diálogo rápido (`ClipboardTransferActivity`) em foco para enviar ou trazer texto puro (**Celular ↔ PC**, até 2.000 caracteres, sem executar nada).
- **Compartilhar → Ver no PC**: envia links `https://` de YouTube, Prime Video e Crunchyroll para o 2º monitor em tela cheia.

## Antes de compilar

1. Troque o host de exemplo `seu-pc.sua-rede.ts.net` em `BridgeClient.java` pelo endereço privado do seu notebook na sua rede Tailscale.
2. Gere sua própria chave de assinatura local. Nunca publique chave, token ou arquivo de configuração pessoal.
3. Compile com `./build.sh` (ou ajuste os caminhos do JDK/Android SDK para a sua máquina). O APK final não é publicado no repositório.

## Permissões mínimas e segurança

- `INTERNET` e `ACCESS_NETWORK_STATE`: comunicação exclusiva por HTTPS com o host privado configurado. **Nenhuma outra permissão** é solicitada no manifesto.
- Acesso a notificações (`NotificationListenerService`): usado somente para ler título, canal e posição da sessão de mídia ativa ao tocar em **Ver no PC**.
- `ClipboardTransferActivity` tem `android:exported="false"`, `excludeFromRecents="true"` e `noHistory="true"` para respeitar o bloqueio de área de transferência em segundo plano do Android 14+.
- O token da ponte é digitado no app e guardado criptografado no celular. Ele nunca fica no código nem em logs.
- Sem analytics, sem serviço em segundo plano de avisos e sem biblioteca de terceiros.

## Limites honestos

- O botão **Ver no PC** depende de sessão de mídia ativa publicada pelo app de streaming; pelo compartilhamento vai o link exato.
- O notebook precisa estar acordado, com a ponte rodando e o celular conectado à mesma rede privada Tailscale.
