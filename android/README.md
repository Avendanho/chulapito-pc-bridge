# Ver no PC (app Android companheiro)

App Android pessoal do sistema Chulapito PC Bridge (versão 1.3). Ele inclui:

- **Botões nos controles rápidos**: **Ver no PC**, **Modo Cinema** (direto), **Modo Jogo** (pede confirmação antes) e **Bloquear PC** (pede confirmação antes).
- **Widget na tela inicial (4×2)**: atalhos para **Cinema**, **Jogo** (duplo toque em 5s para confirmar), **Estudo**, volume (**−**, **Mudo**, **+**) e **Pausar**, com retorno amigável na própria faixa do widget.
- **Área de transferência (2 sentidos)**: botões **Celular → PC** e **PC → Celular** (texto puro até 2.000 caracteres, nunca executado e nunca salvo no histórico).
- **Espelho de avisos do notebook (desligado por padrão)**: sincronização periódica via `JobScheduler` (`GET /avisos?desde=<id>`) com canais separados para avisos comuns e alertas prioritários.
- **Alvo de compartilhamento (`Compartilhar → Ver no PC`)**: links de YouTube, Prime Video e Crunchyroll abrem no segundo monitor em tela cheia; outros links `https://` vão para o gerenciador de downloads seguro (`Downloads\Chulapito`), com diálogo de confirmação extra se o arquivo for executável, script ou dupla extensão.

## Antes de compilar

1. Troque o host de exemplo `seu-pc.sua-rede.ts.net` no código pelo endereço privado do seu notebook na sua rede Tailscale.
2. Gere sua própria chave de assinatura local. Nunca publique chave, token ou arquivo de configuração pessoal.
3. Compile com `./build.sh` (ou ajuste os caminhos do JDK/Android SDK para a sua máquina). O APK final não é publicado no repositório.

## Permissões e segurança

- `INTERNET` / `ACCESS_NETWORK_STATE`: comunicação exclusiva por HTTPS com o host privado configurado.
- `POST_NOTIFICATIONS` (Android 13+): solicitada somente quando você ativa o espelho de avisos do notebook.
- `RECEIVE_BOOT_COMPLETED`: usada pelo `JobScheduler` para retomar a sincronização periódica após reiniciar o celular (somente se você ativar o espelho).
- Acesso a notificações (`NotificationListenerService`): usado somente para ler título, canal e posição da sessão de mídia ativa ao tocar em **Ver no PC**.
- O token da ponte é digitado no app e guardado criptografado no celular. Ele nunca fica no código nem em logs.
- Sem analytics e sem biblioteca de terceiros.

## Limites honestos

- O botão **Ver no PC** depende de sessão de mídia ativa publicada pelo app de streaming; pelo compartilhamento vai o link exato.
- O espelho de avisos usa `JobScheduler` com intervalo mínimo de **15 minutos** imposto pelo Android (Doze/economia de bateria pode agrupar execuções). Não é push em tempo real.
- O notebook precisa estar acordado, com a ponte rodando e o celular conectado à mesma rede privada Tailscale.
