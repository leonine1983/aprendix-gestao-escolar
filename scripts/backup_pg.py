"""Backup do PostgreSQL com restauração VERIFICADA (Fase 10).

    python scripts/backup_pg.py fazer --destino /caminho/seguro --cifrar-para age1...
    python scripts/backup_pg.py verificar ARQUIVO[.age] --identidade /cofre/chave-privada.txt
    python scripts/backup_pg.py limpar --destino /caminho/seguro [--aplicar]

`fazer` tira o dump e o manifesto (linhas e hash do conteúdo de cada tabela) na MESMA fotografia
do banco (snapshot REPEATABLE READ), então o manifesto descreve exatamente o que está no dump,
mesmo com o sistema em uso. `verificar` confere o hash do arquivo, restaura num banco
temporário NOVO (nunca toca no banco de origem) e compara tabela por tabela com o manifesto.
Só um backup que passou por `verificar` é considerado backup. Sai com código 1 se algo diferir.

Cifragem (obrigatória: sem `--cifrar-para` o script se recusa, salvo `--sem-cifra` explícito,
só para testes): o dump é enviado direto do pg_dump para o `age` (https://age-encryption.org),
então NUNCA existe em disco sem cifra. No servidor fica só a chave PÚBLICA (`age1...`); a chave
privada fica fora dele (cofre/offline) e só é usada em `verificar` e na restauração.
`limpar` aplica a retenção (padrão 30 diários + 12 semanais), nunca apaga o backup mais recente
nem o mais recente VERIFICADO, e só age com `--aplicar` (sem ele apenas lista).

Conexão: variáveis DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT (as mesmas do projeto); a
senha vai só por ambiente (PGPASSWORD), nunca em argumento nem em log. O arquivo gerado contém
DADOS PESSOAIS de crianças e adolescentes: fica com permissão 600 e deve ser guardado cifrado
e fora do servidor da aplicação (ver docs/PRODUCAO.md).
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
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


def _dump_para(arquivo, env, banco, snapshot, destinatario):
    """pg_dump -> (age) -> arquivo. Com destinatário, o texto claro nunca toca o disco."""
    comando = [
        _exe("pg_dump"), "-Fc", "--no-owner", f"--snapshot={snapshot}", banco,
    ]  # fmt: skip
    if destinatario is None:
        comando[1:1] = ["-f", str(arquivo)]
        subprocess.run(  # noqa: S603 (executável resolvido; sem shell)
            comando, env=env, check=True, capture_output=True, text=True
        )
        return
    dump = subprocess.Popen(  # noqa: S603
        comando, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    cifra = subprocess.run(  # noqa: S603
        [_exe("age"), "-r", destinatario, "-o", str(arquivo)],
        stdin=dump.stdout, capture_output=True, check=False,
    )  # fmt: skip
    dump.stdout.close()
    erro_dump = dump.stderr.read().decode(errors="replace")
    if dump.wait() != 0 or cifra.returncode != 0:
        Path(arquivo).unlink(missing_ok=True)
        raise RuntimeError(
            "falha ao gerar o backup cifrado: "
            + (erro_dump.strip() or cifra.stderr.decode(errors="replace").strip())[-300:]
        )


def fazer(destino, cifrar_para=None, sem_cifra=False):
    if cifrar_para is None and not sem_cifra:
        print(
            "RECUSADO: backup precisa ser cifrado (--cifrar-para age1...). Use --sem-cifra "
            "apenas em testes: o dump contém dados pessoais de crianças e adolescentes."
        )
        return 2
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    os.chmod(destino, 0o700)
    env, banco = _ambiente()
    nome = f"aprendix-{time.strftime('%Y%m%d-%H%M%S')}"
    arquivo = destino / (f"{nome}.dump.age" if cifrar_para else f"{nome}.dump")
    with psycopg.connect(**_conexao()) as conn:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        with conn.cursor() as c:
            c.execute("SELECT pg_export_snapshot()")
            snapshot = c.fetchone()[0]
            # umask restritivo: o arquivo nunca existe legível por outros
            antigo = os.umask(0o177)
            try:
                _dump_para(arquivo, env, banco, snapshot, cifrar_para)
            finally:
                os.umask(antigo)
            tabelas = manifesto(c)
    dados = {
        "arquivo": arquivo.name,
        "cifrado": bool(cifrar_para),
        "sha256": _sha256(arquivo),
        "criado_em": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "tabelas": tabelas,
    }
    manifesto_json = _manifesto_de(arquivo)
    antigo = os.umask(0o177)
    try:
        manifesto_json.write_text(json.dumps(dados, indent=2, sort_keys=True))
    finally:
        os.umask(antigo)
    print(f"dump: {arquivo} ({arquivo.stat().st_size} bytes, cifrado={bool(cifrar_para)})")
    print(f"manifesto: {manifesto_json} ({len(tabelas)} tabelas)")
    print("ATENÇÃO: ainda NÃO é um backup comprovado; rode `verificar` neste arquivo.")
    return 0


def _manifesto_de(arquivo):
    arquivo = Path(arquivo)
    base = arquivo.name.removesuffix(".age").removesuffix(".dump")
    return arquivo.with_name(f"{base}.manifesto.json")


def verificar(arquivo, identidade=None):
    arquivo = Path(arquivo)
    manifesto_json = _manifesto_de(arquivo)
    esperado = json.loads(manifesto_json.read_text())
    problemas = []
    if _sha256(arquivo) != esperado["sha256"]:
        print("FALHA: o hash do arquivo não confere (alterado ou corrompido).")
        return 1
    cifrado = esperado.get("cifrado", False)
    if cifrado and identidade is None:
        print(
            "INCOMPLETO: o arquivo está íntegro (hash confere), mas a restauração NÃO foi "
            "verificada: informe a chave privada com --identidade."
        )
        return 2
    env, _origem = _ambiente()
    pasta = Path(tempfile.mkdtemp(prefix="aprendix-restauracao-"))  # 0700
    try:
        alvo = arquivo
        if cifrado:
            alvo = pasta / "dump"
            r = subprocess.run(  # noqa: S603
                [_exe("age"), "-d", "-i", str(identidade), "-o", str(alvo), str(arquivo)],
                capture_output=True, text=True,
            )  # fmt: skip
            if r.returncode != 0:
                print(
                    "FALHA ao decifrar (chave errada ou arquivo inválido):", r.stderr.strip()[-200:]
                )
                return 1
        resultado = _restaurar_e_comparar(alvo, env, esperado, problemas)
        if resultado is not None:
            return resultado
    finally:
        shutil.rmtree(pasta, ignore_errors=True)
    if problemas:
        print("FALHA: a restauração difere do manifesto:")
        print("\n".join("  " + p for p in problemas))
        return 1
    total = sum(t["linhas"] for t in esperado["tabelas"].values())
    print(
        f"OK: restaurado num banco temporário (já removido); {len(esperado['tabelas'])} "
        f"tabelas e {total} linhas conferem com o manifesto."
    )
    _marcar_verificado(arquivo)
    return 0


def _restaurar_e_comparar(alvo, env, esperado, problemas):
    temporario = f"aprendix_restauracao_{os.getpid()}"
    with psycopg.connect(**_conexao("postgres"), autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(temporario)))
    try:
        r = subprocess.run(  # noqa: S603
            [_exe("pg_restore"), "--no-owner", "--exit-on-error", "-d", temporario, str(alvo)],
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
    return None


def _marcar_verificado(arquivo):
    marca = Path(str(arquivo) + ".verificado")
    antigo = os.umask(0o177)
    try:
        marca.write_text(time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    finally:
        os.umask(antigo)


PADRAO_ARQUIVO = re.compile(r"^aprendix-(\d{8})-(\d{6})\.dump(\.age)?$")


def selecionar_retencao(arquivos, manter_diarios, manter_semanais):
    """arquivos: [(nome, datetime, verificado)]. Devolve (manter, apagar) como conjuntos de nomes.

    Mantém o mais recente de cada um dos últimos N dias e de cada uma das últimas M semanas ISO,
    sempre o mais recente de todos e sempre o mais recente VERIFICADO."""
    ordenados = sorted(arquivos, key=lambda a: a[1], reverse=True)
    manter = set()
    if not ordenados:
        return manter, set()
    manter.add(ordenados[0][0])
    verificados = [a for a in ordenados if a[2]]
    if verificados:
        manter.add(verificados[0][0])
    dias, semanas = {}, {}
    for nome, quando, _v in ordenados:  # do mais novo ao mais antigo: o 1º de cada grupo vence
        dias.setdefault(quando.date(), nome)
        iso = quando.isocalendar()
        semanas.setdefault((iso.year, iso.week), nome)
    manter.update(list(dias.values())[:manter_diarios])
    manter.update(list(semanas.values())[:manter_semanais])
    return manter, {a[0] for a in ordenados} - manter


def limpar(destino, manter_diarios=30, manter_semanais=12, aplicar=False):
    destino = Path(destino)
    arquivos = []
    for f in destino.iterdir():
        m = PADRAO_ARQUIVO.match(f.name)
        if m:
            quando = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")  # noqa: DTZ007
            arquivos.append((f.name, quando, Path(str(f) + ".verificado").exists()))
    manter, apagar = selecionar_retencao(arquivos, manter_diarios, manter_semanais)
    for nome in sorted(apagar):
        alvo = destino / nome
        extras = [_manifesto_de(alvo), Path(str(alvo) + ".verificado")]
        print(("APAGANDO " if aplicar else "apagaria  ") + nome)
        if aplicar:
            for f in [alvo, *extras]:
                f.unlink(missing_ok=True)
    print(f"{len(manter)} mantido(s), {len(apagar)} {'apagado(s)' if aplicar else 'a apagar'}.")
    if not aplicar and apagar:
        print("(simulação: use --aplicar para apagar de verdade)")
    return 0


def principal(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="comando", required=True)
    f = sub.add_parser("fazer")
    f.add_argument("--destino", required=True)
    f.add_argument("--cifrar-para", default=os.environ.get("BACKUP_AGE_DESTINATARIO"))
    f.add_argument("--sem-cifra", action="store_true", help="SÓ PARA TESTES")
    v = sub.add_parser("verificar")
    v.add_argument("arquivo")
    v.add_argument("--identidade", default=os.environ.get("BACKUP_AGE_IDENTIDADE"))
    li = sub.add_parser("limpar")
    li.add_argument("--destino", required=True)
    li.add_argument("--manter-diarios", type=int, default=30)
    li.add_argument("--manter-semanais", type=int, default=12)
    li.add_argument("--aplicar", action="store_true")
    a = p.parse_args(argv)
    if a.comando == "fazer":
        return fazer(a.destino, a.cifrar_para, a.sem_cifra)
    if a.comando == "verificar":
        return verificar(a.arquivo, a.identidade)
    return limpar(a.destino, a.manter_diarios, a.manter_semanais, a.aplicar)


if __name__ == "__main__":
    sys.exit(principal())
