# Relatório do PC

Programa em Python para Windows que monitora o tempo de uso de aplicativos, sessões de jogos, abertura/fechamento de processos, eventos de sistema (desligamentos inesperados/erros) e alterações de arquivos, salvando relatórios diários em JSON e TXT diretamente no Google Drive.

## Funcionalidades

- **Tempo por programa e janela ativa:** Registra o tempo ativo em cada executável e título de janela.
- **Rastreamento de processos:** Monitora abertura, fechamento e duração de programas, jogos e emuladores.
- **Monitoramento de arquivos:** Registra criação, modificação, exclusão e movimentação de arquivos nas pastas configuradas (ignorando arquivos temporários e de cache).
- **Sessões de jogo:** Agrupa o tempo contínuo no executável do jogo configurado, com opção de captura de tela ao encerrar.
- **Diagnóstico do sistema:** Consulta o Log de Eventos do Windows na inicialização para identificar desligamentos inesperados, telas azuis (BugCheck) e falhas recentes de aplicativos.
- **Persistência diária e virada de dia:** Carrega os dados acumulados caso o PC seja reiniciado no mesmo dia e zera os contadores automaticamente à meia-noite.
- **Histórico de navegação (opcional):** Lê visitas do dia no Google Chrome e Microsoft Edge sem bloquear o banco de dados do navegador.

## Privacidade

O script **nunca** registra:
- Teclas digitadas (keylogger)
- Senhas ou credenciais
- Conteúdo interno de arquivos (apenas metadados como nome, diretório, data/hora e tamanho)
- Gravação contínua de tela

## Pré-requisitos

1. **Python 3.10 ou superior** instalado com a opção *"Add Python to PATH"* marcada.
2. **Google Drive para computador** instalado e sincronizando localmente.

## Instalação

1. Clone ou baixe os arquivos para uma pasta local (ex.: `C:\Muse\ponte-pc`).
2. Abra o terminal na pasta e instale as dependências:

   ```bash
   pip install -r requirements.txt
   ```

3. Na primeira execução, o script criará automaticamente um arquivo `config.json` (ou você pode copiar `config.example.json` para `config.json`) para personalizar suas preferências:
   - `pasta_relatorio`: Deixe `""` para detecção automática do Google Drive ou informe o caminho completo.
   - `pastas_observadas`: Lista de diretórios monitorados para alterações de arquivos.
   - `jogo_exe`: Nome do executável principal do jogo (ex.: `PBZ.exe`).
   - `historico_navegador`: `true` ou `false` para incluir sites visitados no Chrome/Edge.
   - `print_jogo`: `true` ou `false` para capturar print ao encerrar o jogo.
   - `processos_ignorados_extras`: Lista de executáveis adicionais que você deseja ocultar do relatório.

## Como Executar

- **Modo visível (para testes):** Dê dois cliques em `iniciar.bat`. Pressione `Ctrl+C` para encerrar e salvar o relatório final.
- **Modo em segundo plano:** Dê dois cliques em `iniciar-oculto.vbs`.
- **Iniciar automaticamente com o Windows:** Execute `instalar-inicio.bat`. Ele localizará o `pythonw.exe` automaticamente e criará o atalho na pasta Inicializar (`shell:startup`).

## Arquivos Gerados

Na pasta `Muse - Relatorio PC` dentro do seu Google Drive:

- `relatorio-AAAA-MM-DD.json` — Dados estruturados completos do dia.
- `resumo-AAAA-MM-DD.txt` — Resumo legível em texto simples.
- `status.txt` — Data/hora da última atualização e totais rápidos.
- `print-jogo-HHMM.png` — Captura de tela (apenas se `print_jogo` estiver ativado).
