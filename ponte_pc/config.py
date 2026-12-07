"""Configuração, validação e constantes do Ponte PC."""
import json
from pathlib import Path

from .io_utils import escrever_atomico, log

CONFIG_PADRAO = {
    "intervalo_segundos": 10,
    "intervalo_processos": 5,
    "tempo_ocioso_minutos": 5,
    "pasta_relatorio": "",
    "pastas_observadas": [
        str(Path.home() / "Downloads"),
        str(Path.home() / "Documents"),
        str(Path.home() / "Desktop"),
    ],
    "pastas_programas": [
        r"C:\Program Files",
        r"C:\Program Files (x86)",
    ],
    "jogo_exe": "SeuJogo.exe",
    "historico_navegador": False,
    "print_jogo": False,
    "janela_erros_horas": 24,
    "alerta_ram_percentual": 90,
    "alerta_disco_gb": 15,
    "processos_ignorados_extras": [],
    "palavras_sites_alerta": [
        "porno", "porn", "xxx", "xvideos", "pornhub", "redtube",
        "xhamster", "onlyfans", "hentai", "sexo", "erotico", "camgirl",
        "aposta", "apostas", "cassino", "casino", "bet", "blaze", "bet365",
    ],
    "categorias": {
        "Desenvolvimento & Estudos": [
            "code.exe", "pycharm64.exe", "windowsterminal.exe",
            "cmd.exe", "powershell.exe", "python.exe", "pythonw.exe",
            "ssms.exe", "pgadmin4.exe", "dbeaver.exe", "git-bash.exe",
        ],
        "Trabalho & Escritório": [
            "excel.exe", "winword.exe", "powerpnt.exe", "soffice.bin",
            "teams.exe", "ms-teams.exe", "outlook.exe", "acrobat.exe",
            "acrord32.exe", "foxitpdfreader.exe",
        ],
        "Jogos & Emuladores": [
            "steam.exe", "epicgameslauncher.exe",
            "retroarch.exe", "pcsx2.exe", "dolphin.exe", "rpcs3.exe",
            "yuzu.exe", "ryujinx.exe", "shadps4.exe",
        ],
        "Navegação & Mídia": [
            "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe",
            "opera.exe", "spotify.exe", "vlc.exe", "mpv.exe",
        ],
    },
}

HOME = Path.home()
DIRETORIO_BASE = Path(__file__).resolve().parent.parent
ARQUIVO_CONFIG = DIRETORIO_BASE / "config.json"

def _valor_inteiro(valor, padrao, minimo=1, maximo=None):
    """Converte para inteiro; se o valor for inválido, devolve o padrão."""
    if isinstance(valor, bool):
        return padrao
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        return padrao
    if numero < minimo:
        return padrao
    if maximo is not None and numero > maximo:
        return maximo
    return numero


def _valor_real(valor, padrao, minimo=0.0, maximo=None):
    """Converte para número real; se o valor for inválido, devolve o padrão."""
    if isinstance(valor, bool):
        return padrao
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return padrao
    if numero < minimo:
        return padrao
    if maximo is not None and numero > maximo:
        return maximo
    return numero


def _lista_de_textos(valor, padrao):
    """Mantém apenas uma lista de textos; qualquer outra coisa vira o padrão."""
    if not isinstance(valor, (list, tuple)):
        return list(padrao)
    return [str(item) for item in valor if isinstance(item, (str, int, float))]


