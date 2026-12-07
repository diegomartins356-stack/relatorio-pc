"""Ponto de entrada: sobe as threads e o loop principal."""
import os
import sys
import threading
import time
from datetime import datetime

from .collectors import (
    ERRO_WIN32,
    TEM_WIN32,
    amostrador,
    carregar_programas_conhecidos,
    rastreador_processos,
)
from .config import CFG, PASTAS_OBSERVADAS, descobrir_pasta_relatorio
from .io_utils import escrever_atomico, log
from .reports import escrever_relatorio, gerar_resumo_semanal
from .state import Estado, carregar_estado_hoje
from .watcher import (
    TEM_WATCHDOG,
    ManipuladorArquivos,
    Observer,
    pastas_programas_observadas,
)
from .win_api import verificar_desligamento_anterior

def escritor(estado, pasta, parar):
    """Escreve o relatório diário a cada 60s e atualiza o semanal a cada 30 min."""
    ciclos = 0
    while not parar.is_set():
        try:
            escrever_relatorio(estado, pasta)
            ciclos += 1
            if ciclos >= 30:
                gerar_resumo_semanal(pasta)
                ciclos = 0
        except Exception as erro:
            log.error("erro ao escrever relatorio: %s", erro)
        parar.wait(60)

def main():
    if sys.platform != "win32":
        log.error("Este script foi feito para Windows.")
        return 1
    if not TEM_WIN32:
        log.error("Faltam bibliotecas. Instale com:")
        log.error("    pip install -r requirements.txt")
        log.error("Detalhe: %s", ERRO_WIN32)
        return 1

    pasta = descobrir_pasta_relatorio()
    pasta.mkdir(parents=True, exist_ok=True)

    sistema = verificar_desligamento_anterior(pasta)
    try:
        escrever_atomico(
            pasta / "rodando.flag",
            datetime.now().isoformat(timespec="seconds"),
        )
    except Exception:
        pass

    estado = Estado()
    estado.sistema = sistema
    estado.programas_conhecidos = carregar_programas_conhecidos()
    carregar_estado_hoje(estado, pasta)
    gerar_resumo_semanal(pasta)
    parar = threading.Event()
    pastas_programas = pastas_programas_observadas()

    observadores = []
    if TEM_WATCHDOG:
        for caminho in PASTAS_OBSERVADAS:
            if not os.path.isdir(caminho):
                log.warning("pasta nao existe, ignorando: %s", caminho)
                continue
            obs = Observer()
            obs.schedule(ManipuladorArquivos(estado, pasta), caminho, recursive=True)
            obs.start()
            observadores.append(obs)
        for caminho in pastas_programas:
            if not os.path.isdir(caminho):
                log.warning("pasta nao existe, ignorando: %s", caminho)
                continue
            obs = Observer()
            obs.schedule(ManipuladorArquivos(estado, pasta), caminho, recursive=True)
            obs.start()
            observadores.append(obs)
    else:
        log.warning("watchdog nao instalado: arquivos nao serao observados.")
        log.warning("        Rode: pip install watchdog")

    t_amostra = threading.Thread(
        target=amostrador, args=(estado, pasta, parar), daemon=True
    )
    t_amostra.start()
    t_processos = threading.Thread(
        target=rastreador_processos, args=(estado, parar), daemon=True
    )
    t_processos.start()
    t_escrita = threading.Thread(
        target=escritor, args=(estado, pasta, parar), daemon=True
    )
    t_escrita.start()

    log.info("Relatorio do PC rodando. Pressione Ctrl+C para parar.")
    log.info("Relatorios em: %s", pasta)
    log.info("Deteccao de ociosidade: %s min sem interacao", CFG['tempo_ocioso_minutos'])
    log.info("Monitorando programas, categorias, hardware, jogo e arquivos em:")
    for caminho in PASTAS_OBSERVADAS:
        log.info("  - %s", caminho)
    for caminho in pastas_programas:
        log.info("  - %s (programas)", caminho)
    log.info("Desligamento anterior: %s", sistema.get('descricao', 'sem dados'))
    log.info("Nunca registra tecla digitada, senha ou conteudo de arquivo.")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        log.info("\nParando... escrevendo relatorio final.")
    parar.set()
    for obs in observadores:
        obs.stop()
        obs.join()
    t_amostra.join()
    t_processos.join()
    t_escrita.join()
    try:
        escrever_relatorio(estado, pasta)
        gerar_resumo_semanal(pasta)
    except Exception as erro:
        log.error("erro no relatorio final: %s", erro)
    try:
        (pasta / "rodando.flag").unlink(missing_ok=True)
    except Exception:
        pass
    log.info("Pronto. Relatorio final salvo.")
    return 0
