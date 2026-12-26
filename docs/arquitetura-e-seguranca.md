# Arquitetura e Segurança — Chulapito PC Bridge

Este documento resume as rotas HTTP, os limites de validação e o modelo de exposição em rede privada do **Chulapito PC Bridge**.

## Rotas HTTP

| Rota | Método | Autenticação | Finalidade |
| --- | --- | --- | --- |
| `/health` | `GET` | Pública (tailnet) | Verificação mínima de disponibilidade (`{"ok": true}`) |
| `/painel` | `GET` | Pública (casca visual) | Entrega `web/painel.html` sem nenhum segredo embutido |
| `/manifest.webmanifest`, `/sw.js`, `/icons/*` | `GET` | Pública (casca PWA) | Recursos estáticos fixos necessários para instalar o PWA |
| `/commands` | `GET` | `X-Chulapito-Token` | Lista de nomes de comandos habilitados em `config.json` |
| `/command` | `POST` | `X-Chulapito-Token` | Executa um comando da lista fechada com validação estrita |
| `/estado` | `GET` | `X-Chulapito-Token` | Telemetria e estado ao vivo (sem prints, sem arquivos, sem conteúdo de janela) |
| `/apps` | `GET` | `X-Chulapito-Token` | Janelas abertas com IDs temporários opacos apenas para apps não protegidos |
| `/jogos` | `GET` | `X-Chulapito-Token` | Jogos instalados nas bibliotecas locais da Steam |
| `/steam-capa/<id>` | `GET` | `X-Chulapito-Token` | Capa já em cache local da Steam, restrita a `appcache/librarycache` |
| `/avisos` | `GET` | `X-Chulapito-Token` | Eventos novos desde a última leitura (cursor anti-spam) |
| `/rotinas` | `GET` | `X-Chulapito-Token` | Rotinas agendadas e próxima execução |
| `/historico` | `GET` | `X-Chulapito-Token` | Histórico resumido (nunca registra token, texto digitado ou arquivo) |
| `/enviar-arquivo` | `POST` | `X-Chulapito-Token` | Upload saneado para `%USERPROFILE%\Downloads\Chulapito` |

## Invariantes de segurança

- **Zero `shell=True`**: todos os processos são abertos com `subprocess.Popen(argv, shell=False)`.
- **Sem caminho livre da rede**: `abrir_jogo_steam` aceita somente `steam_<appid>` presente na varredura ao vivo da Steam; `fechar_janela` aceita somente ID temporário opaco com revalidação de HWND, PID e lista de proteção.
- **Limites validados no servidor**: `mouse_mover` (`-60..60`), `volume_definir` (`0..100`), `enviar_texto`/`digitar_texto` (máx. `2000` caracteres, nunca executados como comando), `enviar_link` (somente `https://`, sem credenciais ou porta arbitrária), `abrir_video_do_celular` (somente campos `servico`, `titulo`, `canal`, `posicao_segundos` inteiro `>= 0` e `url` em domínios permitidos de YouTube/youtu.be/Prime Video/Crunchyroll, gravando no histórico apenas modo e serviço sem guardar o que foi assistido), upload (`15 MB`, extensões executáveis bloqueadas).
- **Acesso remoto somente privado**:
  - Ponte vinculada a `127.0.0.1:8765`.
  - Publicação via `tailscale serve --bg --https=443 http://127.0.0.1:8765` (`tailnet only`, ex.: `https://seu-pc.sua-rede.ts.net`).
  - Nunca usar `tailscale funnel`.
- **Streaming de jogos (Sunshine / Moonlight opcional)**:
  - UPnP desativado (`upnp = disabled`), painel web do Sunshine restrito a `localhost` (`origin_web_ui_allowed = pc`).
  - Regras de firewall de entrada restritas exclusivamente às portas do Sunshine (`TCP 47984, 47989, 47990, 48010` e `UDP 47998-48000, 48010`) e aos endereços remotos da rede local (`192.168.x.0/24`) e da tailnet (`100.64.0.0/10`).
