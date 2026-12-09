"""Backup com restauração verificada (`scripts/backup_pg.py`): prova que o ciclo funciona e que
dump alterado, corrompido ou trocado é detectado. Usa um banco PostgreSQL temporário próprio."""

import importlib.util
import json
import os
import shutil
import stat
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")
from psycopg import sql  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("backup_pg", RAIZ / "scripts" / "backup_pg.py")
backup_pg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup_pg)

pytestmark = pytest.mark.skipif(
    shutil.which("pg_dump") is None or shutil.which("pg_restore") is None,
    reason="precisa de pg_dump/pg_restore",
)


def _env():
    return {
        "DB_USER": os.environ.get("DB_USER", ""),
        "DB_PASSWORD": os.environ.get("DB_PASSWORD", ""),
        "DB_HOST": os.environ.get("DB_HOST", "localhost"),
        "DB_PORT": os.environ.get("DB_PORT", "5432"),
    }


@pytest.fixture
def origem(monkeypatch):
    if os.environ.get("DB_ENGINE", "postgres") == "sqlite" or not os.environ.get("DB_USER"):
        pytest.skip("precisa de PostgreSQL configurado")
    for k, v in _env().items():
        monkeypatch.setenv(k, v)
    nome = f"aprendix_bk_origem_{os.getpid()}"
    monkeypatch.setenv("DB_NAME", nome)
    try:
        admin = psycopg.connect(**backup_pg._conexao("postgres"), autocommit=True)
    except psycopg.Error:
        pytest.skip("sem acesso ao banco de manutenção")
    try:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(nome)))
    except psycopg.Error:
        admin.close()
        pytest.skip("sem permissão para criar banco")
    with psycopg.connect(**backup_pg._conexao(nome), autocommit=True) as c:
        c.execute(
            "CREATE TABLE estudante (id serial PRIMARY KEY, nome text, nota numeric(4,2), "
            "extra jsonb, foto bytea, nascimento date)"
        )
        c.execute("CREATE TABLE vazia (id serial PRIMARY KEY)")
        c.execute(
            "INSERT INTO estudante (nome, nota, extra, foto, nascimento) VALUES "
            "('João Ângelo', 7.50, '{\"a\": [1, 2]}', '\\xdeadbeef', '2015-03-01'), "
            "('Maria ''Aspas'' \"x\"', NULL, NULL, NULL, NULL), "
            "('日本語', 10.00, '{}', '\\x00', '2014-01-31')"
        )
    yield nome
    with psycopg.connect(**backup_pg._conexao("postgres"), autocommit=True) as admin2:
        admin2.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(nome)))
    admin.close()


def _bancos_temporarios():
    with psycopg.connect(**backup_pg._conexao("postgres"), autocommit=True) as a:
        return [
            r[0]
            for r in a.execute(
                "SELECT datname FROM pg_database WHERE datname LIKE 'aprendix_restauracao_%'"
            )
        ]


def _fazer(tmp_path):
    assert backup_pg.fazer(tmp_path / "bk") == 0
    dump = next((tmp_path / "bk").glob("*.dump"))
    return dump, dump.with_suffix(".manifesto.json")


def test_ciclo_completo_fazer_e_verificar(origem, tmp_path, capsys):
    dump, manifesto = _fazer(tmp_path)
    m = json.loads(manifesto.read_text())
    assert m["tabelas"]["estudante"]["linhas"] == 3 and m["tabelas"]["vazia"]["linhas"] == 0
    assert backup_pg.verificar(dump) == 0
    assert "OK" in capsys.readouterr().out
    assert _bancos_temporarios() == []  # o banco temporário foi removido


def test_arquivos_nascem_privados(origem, tmp_path):
    dump, manifesto = _fazer(tmp_path)
    assert stat.S_IMODE(dump.stat().st_mode) == 0o600
    assert stat.S_IMODE(manifesto.stat().st_mode) == 0o600
    assert stat.S_IMODE(dump.parent.stat().st_mode) == 0o700


