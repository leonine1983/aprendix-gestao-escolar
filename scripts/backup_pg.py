"""Backup do PostgreSQL com restauração VERIFICADA (Fase 10).

    python scripts/backup_pg.py fazer --destino /caminho/seguro
    python scripts/backup_pg.py verificar /caminho/seguro/aprendix-AAAAMMDD-HHMMSS.dump

`fazer` tira o dump e o manifesto (linhas e hash do conteúdo de cada tabela) na MESMA fotografia
do banco (snapshot REPEATABLE READ), então o manifesto descreve exatamente o que está no dump,
mesmo com o sistema em uso. `verificar` confere o hash do arquivo, restaura num banco
temporário NOVO (nunca toca no banco de origem) e compara tabela por tabela com o manifesto.
Só um backup que passou por `verificar` é considerado backup. Sai com código 1 se algo diferir.

Conexão: variáveis DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT (as mesmas do projeto); a
senha vai só por ambiente (PGPASSWORD), nunca em argumento nem em log. O arquivo gerado contém
DADOS PESSOAIS de crianças e adolescentes: fica com permissão 600 e deve ser guardado cifrado
e fora do servidor da aplicação (ver docs/PRODUCAO.md).
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import psycopg
from psycopg import sql


def _exe(nome):
    caminho = shutil.which(nome)
    if caminho is None:
        sys.exit(f"{nome} não encontrado no PATH (instale o cliente do PostgreSQL).")
    return caminho


SQL_TABELAS = "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1"


def _conexao(dbname=None):
    return {
        "dbname": dbname or os.environ["DB_NAME"],
        "user": os.environ["DB_USER"],
        "password": os.environ.get("DB_PASSWORD", ""),
        "host": os.environ.get("DB_HOST", "localhost"),
        "port": os.environ.get("DB_PORT", "5432"),
    }


def _ambiente(dbname=None):
    c = _conexao(dbname)
    env = dict(os.environ)
    env.update(PGHOST=c["host"], PGPORT=str(c["port"]), PGUSER=c["user"], PGPASSWORD=c["password"])
    return env, c["dbname"]


def manifesto(cursor):
    """{tabela: {"linhas": n, "hash": md5 independente da ordem das linhas}}."""
    cursor.execute(SQL_TABELAS)
    resultado = {}
    for (tabela,) in cursor.fetchall():
        cursor.execute(
            sql.SQL(
                "SELECT count(*), coalesce(md5(string_agg(md5(t::text), '' "
                "ORDER BY md5(t::text))), '') FROM {} t"
            ).format(sql.Identifier(tabela))
        )
        linhas, hash_ = cursor.fetchone()
        resultado[tabela] = {"linhas": linhas, "hash": hash_}
    return resultado


def _sha256(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def fazer(destino):
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    os.chmod(destino, 0o700)
    env, banco = _ambiente()
    nome = f"aprendix-{time.strftime('%Y%m%d-%H%M%S')}"
    arquivo = destino / f"{nome}.dump"
    with psycopg.connect(**_conexao()) as conn:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        with conn.cursor() as c:
            c.execute("SELECT pg_export_snapshot()")
            snapshot = c.fetchone()[0]
            # umask restritivo: o arquivo nunca existe legível por outros
            antigo = os.umask(0o177)
            try:
                comando = [
                    _exe("pg_dump"), "-Fc", "--no-owner", f"--snapshot={snapshot}",
                    "-f", str(arquivo), banco,
                ]  # fmt: skip
                subprocess.run(  # noqa: S603 (executável resolvido; sem shell)
                    comando, env=env, check=True, capture_output=True, text=True
                )
            finally:
                os.umask(antigo)
            tabelas = manifesto(c)
    dados = {
        "arquivo": arquivo.name,
        "sha256": _sha256(arquivo),
        "criado_em": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "tabelas": tabelas,
    }
    manifesto_json = destino / f"{nome}.manifesto.json"
    antigo = os.umask(0o177)
    try:
        manifesto_json.write_text(json.dumps(dados, indent=2, sort_keys=True))
    finally:
        os.umask(antigo)
    print(f"dump: {arquivo} ({arquivo.stat().st_size} bytes)")
    print(f"manifesto: {manifesto_json} ({len(tabelas)} tabelas)")
    print("ATENÇÃO: ainda NÃO é um backup comprovado; rode `verificar` neste arquivo.")
    return 0


def verificar(arquivo):
    arquivo = Path(arquivo)
    manifesto_json = arquivo.with_suffix(".manifesto.json")
    esperado = json.loads(manifesto_json.read_text())
    problemas = []
    if _sha256(arquivo) != esperado["sha256"]:
        print("FALHA: o hash do arquivo não confere (alterado ou corrompido).")
        return 1
    env, _origem = _ambiente()
    temporario = f"aprendix_restauracao_{os.getpid()}"
    with psycopg.connect(**_conexao("postgres"), autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(temporario)))
    try:
        r = subprocess.run(  # noqa: S603 (idem)
            [_exe("pg_restore"), "--no-owner", "--exit-on-error", "-d", temporario, str(arquivo)],
            env=env, capture_output=True, text=True,
        )  # fmt: skip
        if r.returncode != 0:
            print("FALHA na restauração:", r.stderr.strip()[-500:])
            return 1
        with psycopg.connect(**_conexao(temporario)) as conn, conn.cursor() as c:
            obtido = manifesto(c)
        for tabela in sorted(set(esperado["tabelas"]) | set(obtido)):
            a, b = esperado["tabelas"].get(tabela), obtido.get(tabela)
            if a != b:
                problemas.append(f"{tabela}: esperado {a}, restaurado {b}")
    finally:
        with psycopg.connect(**_conexao("postgres"), autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(temporario)))
    if problemas:
        print("FALHA: a restauração difere do manifesto:")
        print("\n".join("  " + p for p in problemas))
        return 1
    total = sum(t["linhas"] for t in esperado["tabelas"].values())
    print(
        f"OK: restaurado num banco temporário (já removido); {len(esperado['tabelas'])} "
        f"tabelas e {total} linhas conferem com o manifesto."
    )
    return 0


def principal(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="comando", required=True)
    sub.add_parser("fazer").add_argument("--destino", required=True)
    sub.add_parser("verificar").add_argument("arquivo")
    a = p.parse_args(argv)
    return fazer(a.destino) if a.comando == "fazer" else verificar(a.arquivo)


if __name__ == "__main__":
    sys.exit(principal())
