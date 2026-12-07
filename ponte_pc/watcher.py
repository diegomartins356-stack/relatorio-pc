"""Monitoramento de arquivos com watchdog."""
import os
import time
from datetime import datetime
from pathlib import Path

from .config import (
    DEBOUNCE_SEGUNDOS,
    DEBOUNCE_TTL_SEGUNDOS,
    EXTENSOES_IGNORADAS,
    PASTAS_IGNORADAS,
    PASTAS_PROGRAMAS,
    PASTAS_PROGRAMAS_SISTEMA,
)
from .io_utils import log

try:
    from watchdog.events import FileSystemEventHandler
    from watchdog.observers import Observer
    TEM_WATCHDOG = True
except ImportError:
    TEM_WATCHDOG = False
    Observer = None

    class FileSystemEventHandler:  # permite importar o pacote sem watchdog
        """Fallback vazio para quando o watchdog não está instalado."""

        def __init__(self):
            pass

class ManipuladorArquivos(FileSystemEventHandler):
    """Anota arquivos criados, modificados, apagados e movidos."""

    def __init__(self, estado, pasta_relatorio):
        super().__init__()
        self.estado = estado
        self.pasta_relatorio = Path(pasta_relatorio).resolve()
        self.ultimo_evento = {}
        self._ultima_limpeza = 0.0

    def _ignorar(self, caminho):
        p = Path(caminho)
        if set(p.parts) & PASTAS_IGNORADAS:
            return True
        if p.suffix.lower() in EXTENSOES_IGNORADAS:
            return True
        try:
            if p.resolve().is_relative_to(self.pasta_relatorio):
                return True
        except (OSError, ValueError):
            pass
        return False

    def _registrar(self, tipo, caminho, destino=None):
        if self._ignorar(caminho):
            return
        agora = time.time()
        # Debounce com expiração: sem a limpeza, este dicionário guardaria
        # um par (tipo, caminho) para cada arquivo tocado o dia inteiro.
        if agora - self._ultima_limpeza >= DEBOUNCE_TTL_SEGUNDOS:
            limite = agora - DEBOUNCE_TTL_SEGUNDOS
            for chave_antiga, quando in list(self.ultimo_evento.items()):
                if quando < limite:
                    del self.ultimo_evento[chave_antiga]
            self._ultima_limpeza = agora
        chave = (tipo, caminho)
        if agora - self.ultimo_evento.get(chave, 0) < DEBOUNCE_SEGUNDOS:
            return
        self.ultimo_evento[chave] = agora
        if len(self.ultimo_evento) > 5000:
            # Rajada anormal (update grande): abre mão do debounce por um
            # instante para não estourar a RAM.
            self.ultimo_evento.clear()
            self._ultima_limpeza = agora
        tamanho_kb = None
        try:
            if os.path.isfile(caminho):
                tamanho_kb = round(os.path.getsize(caminho) / 1024, 1)
        except Exception:
            pass
        evento = {
            "hora": datetime.now().isoformat(timespec="seconds"),
            "tipo": tipo,
            "arquivo": os.path.basename(caminho),
            "pasta": os.path.dirname(caminho),
            "tamanho_kb": tamanho_kb,
        }
        if destino:
            evento["destino"] = destino
        with self.estado.trava:
            self.estado.eventos_arquivo.append(evento)
            self.estado.podar_memoria()

    def on_created(self, event):
        self._registrar("criado", event.src_path)

    def on_modified(self, event):
        if event.is_directory:
            return
        self._registrar("modificado", event.src_path)

    def on_deleted(self, event):
        self._registrar("apagado", event.src_path)

    def on_moved(self, event):
        self._registrar("movido", event.src_path, event.dest_path)

def pastas_programas_observadas():
    """Pastas de programas que valem observar com o watchdog.

    Program Files e Program Files (x86) ficam de fora: durante updates de
    aplicativos elas geram milhares de eventos por segundo, com custo alto
    de CPU e SSD e ganho quase nulo no relatório.
    """
    pastas = []
    for caminho in PASTAS_PROGRAMAS:
        try:
            normalizado = str(Path(caminho).resolve()).lower().rstrip("\\")
        except OSError:
            normalizado = str(caminho).lower().rstrip("\\")
        if normalizado in PASTAS_PROGRAMAS_SISTEMA:
            log.info(
                "pasta de programas do sistema nao monitorada: %s", caminho
            )
            continue
        pastas.append(caminho)
    return pastas
