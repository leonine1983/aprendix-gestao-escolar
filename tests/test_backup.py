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
    assert backup_pg.fazer(tmp_path / "bk", sem_cifra=True) == 0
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
    assert backup_pg.fazer(tmp_path / "bk2", sem_cifra=True) == 0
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


# --- Cifragem (age) ---------------------------------------------------------------------------

pytestmark_age = pytest.mark.skipif(shutil.which("age") is None, reason="precisa do age")


@pytest.fixture
def chaves(tmp_path):
    import subprocess

    privada = tmp_path / "chave-privada.txt"
    saida = subprocess.run(["age-keygen", "-o", str(privada)], capture_output=True, text=True)
    publica = saida.stderr.split("Public key:")[1].strip()
    outra = tmp_path / "outra.txt"
    subprocess.run(["age-keygen", "-o", str(outra)], capture_output=True, text=True)
    return publica, privada, outra


def _fazer_cifrado(tmp_path, publica):
    assert backup_pg.fazer(tmp_path / "bk", cifrar_para=publica) == 0
    dump = next((tmp_path / "bk").glob("*.dump.age"))
    return dump, backup_pg._manifesto_de(dump)


def test_sem_destinatario_e_sem_flag_o_backup_e_recusado(origem, tmp_path, capsys):
    assert backup_pg.fazer(tmp_path / "bk") == 2
    assert "RECUSADO" in capsys.readouterr().out
    assert not (tmp_path / "bk").exists() or not list((tmp_path / "bk").iterdir())


@pytestmark_age
def test_backup_cifrado_nao_deixa_texto_claro_em_disco(origem, tmp_path, chaves):
    publica, _, _ = chaves
    dump, manifesto = _fazer_cifrado(tmp_path, publica)
    arquivos = sorted(p.name for p in (tmp_path / "bk").iterdir())
    assert arquivos == sorted([dump.name, manifesto.name])  # nenhum .dump em claro
    assert b"PGDMP" not in dump.read_bytes()[:64]  # cabeçalho do formato custom não aparece
    assert "João".encode() not in dump.read_bytes()
    assert json.loads(manifesto.read_text())["cifrado"] is True
    assert stat.S_IMODE(dump.stat().st_mode) == 0o600


@pytestmark_age
def test_backup_cifrado_restaura_com_a_chave_certa(origem, tmp_path, chaves, capsys):
    publica, privada, _ = chaves
    dump, _ = _fazer_cifrado(tmp_path, publica)
    assert backup_pg.verificar(dump, identidade=privada) == 0
    assert "OK" in capsys.readouterr().out
    assert Path(str(dump) + ".verificado").exists()
    assert _bancos_temporarios() == []


@pytestmark_age
def test_chave_errada_nao_restaura(origem, tmp_path, chaves, capsys):
    publica, _, outra = chaves
    dump, _ = _fazer_cifrado(tmp_path, publica)
    assert backup_pg.verificar(dump, identidade=outra) == 1
    assert "decifrar" in capsys.readouterr().out
    assert not Path(str(dump) + ".verificado").exists()
    assert _bancos_temporarios() == []


@pytestmark_age
def test_sem_chave_so_confere_o_hash_e_nao_diz_que_esta_ok(origem, tmp_path, chaves, capsys):
    publica, _, _ = chaves
    dump, _ = _fazer_cifrado(tmp_path, publica)
    assert backup_pg.verificar(dump) == 2
    saida = capsys.readouterr().out
    assert "INCOMPLETO" in saida and "OK:" not in saida
    assert not Path(str(dump) + ".verificado").exists()


