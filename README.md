# Chulapito PC Bridge

[![Testes](https://github.com/Avendanho/chulapito-pc-bridge/actions/workflows/tests.yml/badge.svg)](https://github.com/Avendanho/chulapito-pc-bridge/actions/workflows/tests.yml)
![Windows 10/11](https://img.shields.io/badge/Windows-10%20%7C%2011%20x64-blue)
![Rede privada](https://img.shields.io/badge/Acesso-Rede%20privada%20Tailscale-green)
![Licença MIT](https://img.shields.io/badge/Licen%C3%A7a-MIT-lightgrey)

**English version:** [README.en.md](README.en.md)

Controle seu notebook ou PC Windows pelo celular em poucos minutos — volume, streaming em dois monitores, jogos da Steam, arquivos, capturas, áudio e saúde do computador — tudo dentro da sua **rede privada**, sem conta em nuvem e sem abrir portas na internet.

| Início no celular | Início no desktop |
| :---: | :---: |
| ![Início enxuto no celular](docs/imagens/reorg-inicio-celular.png) | ![Início enxuto no desktop](docs/imagens/reorg-inicio-desktop.png) |

---

## Comece em 3 passos

Você **não** precisa instalar Python, editar arquivo de configuração nem entender de porta ou rede.

### 1. Baixe o pacote único para Windows
Acesse a página de [**Releases no GitHub**](https://github.com/Avendanho/chulapito-pc-bridge/releases/latest) e baixe:
- **`ChulapitoPCBridge-Setup-2.2.1-Windows-x64.exe`** *(recomendado — já traz tudo embutido: Python 3.12 oficial assinado pela PSF e helper nativo H.264 + áudio WASAPI loopback do Espelho)*
- Confira o arquivo `SHA256SUMS.txt` se quiser validar a integridade.

> **Sobre o aviso do Windows (SmartScreen):** como este projeto é gratuito e não usa certificado pago de assinatura de código, o Windows pode mostrar *"O Windows protegeu o computador"*. Clique em **Mais informações → Executar assim mesmo**. O instalador não pede permissão de administrador.

### 2. Execute o instalador guiado
O instalador em português simples:
- confere o espaço e o sistema do notebook;
- instala a ponte em `%LOCALAPPDATA%\ChulapitoPCBridge`;
- cria sua chave privada automaticamente (sem mostrar segredo em log);
- deixa a ponte iniciando sozinha ao ligar o Windows (sem janela preta);
- testa se respondeu e abre o **Assistente inicial em 5 passos** no navegador.

### 3. Conecte seu celular (QR Code)
No passo final do assistente:
- conecte o notebook e o celular no **Tailscale** gratuito (mesma conta) — o painel oferece botão de 1 clique para liberar o endereço privado;
- aponte a câmera do celular para o **QR Code** na tela — o celular conecta sem precisar digitar a chave;
- *(opcional)* toque em **Adicionar à tela inicial** no Chrome (Android) ou Safari (iPhone) para usar como aplicativo.

| Assistente no notebook | QR Code para celular | Diagnóstico em 1 toque | Convite de convidado (QR) |
| :---: | :---: | :---: | :---: |
| ![Assistente de primeira configuração](docs/imagens/onboarding-assistente-desktop.png) | ![Conectar celular via QR Code](docs/imagens/onboarding-assistente-celular.png) | ![Diagnóstico em 1 botão](docs/imagens/onboarding-diagnostico-celular.png) | ![Convite de convidado com QR](docs/imagens/onboarding-convidado-qr-celular.png) |

---

## Requisitos mínimos honestos

- **Windows 10 ou Windows 11 (64 bits)**
- **~120 MB livres** em disco
- **Conta gratuita no [Tailscale](https://tailscale.com/download)** para acessar pelo celular fora do computador (opcional se usar só no próprio PC)
- Nenhuma assinatura paga, nenhum servidor na nuvem e **nenhuma permissão de administrador** necessária para uso diário

---

## O que já vem incluído vs. o que é opcional

| Componente | Status | Para que serve |
| :--- | :---: | :--- |
| **Pacote Windows (`Setup.exe`)** | Incluído | Tudo que a ponte precisa (Python 3.12 Embeddable oficial + ponte + painel web + helper nativo H.264) |
| **Espelho em tempo real (`Espelho`)** | Incluído | Ver e controlar Notebook, 2º monitor ou Os dois lado a lado direto no navegador (áudio WASAPI loopback opcional) |
| **Replay / Clipe instantâneo (30s/60s)** | Incluído | Anel H.264 em RAM (limite 48 MB) com muxer MP4 *Fast-Start* nativo |
| **Tela de apoio (`#apoio`)** | Incluído | Painel OLED `#000000` em paisagem com relógio, Spotify, tarefas, status do PC e Wake Lock |
| **Celular como webcam (`OBS`)** | Opcional | Opt-in explícito com indicador nos dois lados (requer câmera virtual no Windows) |
| **Resumo de tela local (OCR + LLM)** | Incluído / Opcional | Windows OCR `pt-BR` nativo + suporte opcional a Ollama / LM Studio em `127.0.0.1` |
| **Painel Web instalável (PWA)** | Incluído (recomendado) | 100% das funções no celular e PC, sem loja de apps |
| **Convite de convidado (QR)** | Incluído | Controle temporário só de volume e mídia, sem instalar nada |
| **Atualizador com backup e rollback** | Incluído | Atualiza o pacote inteiro em 1 clique e volta sozinho se algo falhar |
| **App Android enxuto (`Ver no PC`)** | Opcional | Somente widget 4×2 na tela inicial, botões na cortina e atalho de envio |
| **Equalizer APO / Peace** | Opcional | Perfis de equalizador (ex.: Soundcore P40i) — detectado automaticamente |
| **Sunshine + Moonlight** | Opcional | Transmitir a tela de jogos para o celular |
| **NVIDIA `nvidia-smi`** | Opcional | Temperatura e uso de GPU — detectado automaticamente |

---

## Segurança em linguagem simples

- **Só na sua rede privada:** a ponte escuta apenas dentro do próprio notebook (`127.0.0.1`) e é acessada pelo celular exclusivamente através do seu Tailscale privado (`HTTPS`). Nenhuma porta é aberta na internet e tráfego `Tailscale Funnel` é bloqueado globalmente (`403`).
- **Chave privada protegida:** gerada automaticamente na instalação com permissão exclusiva do seu usuário no Windows (`token.txt`). Nunca vai para logs, backups, URL ou QR Code.
- **Pareamento seguro por QR:** o QR Code usa um código temporário de uso único (3 minutos) no fragmento `#parear=` — sua chave fixa nunca aparece em links.
- **Lista fechada de ações:** o painel nunca aceita comandos livres de terminal vindos da rede e não usa `shell=True`. Ações que fecham apps, desligam, reiniciam ou atualizam sempre pedem confirmação.
- **Atualizações verificadas:** o atualizador só aceita pacotes do repositório oficial no GitHub, confere o hash `SHA256SUMS.txt` antes de extrair, faz backup automático e reverte sozinho se a nova versão falhar.
- **Desinstalação limpa:** pelo próprio *Apps e Recursos* do Windows, pergunta se você quer **manter** suas configurações e histórico ou apagar tudo sem deixar arquivos órfãos.

---

## Vitrine do painel (Console Tátil)

| Barra lateral (10 seções) | Drawer com fundo desfocado | Barra de mídia limpa | Som & P40i (desktop claro) |
| :---: | :---: | :---: | :---: |
| ![Barra lateral expandida](docs/imagens/reorg-sidebar-celular.png) | ![Drawer com fundo desfocado](docs/imagens/reorg-drawer-blur-pwa.png) | ![Barra de mídia no celular](docs/imagens/reorg-midia-celular.png) | ![Som e EQ no desktop claro](docs/imagens/reorg-midia-som-desktop.png) |

| Captura com 4 destinos | Modo uma mão (`390px`) | Jogos da Steam | Saúde do notebook |
| :---: | :---: | :---: | :---: |
| ![Captura com destino](docs/imagens/reorg-captura-celular.png) | ![Modo uma mão](docs/imagens/reorg-uma-mao-390.png) | ![Jogos da Steam](docs/imagens/jogos-celular.png) | ![Saúde do notebook](docs/imagens/pc-saude-celular.png) |

---

## Principais funções

- **Assistente inicial em 5 passos** dentro do painel (nome do notebook, detecção automática dos apps instalados, modos prontos, teste seguro e QR Code do celular).
- **Diagnóstico em 1 botão (`Conferir tudo`)**: checa ponte, rede privada, chave, painel, apps, inicialização automática e **Espelho de tela** (7 itens) em português simples, com botão **Resolver** sem códigos técnicos crus.
- **Painel PWA em 12 seções (`chulapito-shell-v27`)** — mobile-first com **barra inferior fixa de 5 destinos** (**Início**, **Espelho**, **Controle**, **Enviar**, **Mais**), folha inferior com todas as seções + busca + **Modo uma mão (Normal / Esquerda / Direita)**, suporte ao botão **Voltar** do Android, tokens **WCAG 2.2 AA**, alvos `>= 48x48px` com `gap >= 8px`, campos `>= 16px`, guarda contra clique acidental ao rolar, lazy-load no boot e barra lateral retrátil intacta no desktop.
- **Correções do Espelho (`v2.2.1`):**
  - Corrigido envio de `stream_ticket` real no WebSocket (desempacotando `sendCommand().data`), eliminada a flag `CAPTUREBLT` que fazia o cursor piscar a 30 Hz no Windows, corrigido `OverflowError` x64 no indicador, parser SPS Annex-B dinâmico (`avc1.42C01F`/`avc1.42C028`), trava de primeiro keyframe, fallback automático para **JPEG compatível**, reconexão controlada (até 3 tentativas) e diagnóstico por etapa sem conteúdo da tela.
  - **Medido ao vivo via `Tailscale Serve` HTTPS:** `1280x720` → **`22,3 fps`**, TTFF **`209–304 ms`** (Chrome real decodificando `44/44` quadros), `1920x1080` → **`22,6 fps`**, fallback JPEG → **`25,4 fps`**, `0` processos órfãos após 10 ciclos abrir/fechar.
- **Recursos da `v2.2.0` mantidos (PS5 removido na `v2.2.1`):** áudio WASAPI loopback opcional no Espelho, Replay (30s/60s) em RAM com muxer MP4 *Fast-Start*, celular como webcam opcional, Tela de apoio OLED (`#apoio`), clipboard de imagem 2 vias, upload com destino escolhido, layouts de janelas, DDC/CI do monitor externo (sem `VCP 0x60`), downloads da Steam ao vivo, Aba viajante, resumo de tela local (Windows OCR `pt-BR` + LLM local `127.0.0.1` opcional), alertas de saúde configuráveis, sugestão de chegada e gatilhos BT/NFC (`#acao=<id>`).

| Início mobile (`412px`) | Menu Mais (sheet) | Espelho (paisagem) | Áudio, Replay e Webcam |
| :---: | :---: | :---: | :---: |
| ![Início mobile](docs/imagens/v221-mobile-inicio.png) | ![Menu completo bottom sheet](docs/imagens/v221-mobile-mais-sheet.png) | ![Espelho em paisagem](docs/imagens/v221-mobile-espelho-paisagem.png) | ![Áudio, Replay e Webcam no Espelho](docs/imagens/v22-espelho-audio-replay.png) |
- **Espelho em tempo real dos dois monitores (`v2.1.0`)**:
  - Escolha **Notebook**, **2º monitor** ou **Os dois** lado a lado respeitando o layout real do Windows e DPI misto;
  - Abre sempre em **Somente olhar** (bloqueado no servidor com `403`); em **Controlar**, oferece clique, clique direito por toque longo, arrasto (soltura automática ao desconectar/ocioso), rolagem de 2 dedos, zoom por pinça local, tela cheia e teclado virtual de lista fechada;
  - Pipeline nativo H.264 (Windows Media Foundation MFT, fallback JPEG) + WebSocket RFC 6455 pelo mesmo túnel Tailscale Serve (zero regras de firewall, zero novas portas) + WebCodecs `VideoDecoder` no navegador;
  - Qualidade adaptativa (**Automático**, **Leve 480p**, **Equilibrado 720p**, **Nítido 1080p**), indicador visível no notebook excluído da captura (`WDA_EXCLUDEFROMCAPTURE`), pausa automática em tela de bloqueio / UAC, ticket único de 60s em RAM (nunca token na URL), convidado bloqueado (`401`/`403`) e histórico sem quadros, textos ou títulos;
  - **Medido em RTX 3050 real (Windows 11, H.264 Encoder MFT síncrono):** `480p` → `11,7 fps` (`0,34 Mbps`), `720p` → `18,9 fps` (`0,37 Mbps`, 1º quadro `318 ms`), `1080p` → `15,4 fps` (`0,71 Mbps`).

| Celular (Somente olhar) | Celular (Controlar + teclado) | Desktop (Os dois monitores) |
| :---: | :---: | :---: |
| ![Espelho somente olhar no celular](docs/imagens/espelho-celular-olhar.png) | ![Espelho controlando com teclado virtual](docs/imagens/espelho-celular-controlar-teclado.png) | ![Espelho com os dois monitores no desktop](docs/imagens/espelho-desktop-dois-monitores.png) |
- **Modos e cenas**: Cinema (brilho interno mínimo seguro sem apagar a tela), Jogo, Estudo, Foco com timer e Modo dormir programável.
- **Streaming em dois monitores**: YouTube, Prime Video (app) e Crunchyroll abrem no 2º monitor em tela cheia, mantendo apenas um streaming aberto por vez sem fechar abas de trabalho.
- **Áudio e baterias**: troca de saída de som, mudo global de microfone, mixer por aplicativo, perfis de EQ no Peace/Equalizer APO (`Device: {<GUID>}` com CRLF, isolado do microfone) e painel de baterias.
- **Troca celular ↔ PC**: área de transferência em dois sentidos, downloads seguros (`HTTPS`, anti-SSRF, bloqueio de executáveis), capturas rápidas com 4 destinos e gravação H.264 curta.
- **Acesso convidado temporário**: link ou QR Code exclusivo para volume e mídia, revogável a qualquer momento.

---

## Limites honestos

- **Aviso do SmartScreen:** sem certificado pago, o Windows mostra o aviso de editor desconhecido na primeira execução do `Setup.exe`.
- **Jogos competitivos no Espelho:** o Espelho é feito para desktop remoto, suporte e uso casual. Para jogos em 60 fps com latência mínima, prefira Sunshine + Moonlight (o painel avisa quando o Sunshine está ativo).
- **Telas protegidas do Windows:** tela de bloqueio e janelas UAC não podem ser capturadas sem elevação; o Espelho pausa automaticamente com aviso claro até você desbloquear no notebook.
- **Acordar por Wi-Fi:** não há botão de acordar pela rede porque muitos notebooks Windows (mesmo com WoL/WoWLAN ativos na BIOS) não respondem de forma confiável fora do cabo. Se o notebook estiver dormindo, o painel mostra tela amigável e volta sozinho assim que você acordá-lo.
- **Desinstalação não mexe em `Downloads\Chulapito`:** seus arquivos baixados e capturas pessoais ficam seguros lá.
- **Monitor externo / DDC/CI:** a ponte não envia comando de troca de entrada (`VCP 0x60`). Se o monitor externo estiver atrás de um switch HDMI que bloqueia DDC/CI, o painel informa com honestidade e não finge controle.
- **Câmera do celular e IA local:** ambos são opcionais; aparecer em chamadas (Discord/Meet) requer câmera virtual instalada no Windows (ex.: OBS Virtual Camera), e sem Ollama/LM Studio local em `127.0.0.1` o resumo usa apenas Windows OCR `pt-BR`.
- **Discord:** por segurança, a ponte não guarda senha nem token do Discord; o controle depende de atalhos globais configurados no próprio app.
- **Desgaste de bateria e temperatura de CPU:** alguns notebooks só liberam esses números em leitura completa dependendo do driver/BIOS; quando indisponível, o painel informa com honestidade.

---

## Para desenvolvedores / modo avançado

Se você quer rodar pelo código-fonte, auditar ou contribuir:

```powershell
# Clonar e rodar direto com Python 3.10+ (100% stdlib, sem pip!)
git clone https://github.com/Avendanho/chulapito-pc-bridge.git
cd chulapito-pc-bridge
python bridge\server.py --open-setup
```

Na primeira execução, `config.json` e `token.txt` são criados automaticamente a partir de `config.example.json` (com `onboarding_concluido: false`). Instalações antigas sem essa chave continuam com `onboarding_concluido: true` e nunca são interrompidas.

### Testes e empacotamento local

```powershell
# Rodar todos os testes unitários e de segurança
python -m unittest discover -s tests -v

# Gerar ZIP portátil + Setup.exe nativo (csc.exe) + SHA256SUMS.txt
python scripts\build_release.py --out dist --verify
```

### Estrutura principal

- `bridge/server.py` — servidor HTTP local, lista fechada de comandos, APIs e segurança
- `bridge/onboarding.py` — detecção somente leitura, bootstrap/pareamento em RAM, Tailscale guiado e diagnóstico
- `bridge/updater.py` — atualizador com origens fixas, `SHA256SUMS.txt`, anti-zip-slip e rollback automático
- `bridge/installer.py` / `bridge/launcher.py` — instalador sem UAC (`HKCU\...\Run` + ACL `icacls`), watchdog e desinstalador limpo
- `installer/ChulapitoSetup.cs` — instalador gráfico nativo Windows Forms em português simples (`asInvoker`)
- `scripts/build_release.py` — empacotador reproduzível com Python 3.12.10 Embeddable oficial
- `web/` — painel PWA (`painel.html`, `sw.js`, `manifest.webmanifest`, `convidado.html`, ícones)
- `android/` — código-fonte do app companheiro opcional (sem APK, sem chaves)
- `tests/` — suíte automatizada (`104` testes cobrindo segurança, onboarding, atualizador, rollback, desinstalação, Espelho, correções de H.264/fallback JPEG/ticket e remoção do PS5)
- `docs/arquitetura-e-seguranca.md` — detalhes técnicos de arquitetura e modelo de ameaça

---

## Licença

Distribuído sob a licença [MIT](LICENSE).