def validar_configuracao(cfg):
    """Corrige tipos e faixas inválidas do config.json e relata cada ajuste.

    Sem isso, um "intervalo_segundos": 0 digitado à mão faz o laço de
    amostragem girar sem espera e ocupar um núcleo inteiro do processador.
    """
    corrigido = dict(cfg)
    ajustes = []

    def troca(chave, novo):
        if corrigido.get(chave) == novo:
            return
        ajustes.append(f"{chave}: {corrigido.get(chave)!r} -> {novo!r}")
        corrigido[chave] = novo

    troca(
        "intervalo_segundos",
        _valor_inteiro(
            cfg.get("intervalo_segundos"),
            CONFIG_PADRAO["intervalo_segundos"],
            1,
        ),
    )
    troca(
        "intervalo_processos",
        _valor_inteiro(
            cfg.get("intervalo_processos"),
            CONFIG_PADRAO["intervalo_processos"],
            1,
        ),
    )
    troca(
        "tempo_ocioso_minutos",
        _valor_real(
            cfg.get("tempo_ocioso_minutos"),
            CONFIG_PADRAO["tempo_ocioso_minutos"],
            1,
        ),
    )
    troca(
        "janela_erros_horas",
        _valor_inteiro(
            cfg.get("janela_erros_horas"),
            CONFIG_PADRAO["janela_erros_horas"],
            1,
        ),
    )
    troca(
        "alerta_ram_percentual",
        _valor_real(
            cfg.get("alerta_ram_percentual"),
            CONFIG_PADRAO["alerta_ram_percentual"],
            1,
            100,
        ),
    )
    troca(
        "alerta_disco_gb",
        _valor_real(
            cfg.get("alerta_disco_gb"),
            CONFIG_PADRAO["alerta_disco_gb"],
            0,
        ),
    )
    pasta = cfg.get("pasta_relatorio")
    troca("pasta_relatorio", pasta if isinstance(pasta, str) else "")
    troca(
        "pastas_observadas",
        _lista_de_textos(
            cfg.get("pastas_observadas"), CONFIG_PADRAO["pastas_observadas"]
        ),
    )
    troca(
        "pastas_programas",
        _lista_de_textos(
            cfg.get("pastas_programas"), CONFIG_PADRAO["pastas_programas"]
        ),
    )
    troca(
        "processos_ignorados_extras",
        _lista_de_textos(
            cfg.get("processos_ignorados_extras"),
            CONFIG_PADRAO["processos_ignorados_extras"],
        ),
    )
    troca(
        "palavras_sites_alerta",
        _lista_de_textos(
            cfg.get("palavras_sites_alerta"),
            CONFIG_PADRAO["palavras_sites_alerta"],
        ),
    )
    jogo = cfg.get("jogo_exe")
    troca(
        "jogo_exe",
        jogo if isinstance(jogo, str) and jogo.strip() else CONFIG_PADRAO["jogo_exe"],
    )
    for chave in ("historico_navegador", "print_jogo"):
        novo = bool(cfg.get(chave))
        # `is not` de propósito: 1 == True, então `==` deixaria o inteiro
        # 1 passar como se já fosse o booleano normalizado.
        if corrigido.get(chave) is not novo:
            ajustes.append(f"{chave}: {corrigido.get(chave)!r} -> {novo!r}")
            corrigido[chave] = novo
    categorias = cfg.get("categorias")
    if not isinstance(categorias, dict) or not categorias:
        troca("categorias", CONFIG_PADRAO["categorias"])
    else:
        limpas = {str(nome): _lista_de_textos(exes, []) for nome, exes in categorias.items()}
        troca("categorias", limpas)
    return corrigido, ajustes


def carregar_configuracao():
    """Carrega config.json, valida, preserva ajustes e adiciona chaves padrão."""
    cfg = dict(CONFIG_PADRAO)
    precisa_salvar = False
    if ARQUIVO_CONFIG.exists():
        try:
            lido = json.loads(ARQUIVO_CONFIG.read_text(encoding="utf-8"))
            if not isinstance(lido, dict):
                raise ValueError("o conteudo do config.json nao e um objeto JSON")
            for chave in CONFIG_PADRAO:
                if chave not in lido:
                    precisa_salvar = True
            cfg.update(lido)
        except Exception as erro:
            log.warning("erro ao ler config.json, usando padrao: %s", erro)
    else:
        precisa_salvar = True

    cfg, ajustes = validar_configuracao(cfg)
    if ajustes:
        precisa_salvar = True
        for ajuste in ajustes:
            log.warning("config.json corrigido: %s", ajuste)

    if precisa_salvar:
        escrever_atomico(
            ARQUIVO_CONFIG, json.dumps(cfg, ensure_ascii=False, indent=2)
        )
    return cfg

CFG = carregar_configuracao()

INTERVALO_SEGUNDOS = CFG["intervalo_segundos"]
INTERVALO_PROCESSOS = CFG["intervalo_processos"]
TEMPO_OCIOSO_SEGUNDOS = max(60, int(CFG["tempo_ocioso_minutos"] * 60))
PASTA_RELATORIO = CFG["pasta_relatorio"]
PASTAS_OBSERVADAS = CFG["pastas_observadas"]
PASTAS_PROGRAMAS = CFG["pastas_programas"]
JOGO_EXE = CFG["jogo_exe"]
HISTORICO_NAVEGADOR = CFG["historico_navegador"]
PRINT_JOGO = CFG["print_jogo"]
JANELA_ERROS_HORAS = CFG["janela_erros_horas"]
ALERTA_RAM_PERCENTUAL = CFG["alerta_ram_percentual"]
ALERTA_DISCO_GB = CFG["alerta_disco_gb"]
CATEGORIAS_CONFIG = CFG.get("categorias", CONFIG_PADRAO["categorias"])

# Palavras que disparam o alerta de sites quando aparecem no título ou
# no host de um site visitado. A lista vem do config.json (chave
# "palavras_sites_alerta"); se não existir, usa a lista padrão abaixo.
# A comparação é por palavra inteira (o texto é separado por qualquer
# caractere que não é letra ou número), então "sex" não casa com
# "sexta" nem "bet" com "bet365" (mas "bet365" está na lista).
PALAVRAS_SITES_ALERTA_PADRAO = {
    "porno", "porn", "xxx", "xvideos", "pornhub", "redtube",
    "xhamster", "onlyfans", "hentai", "sexo", "erotico", "camgirl",
    "aposta", "apostas", "cassino", "casino", "bet", "blaze", "bet365",
}
PALAVRAS_SITES_ALERTA = {
    str(p).lower()
    for p in CFG.get("palavras_sites_alerta", PALAVRAS_SITES_ALERTA_PADRAO)
}