@pytestmark_age
def test_arquivo_cifrado_adulterado_e_detectado(origem, tmp_path, chaves, capsys):
    publica, privada, _ = chaves
    dump, _ = _fazer_cifrado(tmp_path, publica)
    dados = bytearray(dump.read_bytes())
    dados[len(dados) // 2] ^= 0xFF
    dump.write_bytes(bytes(dados))
    assert backup_pg.verificar(dump, identidade=privada) == 1
    assert "hash do arquivo" in capsys.readouterr().out


@pytestmark_age
def test_destinatario_invalido_falha_sem_deixar_arquivo(origem, tmp_path):
    with pytest.raises(RuntimeError, match="cifrado"):
        backup_pg.fazer(tmp_path / "bk", cifrar_para="isto-nao-e-uma-chave-age")
    assert list((tmp_path / "bk").glob("*.dump*")) == []


# --- Retenção ---------------------------------------------------------------------------------


def _fake(tmp_path, quando, verificado=False):
    nome = f"aprendix-{quando:%Y%m%d-%H%M%S}.dump.age"
    (tmp_path / nome).write_bytes(b"x")
    (tmp_path / nome.replace(".dump.age", ".manifesto.json")).write_text("{}")
    if verificado:
        (tmp_path / (nome + ".verificado")).write_text("ok")
    return nome


def test_retencao_diaria_e_semanal(tmp_path):
    from datetime import datetime, timedelta

    base = datetime(2026, 12, 10, 3, 0, 0)
    nomes = [_fake(tmp_path, base - timedelta(days=d)) for d in range(0, 120)]
    assert backup_pg.limpar(tmp_path, manter_diarios=7, manter_semanais=4, aplicar=True) == 0
    restantes = {p.name for p in tmp_path.glob("*.dump.age")}
    esperados_dia = set(nomes[:7])
    assert esperados_dia <= restantes  # últimos 7 dias
    assert len(restantes) < len(nomes) and len(restantes) <= 7 + 4
    assert nomes[0] in restantes
    # manifestos acompanham a remoção
    assert len(list(tmp_path.glob("*.manifesto.json"))) == len(restantes)


def test_simulacao_nao_apaga_nada(tmp_path, capsys):
    from datetime import datetime, timedelta

    base = datetime(2026, 12, 10, 3, 0, 0)
    for d in range(60):
        _fake(tmp_path, base - timedelta(days=d))
    antes = sorted(p.name for p in tmp_path.iterdir())
    backup_pg.limpar(tmp_path, manter_diarios=3, manter_semanais=1)
    assert sorted(p.name for p in tmp_path.iterdir()) == antes
    assert "simulação" in capsys.readouterr().out


def test_nunca_apaga_o_ultimo_verificado_nem_o_mais_recente(tmp_path):
    from datetime import datetime, timedelta

    base = datetime(2026, 12, 10, 3, 0, 0)
    nomes = [_fake(tmp_path, base - timedelta(days=d)) for d in range(40)]
    antigo_verificado = _fake(tmp_path, base - timedelta(days=200), verificado=True)
    backup_pg.limpar(tmp_path, manter_diarios=1, manter_semanais=1, aplicar=True)
    restantes = {p.name for p in tmp_path.glob("*.dump.age")}
    assert antigo_verificado in restantes  # o único verificado, mesmo velho
    assert nomes[0] in restantes
    assert (tmp_path / (antigo_verificado + ".verificado")).exists()


def test_limpar_nao_toca_em_arquivos_alheios(tmp_path):
    from datetime import datetime

    (tmp_path / "notas-do-admin.txt").write_text("não apague")
    (tmp_path / "aprendix-lixo.dump").write_text("nome fora do padrão")
    _fake(tmp_path, datetime(2026, 12, 10, 3, 0, 0))
    backup_pg.limpar(tmp_path, manter_diarios=1, manter_semanais=1, aplicar=True)
    assert (tmp_path / "notas-do-admin.txt").exists()
    assert (tmp_path / "aprendix-lixo.dump").exists()


def test_limpar_pasta_vazia_nao_quebra(tmp_path):
    assert backup_pg.limpar(tmp_path, aplicar=True) == 0


def test_retencao_semanal_exata(tmp_path):
    from datetime import datetime, timedelta

    base = datetime(2026, 12, 10, 3, 0, 0)  # quinta-feira
    nomes = {d: _fake(tmp_path, base - timedelta(days=d)) for d in range(0, 20)}
    backup_pg.limpar(tmp_path, manter_diarios=3, manter_semanais=3, aplicar=True)
    restantes = {p.name for p in tmp_path.glob("*.dump.age")}
    # 3 últimos dias (10, 9 e 8/dez) + o mais recente de cada uma das 3 últimas semanas ISO:
    # semana de 10/dez (já incluído), semana que termina em 6/dez e a que termina em 29/nov
    assert restantes == {nomes[0], nomes[1], nomes[2], nomes[4], nomes[11]}


def test_mais_recente_sobrevive_mesmo_com_janelas_zeradas(tmp_path):
    from datetime import datetime, timedelta

    base = datetime(2026, 12, 10, 3, 0, 0)
    nomes = [_fake(tmp_path, base - timedelta(days=d)) for d in range(5)]
    backup_pg.limpar(tmp_path, manter_diarios=0, manter_semanais=0, aplicar=True)
    assert {p.name for p in tmp_path.glob("*.dump.age")} == {nomes[0]}


@pytestmark_age
def test_diretorio_temporario_com_dump_decifrado_e_sempre_removido(
    origem, tmp_path, chaves, monkeypatch
):
    publica, privada, outra = chaves
    dump, _ = _fazer_cifrado(tmp_path, publica)
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(temp))
    assert backup_pg.verificar(dump, identidade=privada) == 0
    assert list(temp.iterdir()) == []
    assert backup_pg.verificar(dump, identidade=outra) == 1
    assert list(temp.iterdir()) == []
