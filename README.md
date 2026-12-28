# Chulapito PC Bridge

🇧🇷 **Português** | [🇺🇸 English](README.en.md)

[![Testes](https://github.com/Avendanho/chulapito-pc-bridge/actions/workflows/tests.yml/badge.svg)](https://github.com/Avendanho/chulapito-pc-bridge/actions/workflows/tests.yml)
![Windows](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D6?logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.10%2B%20stdlib-3776AB?logo=python&logoColor=white)
![Licença MIT](https://img.shields.io/badge/Licen%C3%A7a-MIT-22c55e)

Ponte HTTP local e painel PWA instalável para controlar um notebook ou PC Windows pelo celular em **rede privada (Tailscale)** — sem expor portas na internet pública, sem aceitar comandos arbitrários e usando apenas a **biblioteca padrão do Python + `ctypes`**.

---

## Vitrine do painel

> Todas as capturas abaixo foram geradas com **dados sintéticos de demonstração** (nenhum endereço real de rede, token ou arquivo pessoal).

### Desktop (menu lateral fixo — estilo Console Tátil)

| Início (cenas, volume e timer) | Controle remoto de streaming |
| :---: | :---: |
| ![Painel Início no desktop](docs/imagens/inicio-desktop.png) | ![Controle remoto no desktop](docs/imagens/controle-desktop.png) |

| Jogos da Steam + Sunshine/Moonlight | PC ao vivo (`GET /estado`) |
| :---: | :---: |
| ![Jogos da Steam no desktop](docs/imagens/jogos-desktop.png) | ![PC ao vivo no desktop](docs/imagens/pc-desktop.png) |

### Celular (barra inferior fixa, temas escuro/claro e paisagem)

| Início (escuro) | Início (claro) | Controle | Jogos |
| :---: | :---: | :---: | :---: |
| ![Início no celular escuro](docs/imagens/inicio-celular.png) | ![Início no celular claro](docs/imagens/inicio-celular-claro.png) | ![Controle no celular](docs/imagens/controle-celular.png) | ![Jogos no celular](docs/imagens/jogos-celular.png) |

| Mouse e teclado | PC ao vivo | Sistema (3 sub-abas) |
| :---: | :---: | :---: |
| ![Mouse e teclado no celular](docs/imagens/mouse-celular.png) | ![PC ao vivo no celular](docs/imagens/pc-celular.png) | ![Sistema no celular](docs/imagens/sistema-celular.png) |

| Trocar — Transferir (2 sentidos) | Trocar — Downloads seguros | Trocar — Print e gravação |
| :---: | :---: | :---: |
| ![Trocar Transferir no celular](docs/imagens/trocar-transferir-celular.png) | ![Trocar Downloads no celular](docs/imagens/trocar-downloads-celular.png) | ![Trocar Tela no celular](docs/imagens/trocar-tela-celular.png) |

| Início — Modo foco ativo | Jogos — Perfil personalizado | Sistema — Tela viva (2º monitor) |
| :---: | :---: | :---: |
| ![Modo foco no celular](docs/imagens/inicio-foco-celular.png) | ![Perfil de jogo no celular](docs/imagens/jogos-perfil-celular.png) | ![Tela viva nas automações](docs/imagens/sistema-telaviva-celular.png) |

#### Saúde, presença fail-safe e modo convidado temporário (Etapa 4)

| PC — Saúde do notebook | Sistema — Presença & Convidado | Controle de convidado (`/convidado`) |
| :---: | :---: | :---: |
| ![Saúde do notebook no celular](docs/imagens/pc-saude-celular.png) | ![Presença inteligente e modo convidado](docs/imagens/sistema-presenca-convidado-celular.png) | ![Controle remoto temporário de convidado](docs/imagens/convidado-remoto-celular.png) |

#### Reorganização UX: Barra lateral de 10 seções, Barra de mídia, Captura com destino e Modo uma mão

| Início enxuto (celular) | Barra lateral expandida (10 seções) | Barra de mídia (sem TV) |
| :---: | :---: | :---: |
| ![Início enxuto no celular](docs/imagens/reorg-inicio-celular.png) | ![Barra lateral de 10 seções](docs/imagens/reorg-sidebar-celular.png) | ![Barra de mídia limpa no celular](docs/imagens/reorg-midia-celular.png) |

| Captura com destino (4 opções) | Modo uma mão + texto grande (`390px`) | Desktop (barra lateral retrátil) |
| :---: | :---: | :---: |
| ![Captura com destino no celular](docs/imagens/reorg-captura-celular.png) | ![Modo uma mão e undo toast em 390px](docs/imagens/reorg-uma-mao-390.png) | ![Início enxuto no desktop](docs/imagens/reorg-inicio-desktop.png) |

| Drawer com desfoque em PWA estreito | Som & P40i no desktop claro |
| :---: | :---: |
| ![Barra lateral com fundo desfocado](docs/imagens/reorg-drawer-blur-pwa.png) | ![Som e equalizador P40i no desktop claro](docs/imagens/reorg-midia-som-desktop.png) |

#### Áudio do P40i, mixer por app, microfone e baterias (Etapa A)

| Som & P40i (celular escuro) | Baterias dos aparelhos (PC) | Som & P40i (desktop claro) |
| :---: | :---: | :---: |
| ![Controle de som e P40i no celular](docs/imagens/etapa-a-som-p40i-celular.png) | ![Baterias unificadas no celular](docs/imagens/etapa-a-baterias-pc-celular.png) | ![Equalizador e som no desktop claro](docs/imagens/etapa-a-som-desktop-claro.png) |

#### Prévia da Tela viva no 2º monitor (`1280×720` — dados sintéticos de demonstração)

![Prévia da Tela viva no segundo monitor](docs/imagens/tela-viva-preview-desktop.png)

#### Controle remoto em modo paisagem (`915×412` — 8 abas na barra inferior)

![Controle remoto em paisagem no celular](docs/imagens/controle-paisagem.png)

---

## Principais funções

- **Painel PWA reorganizado em 10 seções com barra lateral retrátil (`chulapito-shell-v23`)**: sem controle de TV (cruz direcional e modo só controle removidos; **todas** as funções de mídia seguem em uma **Barra de mídia** limpa). As 10 seções agrupadas são: **Início**, **Cenas e modos**, **Mídia e som**, **Jogos**, **Apps e janelas** (inclui Mouse e teclado), **Enviar e trocar**, **Foco e estudo**, **Tela viva**, **Saúde e sistema** e **Histórico e configurações**. Recolhida mostra só ícones, expandida mostra ícone + nome, abre por botão ou arrastando da borda (fora da zona do gesto Voltar do Android) mantendo o conteúdo da aba visível, escurecido e desfocado (`filter: blur(4px) brightness(0.55)`), fecha ao escolher no celular e pode ficar fixa no computador (`Ctrl+B`).
- **Guarda global de toque contra clique acidental ao rolar**: `touch-action: pan-y`, cancelamento de gesto em `|dy| >= 8px` ou `dist >= 10px`, atraso de `60 ms` no feedback visual (`.is-tapping`), vibração apenas em toque confirmado e *intent gate* de `220 ms` / `240 ms` em botões repetidos e voz — rolar começando em cima de *Bloquear*, *Desligar* ou *Fechar app* dispara zero comandos.
- **Experiência enxuta e segura**: **Início** limpo + **Usados recentemente** (desligável e limpável — não é favoritos), **faixa discreta de estado sempre visível** (somente dado confirmado; microfone só mostra estado quando confirmado pelo Windows), **Undo toast** reversível e com desaparecimento imediato ao clicar (cena, volume, brilho, EQ e reabertura segura de app conhecido, sem loop), **EQ P40i** gravando `Device: {<GUID>}` com CRLF no Equalizer APO (isolado do microfone do headset), **Modo uma mão** com dock inferior no celular, **Tamanho de texto e alvo de toque** (`Normal` / `Médio` / `Grande`), memória de posição de rolagem por seção e **Fila de intenção offline** (`sessionStorage` apenas, lista fechada não destrutiva, **zero execução automática** ao acordar).
- **Captura rápida com 4 destinos (`capturar_tela`)**: escolher na hora entre **Pasta Capturas**, **Área de transferência do notebook** (`CF_DIB` nativo sem sujar o disco), **Enviar ao celular** (download autenticado via `X-Chulapito-Token`) e **Nota organizada** (`Downloads\Chulapito\Notas\capturas-YYYY-MM.md`, nota curta sanitizada sem título de janela pessoal). A confirmação de privacidade (`409`) continua valendo para os 4 destinos.
- **Visual Console Tátil** (grafite fosco no escuro e alumínio fosco no claro com contraste WCAG 2.1 AA, hairlines `1px`, teclas chanfradas, LEDs de estado, fader retangular de volume, `tabular-nums`, ícones SVG geométricos uniformes e zero emojis/gradientes/`backdrop-filter`). Busca global em overlay (`Ctrl+K`), carregamento preguiçoso das capas da Steam, vibração curta configurável e atualização automática do Service Worker (`chulapito-shell-v23`).
- **Avisos em linguagem simples**: sucessos, avisos e erros explicam em português claro o que aconteceu e o que fazer agora, sem exibir códigos HTTP crus, JSON ou nomes internos de comando; erros e avisos importantes ficam visíveis até o usuário fechar ou tentar de novo.
- **Busca global de comandos**: filtra comandos, páginas e jogos instalados da Steam pelo nome e só executa ao tocar.
- **Comando por voz (PT-BR, lista fechada)**: botão tátil **Falar comando** (segurar ou tocar) em **Início**, **Controle**, **Só controle**, barra superior e menu lateral (`Ctrl+M`). Usa exclusivamente o reconhecimento nativo do navegador (no Chrome, serviço do Google — nenhum áudio vai para servidor próprio nem fica salvo no notebook). Comandos simples (volume, mídia, streaming, brilho, cinema, estudo) executam direto; ações que fecham apps, bloqueiam, desligam, reiniciam, ativam timer de sono ou saem da call **sempre mostram o que foi entendido e pedem confirmação antes**.
- **Controle remoto de streaming + Modo só controle**: cruz direcional com `OK`, Voltar, Pág. anterior, Tela cheia, `-10s` / `+10s`, Play/Pause, **Pular abertura** configurável, slider de volume com mudo, **Continuar assistindo**, **Fila da noite** e modo tela cheia sem distrações.
- **Regra inteligente de streaming em 2 monitores**: YouTube, Prime Video e Crunchyroll abrem no monitor secundário em tela cheia e fecham o streaming anterior automaticamente (mantendo apenas um streaming aberto por vez, sem fechar abas de trabalho).
- **Jogos da Steam**: lê apenas os jogos instalados nas bibliotecas locais da Steam, exibe capas já em cache local (sem downloads externos) e abre no monitor principal entrando no modo jogo (fecha streamings, restaura brilho, abre Discord e Spotify). Também integra com **Sunshine / Moonlight** para jogar pelo celular.
- **Cenas e brilho interno**: `modo_cinema` (brilho mínimo seguro da tela interna em `5%` sem apagar a tela + keep-awake temporário + pausa no Spotify), `modo_estudo` (portal de estudos no monitor principal + Spotify em volume baixo), `modo_jogo`, `modo_jogo_celular`, `modo_dormir` (timer com fade de volume, pausa de mídia e suspensão/desligamento) e `desfazer_ultimo_modo`.
- **PC ao vivo (`GET /estado`)**: cena ativa, app em foco e monitor, streaming aberto, volume/mudo, mídia tocando (SMTC/Spotify), CPU + sensor térmico, RAM, GPU (uso, VRAM e temperatura via `nvidia-smi`), bateria/tomada, brilho interno, monitores detectados, presença, Sunshine e tempo no ar.
- **Mouse e teclado**: touchpad grande com arraste relativo validado, toque curto para clicar, clique direito, rolagem contínua, teclado virtual (`digitar_texto` com Enter opcional), colar texto (`Ctrl+V`) e teclas rápidas (`Esc`, `Enter`, `Espaço`, `Tab`, `F5`).
- **Apps abertos (`GET /apps` + `fechar_janela`)**: lista janelas abertas (incluindo apps UWP), protege processos do sistema/ponte/Tailscale/Antigravity/Sunshine, pede confirmação antes de fechar apps com possível trabalho não salvo e tenta fechamento educado (`WM_CLOSE`) primeiro.
- **Trocar celular ↔ notebook (Etapa 2)**:
  - **Área de transferência nos 2 sentidos** (`GET /clipboard` + `clipboard_ler` + `enviar_texto`): copia texto puro até `2.000` caracteres entre celular e notebook com um toque no PWA e no app Android. Nunca executa o conteúdo colado e nunca registra o texto no histórico.
  - **Gerenciador de downloads seguros** (`GET /downloads` + `download_iniciar`/`pausar`/`retomar`/`cancelar`/`remover`): apenas `https://` na porta `443`, sem credenciais, com bloqueio anti-SSRF e validação de IP público fixado (incluindo redirecionamentos), retomada por `Range` (`.part` → arquivo final atômico em `Downloads\Chulapito`), limite configurável (`10..4096 MB`, padrão `250 MB`), máximo de `3` simultâneos e bloqueio padrão de executáveis, scripts e duplas extensões (com confirmação extra explícita).
  - **Print e gravação rápida da tela** (`GET /capturas`, `GET /captura/<id>` com `Range 206`, `capturar_tela`, `gravacao_iniciar`/`parar`, `captura_excluir`): captura monitor principal, secundário ou ambos em PNG puro (GDI/`ctypes`) e grava vídeo H.264 `.mp4` (`5..30s`) via Windows Media Foundation nativo (sem precisar de `ffmpeg`). Pede confirmação se detectar janela sensível em foco sem vazar o título da janela, salva apenas em `Downloads\Chulapito\Capturas` e usa IDs opacos.
  - **Enviar link/arquivo legado**: abrir links `https://` escolhendo o monitor e enviar arquivos saneados (`<= 15 MB`).
- **Avisos inteligentes (`GET /avisos?desde=<id>`)**: cursor sem estado para que PWA e Android não consumam os avisos um do outro, trava anti-spam, **horário de silêncio configurável** (suportando virada de meia-noite) e toggles individuais (bateria baixa, bateria cheia opcional, fim de download da Steam, download da ponte concluído, chamada ativa no Discord, reunião aberta no notebook, GPU/CPU quente por tempo sustentado, reinício da ponte, despertar inesperado sem comando do celular, modo dormir e presença iminentes).
- **Ambiente que se monta sozinho (Etapa 3)**:
  - **Tela viva no 2º monitor** (`ambient_display.py` + `GET /tela-viva`): painel nativo Win32 GDI (`WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`, `HWND_BOTTOM`) com relógio grande, Spotify/SMTC, hardware ao vivo, status de foco e tarefas/entregas reais. Nunca rouba foco, some automaticamente ao abrir streaming, jogo da Steam ou janela do usuário no 2º monitor e retorna após o tempo de ociosidade escolhido (`1..60 min`). Aceita feed `.ics` opcional do Canvas (apenas HTTPS porta `443`, anti-SSRF, mascarado na API/logs) e itens manuais sem inventar dados.
  - **Perfil por jogo da Steam** (`GET /jogos/perfis`, `jogo_perfil_salvar`/`excluir`): para cada jogo instalado, salva volume (`0..100`), brilho interno (`5..100`, nunca desliga a tela), Discord aberto ou não, cena e apps fecháveis da lista `closable_apps` (com proteção rígida de processos essenciais incluindo `sunshine.exe`). Pede confirmação (`409`) antes de fechar apps de trabalho abertos e permite desfazer o ambiente.
  - **Modo foco de estudo** (`GET /foco`, `modo_foco_iniciar`/`pausar`/`retomar`/`encerrar`): timer de `5..180 min` com pausa/retomada, resumo final (tempo focado e pausas), portal de estudos + Spotify baixo (`0..60%`), alerta opcional `foco_concluido`, confirmação antes de fechar distrações e restauração automática de volume e brilho ao sair — sem bloquear sites por rede nem punição.
- **Saúde, presença, convidado e linguagem natural (Etapa 4)**:
  - **Saúde do notebook (`GET /saude` + `saude_verificar`)**: diagnóstico simples em português claro (`Tudo certo` / `Atenção` / `Cuidado`) sem gráficos confusos: bateria (e desgaste somente quando o Windows liberar sem admin — nunca inventa valor), espaço livre em `C:`, temperatura de GPU/CPU e pico térmico em jogo, tempo no ar, quedas recentes e último backup, com dicas práticas e botão de backup rápido.
  - **Presença inteligente fail-safe (`presenca_configurar`)**: **desligada por padrão**. Em qualquer dúvida (Android em Doze, relay DERP, `LastSeen` antigo, erro de rede ou usuário mexendo no notebook), **nunca bloqueia**, zera a contagem e mostra o motivo em português simples. Emite aviso prévio antes de bloquear após a tolerância (`3..30 min`). Ao voltar para casa, apenas registra e avisa — **nunca desbloqueia sozinho**.
  - **Modo convidado temporário (`/convidado`, `GET /convidado/sessoes`, `GET /convidado/estado`, `POST /convidado/command`)**: gera código opaco de `144 bits` exibido uma única vez (salvo apenas em hash `SHA-256` em `convidado_sessoes.json`, gitignored e fora dos backups), link via fragmento `#code=` (`?code=` rejeitado com `400`), expiração automática (`5..480 min`), máximo de `5` sessões, limite de tentativas (`429` após `10` falhas/60s) e revogação instantânea. Libera **somente** `volume_definir`, `volume_mais`, `volume_menos`, `volume_mudo`, `midia_play_pause`, `avancar_10s`, `voltar_10s`, `tela_cheia_alternar` e `pular_abertura`. Zero acesso a apps, arquivos, downloads, capturas, sistema, histórico, configuração ou chave principal.
  - **Catálogo de intenções em linguagem natural (`GET /intencoes`)**: protegido por token, lista `38` intenções declarativas mapeadas exclusivamente para comandos fechados de `config.json`, indicando parâmetros aceitos e quais exigem confirmação antes (`pede_confirmacao: true`).
- **Áudio do P40i e controle de som (Etapa A — `GET /audio`, `GET /baterias`)**:
  - **8 perfis EQ do Soundcore P40i via Peace / Equalizer APO** (`audio_perfil_eq`, `audio_eq_restaurar`): `padrao`, `grave_forte`, `pagode_ao_vivo`, `voz_podcast`, `jogo`, `cinema`, `foco` e `neutro`, com pré-amplificação segura verificada contra distorção, escopo estrito ao endpoint A2DP do P40i (nunca `Device: all`) e **backup único da configuração original do Peace** antes da primeira troca (restauração sempre pede confirmação).
  - **Som por contexto opcional** (`audio_contexto_configurar`, **desligado por padrão**): quando ativado manualmente, `modo_jogo`, `modo_cinema` e `modo_foco` aplicam o perfil correspondente no P40i conectado.
  - **Troca de saída em 1 toque** (`audio_saida_definir`): lista apenas dispositivos reais detectados agrupados em `fone`, `monitor` e `notebook` (via IDs opacos `out_<hex>` — nunca expõe GUIDs/MACs).
  - **Volume por aplicativo** (`audio_app_volume`): sliders e mudo independentes do fader mestre para `spotify`, `discord`, `jogo` e `navegador`.
  - **Microfone global com confirmação real** (`microfone_mudo`): muta/desmuta **todos** os microfones padrão de captura e lê o estado de volta no Windows (com tolerância curta para latência Bluetooth HFP) — nunca afirma mudo se o Windows não confirmar.
  - **Baterias unificadas (`GET /baterias`)**: mostra notebook, fone Bluetooth (via `SetupAPI`), controle Xbox (via `XInput`) e celular (leitura local do navegador quando suportado), exibindo alertas baixos (`<=20%` / `<=10%`) e `Indisponível` honesto quando não houver leitura.
- **App Android companheiro v1.5 (enxuto)**: por decisão de simplicidade e privacidade, mantém **apenas** token criptografado, widget 4×2, compartilhamento de links de streaming e **5 botões na cortina rápida** (incluindo **`Transferir cópia`** para Celular ↔ PC). Saúde, presença, convidado, downloads, capturas, tela viva e foco vivem todos no painel web.
- **Registro e aviso de despertar (`GET /despertares`)**: detecta retorno de suspensão usando os registros oficiais do Windows (`Power-Troubleshooter` Event ID 1, `powercfg /lastwake` e eventos de energia/sessão Win32), registra data/hora, motivo em português simples e se foi desbloqueado, e — quando não foi pedido pelo celular nem pela rede — gera aviso com **somente o nome dos apps abertos** (sem títulos de janela, URLs, prints ou histórico de navegação). Nunca bloqueia o PC sozinho nem mexe na senha.
- **Rotinas por horário (`GET /rotinas`)**: desligadas por padrão, com dias da semana, horário, próxima execução, pausar/excluir e aviso prévio; **rotinas nunca desligam o PC diretamente**.
- **Saúde, backups e histórico legível**: backup datado automático/manual da configuração (excluindo `token.txt`) e histórico agrupado por dia em frases simples, com ícones por tipo (`Sucesso`, `Aviso`, `Erro`, `Informação`), filtros (`Tudo`, `Só erros`, `Só avisos`) e botão **Limpar histórico** com confirmação (`historico_limpar`) sem tocar em configurações ou backups — nunca gravando token, texto enviado ou títulos assistidos.

---

## Arquitetura

```text
Celular / Navegador (PWA ou App Android)
        │  HTTPS privado (Tailscale Serve — tailnet only)
        ▼
https://seu-pc.sua-rede.ts.net  ──▶  http://127.0.0.1:8765
                                             │
                                     bridge/server.py
                             ┌───────────────┼───────────────┐
                             ▼               ▼               ▼
                      config.json       win_audio.py    win_system.py
                   (lista fechada)   (Core Audio COM)  (WMI/SMTC/telemetria)
                                                             │
                                                     bridge_features.py
                                               (Steam, Avisos, Rotinas, Discord)
```

### Estrutura do repositório

```text
ChulapitoPCBridge/
├── README.md
├── LICENSE
├── .gitignore
├── config.example.json          # Modelo genérico de configuração (copie para config.json)
├── bridge/
│   ├── server.py                # Servidor HTTP local, validação e Win32/ctypes
│   ├── youtube_search.py        # Resolve título + canal em vídeo direto, sem baixar mídia
│   ├── win_audio.py             # Controle de volume via Core Audio COM (ctypes)
│   ├── win_system.py            # Brilho interno WMI, SMTC, clipboard, telemetria, presença, backup
│   ├── bridge_features.py       # Jogos Steam locais, avisos/silêncio, rotinas e Discord
│   ├── download_manager.py      # Downloads HTTPS seguros (anti-SSRF, Range, bloqueio de executáveis)
│   └── screen_capture.py        # Print PNG (GDI) e gravação MP4 H.264 (Media Foundation)
├── web/
│   ├── painel.html              # Painel PWA responsivo de 8 páginas
│   ├── sw.js                    # Service Worker (cache apenas da casca visual)
│   ├── manifest.webmanifest     # Manifesto PWA instalável
│   └── icons/                   # Ícones SVG e PNG (180, 192, 512 e maskable)
├── scripts/
│   ├── instalar-inicializacao.ps1  # Cria tarefa agendada no logon do Windows
│   └── testar-local.ps1            # Teste rápido local de /health, /commands e status
├── android/
│   ├── README.md                   # Instruções do app companheiro "Ver no PC"
│   ├── setup-tools.sh              # Baixa JDK/Android SDK localmente para compilação
│   ├── build.sh                    # Compila o APK localmente (chave gerada só no seu PC)
│   └── app/src/main/               # Código-fonte Java, Manifesto e recursos do app Android
├── tests/
│   ├── test_bridge.py                   # Testes automatizados de segurança, validação e API
│   ├── test_etapa1_security.py          # Voz em lista fechada, manifesto enxuto e tiles Android
│   ├── test_etapa4_security.py          # Saúde, presença fail-safe, convidado e /intencoes
│   ├── test_etapa2_security.py          # Silêncio, clipboard, anti-SSRF e privacidade de capturas
│   ├── test_youtube_search.py           # Resolução do vídeo, tempo no link e domínio seguro
│   └── test_video_player_fullscreen.py  # Foco e atalho de tela cheia do player
├── .github/workflows/
│   └── tests.yml                   # CI no GitHub Actions (windows-latest)
└── docs/
    ├── arquitetura-e-seguranca.md  # Referência de rotas, permissões e rede privada
    └── imagens/                    # Capturas limpas do painel (desktop, celular e paisagem)
```

---

## Como a segurança funciona

1. **Token obrigatório (`X-Chulapito-Token`)**: todas as rotas de comando, estado, apps, jogos, capas locais, avisos, rotinas, histórico e envio de arquivos exigem o token gerado localmente em `token.txt`, comparado em tempo constante (`secrets.compare_digest`).
2. **Token nunca entra no código nem no cache**: `token.txt` fica fora do Git (`.gitignore`), fora dos backups automáticos e nunca é embutido em `painel.html`, `manifest.webmanifest` ou `sw.js`. No painel, o usuário digita o token uma vez e ele fica salvo apenas no `localStorage` daquele aparelho.
3. **Lista fechada de comandos**: nenhum comando arbitrário vindo da rede é aceito. Somente os nomes e ações declarados em `config.json` são executados, sempre com `shell=False` e validação rígida de tipos, limites e domínios.
4. **Sem exposição na internet pública**: o servidor escuta apenas em `127.0.0.1:8765` (ou IP privado da tailnet) e o acesso remoto usa **Tailscale Serve (`tailnet only`)**. Nunca use `tailscale funnel`.
5. **Proteção de processos e janelas**: processos críticos do Windows, a própria ponte (e sua cadeia de processos pais), Tailscale, Antigravity e Sunshine nunca podem ser fechados; janelas de apps são fechadas educadamente (`WM_CLOSE`) primeiro.
6. **Upload restrito**: arquivos enviados vão apenas para `%USERPROFILE%\Downloads\Chulapito`, com nome saneado, limite de tamanho, sem abertura automática e bloqueio de extensões executáveis/scripts (`.exe`, `.msi`, `.bat`, `.cmd`, `.ps1`, `.js`, `.vbs`, etc.).
7. **Service Worker seguro**: o `sw.js` guarda em cache somente a casca visual (`/painel`, `/manifest.webmanifest` e `/icons/*`), ignorando explicitamente `/command`, `/commands`, `/estado`, `/apps`, `/jogos`, `/steam-capa`, `/avisos`, `/rotinas`, `/historico`, `/enviar-arquivo` e `/health`.

Mais detalhes em [docs/arquitetura-e-seguranca.md](docs/arquitetura-e-seguranca.md).

---

## Requisitos

- **Windows 10 ou Windows 11**
- **Python 3.10+** (nenhum pacote externo obrigatório; o projeto usa apenas a biblioteca padrão + `ctypes`)
- **Tailscale** (opcional, recomendado para acesso remoto HTTPS privado pelo celular)
- **Opcional**: Google Chrome, Steam, Spotify, Discord, Prime Video / Crunchyroll (Microsoft Store), NVIDIA driver (`nvidia-smi` para telemetria da GPU) e LizardByte Sunshine + Moonlight (para streaming de jogos no celular).

---

## Como instalar e configurar

### 1. Clonar e preparar a configuração

```powershell
git clone <url-do-repositorio>
cd ChulapitoPCBridge
Copy-Item config.example.json config.json
```

Edite o `config.json` (que é ignorado pelo Git) para ajustar:
- Os caminhos dos seus aplicativos instalados (use variáveis como `%PROGRAMFILES%`, `%LOCALAPPDATA%` e `%USERPROFILE%`).
- `modo_estudo.canvas_url`: URL `https://` do seu portal de estudos e `chrome_profile` (ex.: `Default`).
- `presenca_configurar.peer_hint`: parte do nome do seu celular na Tailscale (ex.: `MeuCelular`).
- Mantenha `"host": "127.0.0.1"` e `"port": 8765`.

### 2. Criar ambiente virtual (opcional) e gerar o token

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe bridge\server.py
```

Na primeira execução, se `token.txt` ainda não existir na raiz do projeto, o `server.py` gera automaticamente um token criptográfico forte (`secrets.token_urlsafe(32)`) em `token.txt`. **Nunca compartilhe nem versione `token.txt`.**

### 3. Testar localmente

Com `bridge\server.py` rodando, abra outro terminal PowerShell e execute:

```powershell
.\scripts\testar-local.ps1
```

Abra `http://127.0.0.1:8765/painel` no navegador, cole o token de `token.txt` na tela de acesso e salve apenas no navegador.

### 4. Iniciar automaticamente no logon do Windows (opcional)

```powershell
.\scripts\instalar-inicializacao.ps1
```

Isso registra a tarefa agendada **Chulapito PC Bridge** no usuário atual usando a `.venv` (ou o Python instalado).

---

## Como acessar pelo celular na rede privada (Tailscale)

1. Instale e autentique o [Tailscale](https://tailscale.com/) no PC e no celular com a mesma conta.
2. Habilite o recurso **Serve** no painel administrativo da sua tailnet.
3. Com `bridge\server.py` rodando em `http://127.0.0.1:8765`, publique via HTTPS privado:

```powershell
tailscale serve --bg --https=443 http://127.0.0.1:8765
tailscale serve status
```

Confirme que aparece **`(tailnet only)`** — nunca use `tailscale funnel`.

4. No celular conectado à Tailscale, acesse:
   `https://seu-pc.sua-rede.ts.net/painel`
5. Para instalar como app (PWA):
   - **Android (Chrome)**: menu `⋮` → **Adicionar à tela inicial / Instalar app**.
   - **iPhone (Safari)**: botão **Compartilhar** → **Adicionar à Tela de Início**.
   - **Windows (Chrome/Edge)**: ícone de instalar na barra de endereço.

---

## Lista de comandos e cenas

| Categoria | Comandos fixos (`config.json`) |
| --- | --- |
| **Cenas e modos** | `modo_cinema`, `sair_modo_cinema`, `modo_dormir`, `cancelar_modo_dormir`, `modo_jogo`, `modo_jogo_celular`, `modo_estudo`, `desfazer_ultimo_modo` |
| **Streaming (2º monitor)** | `abrir_youtube`, `abrir_prime_video_app`, `abrir_crunchyroll`, `abrir_video`, `abrir_video_do_celular` (somente `youtube.com`, `youtu.be`, `primevideo.com`, `crunchyroll.com` em `https://`; YouTube usa tela cheia real do player via `F` e Prime Video é apenas pelo app) |
| **Controle remoto** | `tecla_seta_cima`, `tecla_seta_baixo`, `tecla_seta_esquerda`, `tecla_seta_direita`, `tecla_ok`, `tecla_voltar`, `tecla_voltar_navegador`, `tela_cheia_alternar`, `voltar_10s`, `avancar_10s`, `pular_abertura`, `midia_play_pause`, `midia_proxima`, `midia_anterior` |
| **Volume e brilho** | `volume_definir` (`0`–`100`), `volume_mais`, `volume_menos`, `volume_mudo`, `brilho_minimo`, `brilho_restaurar` |
| **Mouse e teclado** | `mouse_mover` (`dx`/`dy` entre `-60` e `60`), `mouse_tamanho_definir` (acessibilidade oficial do Windows, `1`–`15`), `mouse_cima`, `mouse_baixo`, `mouse_esquerda`, `mouse_direita`, `mouse_clique`, `mouse_clique_direito`, `rolagem_cima`, `rolagem_baixo`, `digitar_texto`, `tecla_esc`, `tecla_enter`, `tecla_espaco`, `tecla_tab`, `tecla_f5` |
| **Apps e jogos** | `abrir_discord`, `abrir_steam`, `abrir_spotify`, `abrir_nitrosense`, `abrir_chrome`, `abrir_vscode`, `abrir_antigravity`, `abrir_jogo_steam`, `fechar_janela` |
| **Discord** | `discord_mudo`, `discord_ensurdecer`, `discord_sair_call` *(marcados como indisponíveis sem atalhos globais/OAuth2)* |
| **Enviar ao PC** | `enviar_link`, `enviar_texto`, `clipboard_ler` (e upload via `POST /enviar-arquivo`) |
| **Downloads seguros** | `download_iniciar`, `download_pausar`, `download_retomar`, `download_cancelar`, `download_remover` |
| **Tela e gravação** | `capturar_tela`, `gravacao_iniciar`, `gravacao_parar`, `captura_excluir` |
| **Tela viva, perfis e foco** | `tela_viva_ligar`, `tela_viva_desligar`, `tela_viva_configurar`, `tela_viva_item_salvar`, `tela_viva_item_excluir`, `jogo_perfil_salvar`, `jogo_perfil_excluir`, `modo_foco_iniciar`, `modo_foco_pausar`, `modo_foco_retomar`, `modo_foco_encerrar` |
| **Sistema, avisos e rotinas** | `status`, `bloquear`, `desligar`, `cancelar_desligar`, `reiniciar`, `presenca_configurar`, `backup_criar`, `historico_limpar`, `avisos_configurar`, `rotina_salvar`, `rotina_alternar`, `rotina_excluir` |

---

## Controle remoto e streaming em dois monitores

- **Streaming exclusivo no 2º monitor**: ao abrir YouTube, Prime Video ou Crunchyroll, a ponte fecha educadamente outros streamings rastreados (sem tocar em abas de trabalho/estudo do Chrome), move a nova janela para o monitor secundário, maximiza e ativa tela cheia.
- **Modo só controle**: no topo da página **Controle**, toque em **Modo só controle** para esconder menus e distrações e deixar apenas o controle remoto ampliado; toque em **Sair do modo só controle** (ou pressione `Esc`) para voltar.

---

## Intenções em linguagem natural (`GET /intencoes`)

Com o token `X-Chulapito-Token`, um assistente ou integração pode consultar `GET /intencoes` para mapear pedidos em português para comandos fechados existentes (nenhuma intenção executa fora da lista fechada de `config.json`):

| Grupo | Exemplos | Comando fechado | Confirmação? |
| --- | --- | --- | --- |
| Modos | `"ligar modo cinema"`, `"modo estudo"`, `"desfazer último modo"` | `modo_cinema`, `modo_estudo`, `desfazer_ultimo_modo` | Não |
| Modos críticos | `"ligar modo jogo"`, `"dormir em 30 minutos"` | `modo_jogo`, `modo_dormir` | **Sim** |
| Som e mídia | `"volume 40"`, `"mutar"`, `"pausar"`, `"pular abertura"` | `volume_definir`, `volume_mudo`, `midia_play_pause`, `pular_abertura` | Não |
| Tela e streaming | `"abrir youtube"`, `"tela cheia"`, `"brilho mínimo"`, `"ligar tela viva"` | `abrir_youtube`, `tela_cheia_alternar`, `brilho_minimo`, `tela_viva_ligar` | Não |
| Estudo e foco | `"modo foco 45 minutos"` / `"pausar"`, `"encerrar foco"` | `modo_foco_iniciar` / `pausar` / `encerrar` | Iniciar: **Sim** |
| Saúde e convidado | `"saúde do notebook"`, `"revogar convidado"` | `saude_verificar`, `convidado_revogar` | Não |
| Energia e segurança | `"fechar janela"`, `"sair da call"`, `"bloquear"`, `"desligar"`, `"reiniciar"`, `"limpar histórico"`, `"ligar presença"` | `fechar_janela`, `discord_sair_call`, `bloquear`, `desligar`, `reiniciar`, `historico_limpar`, `presenca_configurar` | **Sim** |

---

## App Android companheiro — Ver no PC (`android/` — v1.5 enxuto)

A pasta [`android/`](android/) traz o código-fonte do app Android nativo **Ver no PC** (**v1.5**, Java puro, sem bibliotecas de terceiros e sem analytics). O app pede **apenas** `INTERNET` e `ACCESS_NETWORK_STATE` e mantém o escopo enxuto:

- **Token criptografado:** salvo uma vez com AES-GCM no `AndroidKeyStore` (`TokenStore.java`), nunca no código; `BridgeClient.java` só aceita `HTTPS` para o host configurado, sem redirecionamentos.
- **Widget 4×2 na tela inicial:** Cinema, Jogo (duplo toque em 5s para confirmar), Estudo, volume (`−`, Mudo, `+`) e Pausar.
- **5 botões nos Controles Rápidos (cortina):** **Ver no PC** (lê a sessão de mídia ativa e envia para `abrir_video_do_celular`), **Modo Cinema**, **Modo Jogo** (pede confirmação), **Bloquear PC** (pede confirmação) e **Transferir cópia** (abre `ClipboardTransferActivity` em foco no Android 14+ para enviar ou trazer texto puro Celular ↔ PC até `2.000` caracteres).
- **Alvo de Compartilhamento (`Compartilhar → Ver no PC`):** envia apenas links `https://` de YouTube (`youtube.com`, `youtu.be`), Prime Video (`primevideo.com`) ou Crunchyroll (`crunchyroll.com`) para `abrir_video_do_celular` abrir no 2º monitor em tela cheia.
- **Compilação local:** consulte [`android/README.md`](android/README.md), troque o host de exemplo `seu-pc.sua-rede.ts.net` em `BridgeClient.java` pelo endereço privado do seu PC na Tailscale e compile com `android/setup-tools.sh` e `android/build.sh` (gerando sua própria chave de assinatura local, nunca versionada).

---

## Limites honestos

- **Acordar de suspensão pelo Wi-Fi / ligar o PC desligado**: mesmo com *Wake on LAN* / *Wake on WLAN* ativos no BIOS, acordar de suspensão pelo Wi-Fi não funcionou de forma confiável no teste real. A função foi removida do painel e da ponte: quando o notebook está dormindo, o painel mostra uma tela amigável (*"Acorde ele no botão de energia ou confira o Tailscale no celular"*) e sai dessa tela sozinho assim que o PC voltar. Para ligar um PC desligado ou acordar à distância, é necessário hardware externo dedicado (como tomada inteligente com *AC Power Recovery* no BIOS).
- **Ventoinha do NitroSense**: o app NitroSense não expõe CLI documentada pública para alternar o perfil de ventoinha sem elevação/WMI proprietário; a ponte abre o NitroSense sem usar cliques frágeis por coordenada.
- **Controle do Discord**: sem armazenar token OAuth2 do Discord ou configurar atalhos globais dedicados no app, não existe forma documentada e segura de mutar/ensurdecer/sair da call nem ler o estado da chamada. Os botões permanecem sinalizados como indisponíveis.
- **Qualidade de vídeo nos streamings**: resolução real (1080p/4K) depende da conta, internet, DRM e preferências do próprio player/serviço; a ponte não faz automação frágil clicando em engrenagens por coordenada.
- **Brilho interno**: utiliza `WmiMonitorBrightness` / `WmiMonitorBrightnessMethods` somente para a tela interna do notebook (nunca apaga a tela nem mexe no brilho do monitor externo). Em desktops sem tela integrada, o recurso reporta indisponibilidade de forma clara.
- **Avisos de chamada no Discord e reunião**: `chamada_discord` detecta uso ativo do microfone pelo Discord (não detecta chamada tocando antes de atender), e `reuniao_comecando` detecta janela aberta de reunião (Meet/Zoom/Teams — não lê lembretes futuros sem OAuth de calendário).
- **Desgaste da bateria e temperatura da CPU sem administrador**: a API `CallNtPowerInformation(5)` entrega carga e capacidade cheia medida em Wh sem elevação, mas o Windows bloqueia a capacidade original de fábrica (`IOCTL_BATTERY_QUERY_INFORMATION`) e alguns sensores de CPU sem permissão de administrador. A página **Saúde** informa `indisponível` com explicação curta — nunca inventa números.
- **App Android enxuto (v1.5)**: notificações em segundo plano, gerenciador de downloads e capturas não ficam mais dentro do APK; todos esses recursos vivem no painel web.
- **Modo convidado**: é um controle remoto simples de vídeo e volume servido pelo endereço privado configurado (Tailscale). Quem usa precisa conseguir alcançar esse endereço; a ponte nunca abre porta pública na internet.
- **Tarefas do Canvas e entregas na Tela viva**: a ponte nunca lê senhas, cookies nem histórico do navegador. Tarefas do Canvas só aparecem se você colar o link somente-leitura do feed `.ics` (HTTPS público, mascarado localmente) ou adicionar manualmente; encomendas (Correios/Shopee/Mercado Livre/Amazon) não possuem API local sem login, então só aparecem quando cadastradas manualmente — nada é inventado.
- **Presença pelo celular**: usa o status do peer na Tailscale comparado à sub-rede Wi-Fi local; se o celular entrar em economia profunda de energia (Android Doze), ficar apenas via relay DERP ou tiver sinal antigo, o estado fica **em dúvida** e **nunca bloqueia** no chute. Ao voltar para casa, nunca desbloqueia sozinho.
- **Baterias de periféricos e fone Bluetooth (Etapa A)**: a leitura Bluetooth via `DEVPKEY_Bluetooth_Battery` mostra o fone em passos aproximados de `~10%` e não expõe a carga do estojo; controles via `XInput` informam apenas faixa aproximada (*vazia/baixa/média/cheia*); a Tailscale não expõe a bateria do celular (o painel usa `navigator.getBattery()` localmente apenas quando o navegador suporta). Se a janela gráfica do Peace Equalizer estiver aberta durante uma troca, o áudio atualiza na hora via Equalizer APO, mas os sliders da janela do Peace só atualizam ao reabrir o app.

---

## Roteiro futuro

- [ ] Suporte opcional a atalhos globais configurados pelo usuário para o Discord.
- [ ] Expandir cobertura de testes automatizados para novos fluxos do painel e app Android.
- [ ] Sincronização direta de comandos adicionais entre a ponte e o app **Ver no PC** (`android/`).

---

## Licença

Distribuído sob a licença **MIT**. Veja [LICENSE](LICENSE) para mais informações.  
Copyright © 2026 **Bernardo Avendanho Duarte**.
