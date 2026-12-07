"""Escrita atômica e log rotativo do Ponte PC."""
import logging
import os
import sys
import tempfile
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

DIRETORIO_LOG = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "PontePC"
ARQUIVO_LOG = DIRETORIO_LOG / "ponte_pc.log"

def _configurar_log():
    """Cria o log rotativo em arquivo e, quando existe, espelha no console.

    Rodando com pythonw.exe não há console nem stderr, então o arquivo de
    log é a única forma de enxergar um erro depois que ele aconteceu.
    """
    logger = logging.getLogger("ponte_pc")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if logger.handlers:
        return logger
    formato = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    try:
        DIRETORIO_LOG.mkdir(parents=True, exist_ok=True)
        arquivo = RotatingFileHandler(
            ARQUIVO_LOG, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        arquivo.setFormatter(formato)
        logger.addHandler(arquivo)
    except Exception:
        pass
    if sys.stderr is not None:
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(console)
    return logger

log = _configurar_log()

def escrever_atomico(destino, conteudo, encoding="utf-8", tentativas=5):
    """Grava um arquivo de forma atômica, tolerante a bloqueios do Drive.

    Escreve num temporário na MESMA pasta do destino, força a descida para
    o disco com flush + os.fsync e só então troca com os.replace, que no
    Windows é atômico. Se o Google Drive (ou o antivírus) segurar o arquivo
    por um instante, a troca é repetida algumas vezes.
    """
    destino = Path(destino)
    dados = conteudo.encode(encoding) if isinstance(conteudo, str) else conteudo
    ultimo_erro = None
    for tentativa in range(1, tentativas + 1):
        temporario = None
        try:
            destino.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=str(destino.parent),
                prefix=f".{destino.name}.",
                suffix=".tmp",
                delete=False,
            ) as arquivo:
                temporario = arquivo.name
                arquivo.write(dados)
                arquivo.flush()
                os.fsync(arquivo.fileno())
            os.replace(temporario, destino)
            return True
        except OSError as erro:
            ultimo_erro = erro
            if temporario:
                try:
                    os.unlink(temporario)
                except OSError:
                    pass
            if tentativa < tentativas:
                time.sleep(0.5 * tentativa)
    log.error(
        "nao consegui gravar %s apos %d tentativas: %s",
        destino,
        tentativas,
        ultimo_erro,
    )
    return False