def test_senha_nunca_aparece_na_saida(origem, tmp_path, capsys):
    dump, _ = _fazer(tmp_path)
    backup_pg.verificar(dump)
    saida = capsys.readouterr()
    senha = os.environ.get("DB_PASSWORD")
    assert not senha or senha not in saida.out + saida.err


def test_dump_corrompido_e_detectado_pelo_hash(origem, tmp_path, capsys):
    dump, _ = _fazer(tmp_path)
    dados = bytearray(dump.read_bytes())
    dados[len(dados) // 2] ^= 0xFF
    dump.write_bytes(bytes(dados))
    assert backup_pg.verificar(dump) == 1
    assert "hash do arquivo" in capsys.readouterr().out
    assert _bancos_temporarios() == []


def test_dump_trocado_com_hash_ajustado_e_detectado_pelo_conteudo(origem, tmp_path, capsys):
    dump, manifesto = _fazer(tmp_path)
    original = manifesto.read_text()
    with psycopg.connect(**backup_pg._conexao(), autocommit=True) as c:
        c.execute("UPDATE estudante SET nota = 1.00 WHERE id = 1")
    import time

    time.sleep(1.1)  # nome do arquivo tem resolução de segundo
    assert backup_pg.fazer(tmp_path / "bk2") == 0
    dump2 = next((tmp_path / "bk2").glob("*.dump"))
    shutil.copy(dump2, dump)  # troca o conteúdo mantendo o nome...
    dados = json.loads(original)
    dados["sha256"] = backup_pg._sha256(dump)  # ...e "ajusta" o hash do arquivo
    manifesto.write_text(json.dumps(dados))
    assert backup_pg.verificar(dump) == 1
    saida = capsys.readouterr().out
    assert "estudante" in saida and "difere do manifesto" in saida
    assert _bancos_temporarios() == []


def test_linha_a_menos_no_manifesto_e_detectada(origem, tmp_path, capsys):
    dump, manifesto = _fazer(tmp_path)
    dados = json.loads(manifesto.read_text())
    dados["tabelas"]["estudante"]["linhas"] += 1
    manifesto.write_text(json.dumps(dados))
    assert backup_pg.verificar(dump) == 1
    assert "estudante" in capsys.readouterr().out


def test_tabela_extra_no_manifesto_e_detectada(origem, tmp_path):
    dump, manifesto = _fazer(tmp_path)
    dados = json.loads(manifesto.read_text())
    dados["tabelas"]["fantasma"] = {"linhas": 0, "hash": ""}
    manifesto.write_text(json.dumps(dados))
    assert backup_pg.verificar(dump) == 1


def test_mudar_so_um_valor_muda_o_hash_da_tabela(origem):
    with psycopg.connect(**backup_pg._conexao()) as conn, conn.cursor() as c:
        antes = backup_pg.manifesto(c)["estudante"]
    with psycopg.connect(**backup_pg._conexao(), autocommit=True) as conn:
        conn.execute("UPDATE estudante SET nome = 'João Ângelo ' WHERE id = 1")
    with psycopg.connect(**backup_pg._conexao()) as conn, conn.cursor() as c:
        depois = backup_pg.manifesto(c)["estudante"]
    assert antes["linhas"] == depois["linhas"] and antes["hash"] != depois["hash"]


def test_snapshot_consistente_mesmo_com_escrita_durante_o_backup(origem, tmp_path, monkeypatch):
    """Linhas inseridas DEPOIS do snapshot não entram no dump nem no manifesto."""
    original = backup_pg.subprocess.run

    def run_com_escrita(*a, **k):
        with psycopg.connect(**backup_pg._conexao(), autocommit=True) as c:
            c.execute("INSERT INTO estudante (nome) VALUES ('entrou depois do snapshot')")
        return original(*a, **k)

    monkeypatch.setattr(backup_pg.subprocess, "run", run_com_escrita)
    dump, manifesto = _fazer(tmp_path)
    assert json.loads(manifesto.read_text())["tabelas"]["estudante"]["linhas"] == 3
    monkeypatch.setattr(backup_pg.subprocess, "run", original)
    assert backup_pg.verificar(dump) == 0