# Nomes de executáveis associados a mineração de criptomoeda e outros
# usos suspeitos. Só o nome é verificado, junto com as regras de caminho
# em verificar_processo_suspeito.
EXECUTAVEIS_SUSPEITOS = {
    "xmrig.exe", "minerd.exe", "nicehash.exe", "ethminer.exe",
    "claymore.exe",
}

# Processos do sistema que só podem rodar do caminho legítimo do
# Windows. Se um deles aparecer em outro caminho, é suspeito.
PROCESSOS_SISTEMA_CRITICOS = {
    "svchost.exe", "csrss.exe", "smss.exe", "lsass.exe",
}
CAMINHOS_SISTEMA_LEGITIMOS = (
    "c:\\windows\\system32\\",
    "c:\\windows\\syswow64\\",
)

# Arquivo com os nomes de executáveis já vistos (fica ao lado do
# script, não vai para a pasta de relatórios). Serve para detectar
# programas novos: o que nunca foi visto antes.
ARQUIVO_PROGRAMAS_CONHECIDOS = DIRETORIO_BASE / "programas_conhecidos.json"

PASTAS_IGNORADAS = {"AppData", "Temp", ".git", "__pycache__", "$Recycle.Bin", "Cache", "Code Cache"}
EXTENSOES_IGNORADAS = {".tmp", ".log", ".cache", ".crdownload", ".part", ".lock", ".etl"}

# ------------------------------------------------------------------
# LIMITES DE I/O E MEMÓRIA (Lote 2)
# ------------------------------------------------------------------
DEBOUNCE_SEGUNDOS = 5               # rajada do mesmo arquivo conta uma vez
DEBOUNCE_TTL_SEGUNDOS = 60          # acima disso a entrada do debounce não serve mais
HISTORICO_INTERVALO_SEGUNDOS = 300  # no máximo uma leitura do History a cada 5 min
HISTORICO_MAX_EVENTOS_LOG = 20000   # teto de segurança ao varrer um log do Windows
LIMITE_EVENTOS_ARQUIVO = 2000       # eventos de arquivo mantidos em RAM por dia
LIMITE_PROGRAMAS_ABERTOS = 500      # programas fechados mantidos em RAM por dia
PASTAS_PROGRAMAS_SISTEMA = {
    r"c:\program files",
    r"c:\program files (x86)",
}

IDS_DESLIGAMENTO = {6008, 41, 1001, 1074, 6006}

PROCESSOS_IGNORADOS = {
    "svchost.exe", "csrss.exe", "smss.exe", "wininit.exe",
    "winlogon.exe", "services.exe", "lsass.exe", "spoolsv.exe",
    "dwm.exe", "fontdrvhost.exe", "conhost.exe", "dllhost.exe",
    "runtimebroker.exe", "searchindexer.exe", "system", "idle",
    "registry",
} | {p.lower() for p in CFG.get("processos_ignorados_extras", [])}

EMULADORES_CONHECIDOS = {
    "retroarch.exe", "pcsx2.exe", "dolphin.exe", "rpcs3.exe",
    "yuzu.exe", "ryujinx.exe", "citra.exe", "mgba.exe",
    "duckstation.exe", "duckstation-qt.exe", "ppsspp.exe",
    "ppssppwindows64.exe", "cemu.exe", "xenia.exe",
    "desmume.exe", "snes9x.exe", "project64.exe", "melonds.exe",
    "vita3k.exe", "shadps4.exe", "xemu.exe", "flycast.exe",
    "mesen.exe", "bsnes.exe", "fceux.exe",
}

MAPA_EXE_CATEGORIA = {}
for _cat, _exes in CATEGORIAS_CONFIG.items():
    for _exe in _exes:
        MAPA_EXE_CATEGORIA[_exe.lower()] = _cat

def descobrir_pasta_relatorio():
    if PASTA_RELATORIO:
        return Path(PASTA_RELATORIO)
    candidatos = [
        HOME / "Meu Drive",
        HOME / "Google Drive",
        Path("G:/Meu Drive"),
        Path("G:/"),
    ]
    for base in candidatos:
        if base.exists():
            return base / "Relatorio PC"
    log.warning("nao achei a pasta do Google Drive.")
    log.warning("        Instale o Google Drive para computador ou ajuste")
    log.warning("        pasta_relatorio no arquivo config.json.")
    log.warning("        Por enquanto vou salvar em ~/Relatorio PC.")
    return HOME / "Relatorio PC"
