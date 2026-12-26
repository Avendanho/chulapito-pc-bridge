# Ver no PC (app Android companheiro)

App Android pessoal do sistema Chulapito PC Bridge. Ele adiciona o botão **Ver no PC** nos controles rápidos do Android e um alvo de compartilhamento para mandar o vídeo do celular para o notebook abrir no segundo monitor em tela cheia.

## Antes de compilar

1. Troque o host de exemplo `seu-pc.sua-rede.ts.net` no código pelo endereço privado do seu notebook na sua rede Tailscale.
2. Gere sua própria chave de assinatura local. Nunca publique chave, token ou arquivo de configuração pessoal.
3. Compile com os scripts incluídos, ajustando os caminhos das ferramentas Android para a sua máquina.

## Segurança

- O token da ponte é digitado no app e guardado criptografado no celular. Ele nunca fica no código.
- O app só conversa com o host configurado, por HTTPS, na rede privada.
- O acesso a notificações é usado somente para ler a sessão de mídia ativa e identificar título, canal e posição do vídeo.
- Sem analytics e sem biblioteca de terceiros.

## Limites

- O botão depende de sessão de mídia ativa publicada pelo app de streaming.
- Pelo botão vão título, canal e posição. Pelo compartilhamento vai o link exato, caminho mais preciso.
- O notebook precisa estar acordado, com a ponte rodando e o celular na mesma rede privada.
