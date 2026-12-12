"""`.env` só em desenvolvimento: lido sem sobrescrever o ambiente real e nunca em produção."""

from pathlib import Path

from config.env import carregar_dotenv

RAIZ = Path(__file__).resolve().parents[1]


def test_le_chave_valor_aspas_comentarios_e_export(tmp_path, monkeypatch):
    for nome in ("T_A", "T_B", "T_C", "T_D", "T_E", "T_F"):
        monkeypatch.delenv(nome, raising=False)
    arq = tmp_path / ".env"
    arq.write_text(
        "﻿# comentário\n\nT_A=um\nT_B = \"dois três\"\nexport T_C='quatro'\n"
        "T_D=cinco # nota\nT_E=\nlinha sem igual\nT_F=a=b\n",
        encoding="utf-8",
    )
    carregar_dotenv(arq)
    import os

    assert os.environ["T_A"] == "um"
    assert os.environ["T_B"] == "dois três"
    assert os.environ["T_C"] == "quatro"
    assert os.environ["T_D"] == "cinco"
    assert os.environ["T_E"] == ""
    assert os.environ["T_F"] == "a=b"


def test_ambiente_real_vence_o_arquivo(tmp_path, monkeypatch):
    monkeypatch.setenv("T_REAL", "do-ambiente")
    arq = tmp_path / ".env"
    arq.write_text("T_REAL=do-arquivo\n", encoding="utf-8")
    carregar_dotenv(arq)
    import os

    assert os.environ["T_REAL"] == "do-ambiente"


def test_arquivo_ausente_ou_diretorio_nao_quebra(tmp_path):
    carregar_dotenv(tmp_path / "nao-existe")
    carregar_dotenv(tmp_path)


def test_producao_e_testes_nunca_carregam_dotenv():
    for nome in ("prod.py", "test.py", "base.py"):
        assert "carregar_dotenv" not in (RAIZ / "config/settings" / nome).read_text()
    assert "carregar_dotenv" in (RAIZ / "config/settings/dev.py").read_text()


def test_exemplo_nao_traz_valor_de_producao_ativo():
    linhas = (RAIZ / ".env.example").read_text().splitlines()
    ativas = {linha.split("=")[0] for linha in linhas if linha and not linha.startswith("#")}
    assert not ativas & {"ALLOWED_HOSTS", "CSRF_TRUSTED_ORIGINS", "SECURE_SSL_REDIRECT"}
    assert "DB_HOST=127.0.0.1" in linhas
