# Relatório do PC

Agente de monitoramento local em Python para Windows que registra tempo ativo de aplicativos, detecção de ociosidade (AFK), categorias de atividade, sessões de jogos, telemetria de hardware, logs de sistema e alterações de arquivos, salvando relatórios diários e semanais no Google Drive. Também mostra os sites mais visitados, detecta programas novos e processos suspeitos, e alerta sobre sites impróprios.

## Funcionalidades

- **Tempo ativo e detecção de ociosidade (AFK):** Contabiliza o tempo em cada janela ativa e pausa automaticamente quando você fica longe do teclado/mouse (via API nativa `GetLastInputInfo` do Windows), separando tempo produtivo de tempo ocioso.
- **Categorização automática:** Agrupa o tempo gasto por área (*Desenvolvimento & Estudos*, *Trabalho & Escritório*, *Jogos & Emuladores*, *Navegação & Mídia*) com mapeamento personalizável.
- **Rastreamento de processos:** Monitora abertura, fechamento e duração de programas, jogos e emuladores.
- **Monitoramento de arquivos:** Registra criação, modificação, exclusão e movimentação de arquivos nas pastas configuradas (ignorando temporários e caches).
- **Sessões de jogo:** Agrupa o tempo contínuo no executável do jogo configurado, com opção de captura de tela ao encerrar.
- **Telemetria de hardware e diagnóstico:** Monitora picos de uso de memória RAM, espaço livre no disco `C:\` e consulta o Log de Eventos do Windows para identificar desligamentos inesperados, telas azuis (BugCheck) e falhas de aplicativos.
- **Persistência diária, reset à meia-noite e resumo semanal:** Carrega os dados acumulados ao reiniciar o PC no mesmo dia, zera os contadores automaticamente à meia-noite e consolida os últimos 7 dias em `resumo-semanal.txt`.
- **Histórico de navegação (opcional):** Lê visitas do dia no Google Chrome e Microsoft Edge sem bloquear o banco de dados do navegador.
- **Sites mais visitados e alerta de sites:** Lista os 10 sites mais visitados do dia e marca os que casam com a lista de palavras de alerta (`palavras_sites_alerta` no `config.json`), por palavra inteira no título ou no endereço.
- **Primeira e última atividade:** Registra a primeira e a última atividade do dia e o tempo total de tela.
- **Programas novos:** Detecta executáveis que nunca rodaram antes (lista persistida em `programas_conhecidos.json`) e os marca no resumo.
- **Processos suspeitos:** Marca processos rodando de pasta temporária ou Downloads, nomes conhecidos de mineração e processos do sistema fora do caminho legítimo do Windows. É uma checagem simples por nome e caminho e não substitui antivírus.
- **Janelas mais usadas:** Mostra as 10 janelas com mais tempo na tela, com o título e a duração de cada uma.

## Privacidade

O script **nunca** registra:
- Teclas digitadas (keylogger)
- Senhas ou credenciais
- Conteúdo interno de arquivos (apenas metadados como nome, diretório, data/hora e tamanho)
- Gravação contínua de tela

## Arquitetura (v0.1.0)

O `relatorio_pc.py` é um entrypoint fino: chama `ponte_pc.cli.main()`, então
`iniciar.bat`, `iniciar-oculto.vbs` e os atalhos antigos do Windows continuam
funcionando sem alteração.

| Módulo | Responsabilidade |
|---|---|
| `ponte_pc/config.py` | `config.json`, validação de tipos/faixas, constantes e categorias |
| `ponte_pc/io_utils.py` | `escrever_atomico()` (temporário + `fsync` + `os.replace`) e log rotativo |
| `ponte_pc/win_api.py` | `GetTickCount64`/`GetLastInputInfo`, ociosidade e Event Log |
| `ponte_pc/state.py` | classe `Estado`, limites de memória e virada do dia |
| `ponte_pc/collectors.py` | processos, histórico de navegador, hardware e amostrador |
| `ponte_pc/watcher.py` | watchdog com debounce e pastas observadas |
| `ponte_pc/reports.py` | relatórios diário/semanal (JSON e TXT) e `status.txt` |
| `ponte_pc/cli.py` | threads, encerramento e loop principal |

Instalação como pacote (inclui o `pytest` para os testes):

```bash
pip install -e ".[dev]"
python -m pytest
```

## Pré-requisitos

1. **Python 3.10 ou superior** instalado com a opção *"Add Python to PATH"* marcada.
2. **Google Drive para computador** instalado e sincronizando localmente.

## Instalação

1. Clone ou baixe os arquivos para uma pasta local (ex.: `C:\RelatorioPC`).
2. Abra o terminal na pasta e instale as dependências:

   ```bash
   pip install -r requirements.txt
   ```

3. Na primeira execução, o script criará automaticamente um arquivo `config.json` (ou você pode copiar `config.example.json` para `config.json`) para personalizar suas preferências:
   - `tempo_ocioso_minutos`: Minutos sem interação até considerar o PC ocioso (padrão: `5`).
   - `pasta_relatorio`: Deixe `""` para detecção automática do Google Drive ou informe o caminho completo.
   - `pastas_observadas`: Lista de diretórios monitorados para alterações de arquivos.
   - `jogo_exe`: Nome do executável principal do jogo (ex.: `SeuJogo.exe`).
   - `historico_navegador`: Vem desligado (`false`); coloque `true` para registrar os sites visitados no Chrome e no Edge.
   - `palavras_sites_alerta`: Lista de palavras que disparam o alerta de sites (conteúdo adulto e apostas). O casamento é por palavra inteira no título ou no endereço do site.
   - `alerta_ram_percentual` e `alerta_disco_gb`: Limites para alertas preventivos de hardware.
   - `categorias`: Dicionário que associa cada categoria aos seus respectivos executáveis.
   - `processos_ignorados_extras`: Lista de executáveis adicionais que você deseja ocultar do relatório.

## Como Executar

- **Modo visível (para testes):** Dê dois cliques em `iniciar.bat`. Pressione `Ctrl+C` para encerrar e salvar o relatório final.
- **Modo em segundo plano:** Dê dois cliques em `iniciar-oculto.vbs`.
- **Iniciar automaticamente com o Windows:** Execute `instalar-inicio.bat`. Ele localizará o `pythonw.exe` automaticamente e criará o atalho na pasta Inicializar (`shell:startup`).

## Arquivos Gerados

Na pasta `Relatorio PC` dentro do seu Google Drive:

- `relatorio-AAAA-MM-DD.json` — Dados estruturados completos do dia.
- `resumo-AAAA-MM-DD.txt` — Resumo legível em texto simples.
- `relatorio-semanal.json` e `resumo-semanal.txt` — Consolidado automático dos últimos 7 dias.
- `status.txt` — Data/hora da última atualização e totais rápidos.
- `print-jogo-HHMM.png` — Captura de tela (apenas se `print_jogo` estiver ativado).

## Exemplo de Saída (`resumo-AAAA-MM-DD.txt`)

```text
Relatorio do PC — 2026-12-06
Gerado as 22:30
Tempo ativo: 4h 45min | Tempo ocioso (AFK): 38min
Primeira atividade: 09:12, ultima atividade: 22:28, tempo total de tela: 4h 45min

Tempo por categoria:
  - Desenvolvimento & Estudos: 2h 15min
  - Jogos & Emuladores: 1h 40min
  - Navegação & Mídia: 50min

Tempo por programa:
  - Code.exe: 1h 45min
  - SeuJogo.exe: 1h 40min
  - msedge.exe: 50min
  - WindowsTerminal.exe: 30min

Janelas mais usadas:
  - Seu Jogo (SeuJogo.exe): 1h 40min
  - Projeto - Visual Studio Code (Code.exe): 1h 30min

Programas novos hoje:
  - Nenhum programa novo hoje.

Sites mais visitados:
  - github.com: 42
  - stackoverflow.com: 18

Saude do Hardware & Sistema:
  - RAM atual: 62.4% | Pico hoje: 78.1% (as 20:14)
  - Disco C: 142.5 GB livres de 476.0 GB
  - Desligamento anterior: Desligamento normal.
```
