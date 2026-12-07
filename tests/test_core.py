"""Testes básicos do núcleo do Ponte PC."""
from datetime import date, datetime

import ponte_pc.reports as reports
from ponte_pc.config import (
    ARQUIVO_CONFIG,
    ARQUIVO_PROGRAMAS_CONHECIDOS,
    CONFIG_PADRAO,
    LIMITE_EVENTOS_ARQUIVO,
    LIMITE_PROGRAMAS_ABERTOS,
    validar_configuracao,
)
from ponte_pc.io_utils import escrever_atomico
from ponte_pc.state import Estado


def test_escrever_atomico_grava_sobrescreve_e_nao_deixa_temporario(tmp_path):
    destino = tmp_path / "relatorio.json"

    assert escrever_atomico(destino, '{"a": 1}') is True
    assert destino.read_text(encoding="utf-8") == '{"a": 1}'

    assert escrever_atomico(destino, '{"a": 2}') is True
    assert destino.read_text(encoding="utf-8") == '{"a": 2}'

    sobras = [p.name for p in tmp_path.iterdir() if p.name != destino.name]
    assert sobras == []


def test_escrever_atomico_cria_pasta_de_destino(tmp_path):
    destino = tmp_path / "sub" / "status.txt"

    assert escrever_atomico(destino, "ok") is True
    assert destino.read_text(encoding="utf-8") == "ok"


def test_validar_configuracao_corrige_tipos_e_faixas():
    cfg = dict(CONFIG_PADRAO)
    cfg.update(
        {
            "intervalo_segundos": 0,
            "intervalo_processos": "abc",
            "tempo_ocioso_minutos": -3,
            "alerta_ram_percentual": 999,
            "alerta_disco_gb": "x",
            "historico_navegador": "sim",
            "print_jogo": 1,
            "pastas_observadas": "nao e lista",
            "jogo_exe": "   ",
            "categorias": [],
        }
    )

    corrigido, ajustes = validar_configuracao(cfg)

    assert corrigido["intervalo_segundos"] == CONFIG_PADRAO["intervalo_segundos"]
    assert corrigido["intervalo_processos"] == CONFIG_PADRAO["intervalo_processos"]
    assert corrigido["tempo_ocioso_minutos"] == CONFIG_PADRAO["tempo_ocioso_minutos"]
    assert corrigido["alerta_ram_percentual"] == 100
    assert corrigido["alerta_disco_gb"] == CONFIG_PADRAO["alerta_disco_gb"]
    assert corrigido["historico_navegador"] is True
    assert corrigido["print_jogo"] is True
    assert corrigido["pastas_observadas"] == CONFIG_PADRAO["pastas_observadas"]
    assert corrigido["jogo_exe"] == CONFIG_PADRAO["jogo_exe"]
    assert corrigido["categorias"] == CONFIG_PADRAO["categorias"]
    assert ajustes


def test_resetar_para_novo_dia_zera_contadores_e_preserva_abertos():
    estado = Estado()
    estado.data_atual = "2026-12-05"
    estado.tempo_por_app["code.exe"] = 120
    estado.eventos_arquivo.append({"tipo": "criado"})
    estado.jogo_sessoes.append({"inicio": "2026-12-05T20:00:00", "fim": "2026-12-05T21:00:00"})
    estado.programas_abertos = [
        {"programa": "aberto.exe", "ainda_aberto": True},
        {"programa": "fechado.exe", "ainda_aberto": False},
    ]

    estado.resetar_para_novo_dia("2026-12-06")

    assert estado.data_atual == "2026-12-06"
    assert estado.tempo_por_app == {}
    assert estado.eventos_arquivo == []
    assert estado.jogo_sessoes == []
    assert [p["programa"] for p in estado.programas_abertos] == ["aberto.exe"]


def test_virada_da_meia_noite_grava_dia_anterior_antes_de_zerar(tmp_path, monkeypatch):
    """O dia anterior precisa ser gravado ANTES de resetar os contadores."""

    class FalsoDate(date):
        @classmethod
        def today(cls):
            return date(2026, 12, 6)

    class FalsoDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 6, 0, 0, 5)

    estado = Estado()
    estado.data_atual = "2026-12-05"
    estado.tempo_por_app["code.exe"] = 3600
    chamadas = []

    def falso_gravar(estado, pasta, dia, agora, momento):
        chamadas.append(
            (dia, dict(estado.tempo_por_app), momento.strftime("%H:%M:%S"))
        )

    monkeypatch.setattr(reports, "date", FalsoDate)
    monkeypatch.setattr(reports, "datetime", FalsoDatetime)
    monkeypatch.setattr(reports, "_gravar_relatorio", falso_gravar)
    monkeypatch.setattr(
        reports, "gerar_resumo_semanal", lambda pasta: chamadas.append(("semanal",))
    )

    reports.escrever_relatorio(estado, tmp_path)

    assert chamadas[0] == ("2026-12-05", {"code.exe": 3600}, "23:59:59")
    assert chamadas[1] == ("semanal",)
    assert chamadas[2][0] == "2026-12-06"
    assert chamadas[2][1] == {}
    assert estado.data_atual == "2026-12-06"


def test_config_e_programas_conhecidos_ficam_na_raiz_do_projeto():
    # O pacote mora em ponte_pc/, mas os dados locais continuam ao lado do
    # entrypoint (compatibilidade com o layout antigo do monitor).
    assert ARQUIVO_CONFIG.parent == ARQUIVO_PROGRAMAS_CONHECIDOS.parent
    assert ARQUIVO_CONFIG.name == "config.json"


def test_podar_memoria_limita_eventos_e_preserva_programa_aberto():
    estado = Estado()
    estado.eventos_arquivo = [{"i": i} for i in range(LIMITE_EVENTOS_ARQUIVO + 10)]
    estado.programas_abertos = [
        {"programa": f"fechado-{i}", "ainda_aberto": False}
        for i in range(LIMITE_PROGRAMAS_ABERTOS + 5)
    ] + [{"programa": "aberto.exe", "ainda_aberto": True}]

    estado.podar_memoria()

    assert len(estado.eventos_arquivo) == LIMITE_EVENTOS_ARQUIVO
    assert estado.eventos_arquivo[0] == {"i": 10}
    assert estado.eventos_arquivo[-1] == {"i": LIMITE_EVENTOS_ARQUIVO + 9}
    assert len(estado.programas_abertos) == LIMITE_PROGRAMAS_ABERTOS
    assert estado.programas_abertos[-1]["programa"] == "aberto.exe"
    assert all(
        p["programa"] != "fechado-0" for p in estado.programas_abertos
    )
