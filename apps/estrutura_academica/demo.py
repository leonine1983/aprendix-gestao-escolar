"""Dados FICTÍCIOS e reproduzíveis para demonstração e testes de escala.

Tudo é inventado (nomes "Demo", e-mails em `exemplo.invalid`); nada vem do sistema antigo. A
semente fixa o resultado. Grava direto no banco com `bulk_create` (rápido), sem passar pelos
serviços: por isso NÃO gera trilha de auditoria. Nunca apaga nem altera dados existentes.
"""

import random
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction

from apps.avaliacao.models import Nota
from apps.estrutura_academica.models import (
    AnoLetivo,
    Disciplina,
    Etapa,
    PeriodoLetivo,
    Turma,
    TurmaDisciplina,
    Turno,
)
from apps.estudantes.models import Estudante
from apps.frequencia.models import Aula, Frequencia
from apps.identidade.models import Usuario
from apps.instituicoes.models import Escola, Papel, Rede, Vinculo
from apps.matriculas.models import Matricula, Situacao
from apps.responsaveis.models import Parentesco, Responsavel, VinculoResponsavel

DISCIPLINAS = ("Português", "Matemática", "Ciências", "História", "Geografia")
ETAPAS = ("1º ano", "2º ano", "3º ano", "4º ano", "5º ano")
DOMINIO = "exemplo.invalid"


class DemoJaExiste(Exception):
    pass


def _dias_de_aula(inicio, quantidade):
    dia, saida = inicio, []
    while len(saida) < quantidade:
        if dia.weekday() < 5:
            saida.append(dia)
        dia += timedelta(days=1)
    return saida


@transaction.atomic
def semear(
    *, nome_rede="Rede Fictícia de Demonstração", escolas=3, turmas=4, estudantes=20, aulas=10,
    semente=1, ano=None, senha=None,
):  # fmt: skip
    """Cria uma rede fictícia completa. Devolve um resumo com contagens e e-mails de acesso."""
    if Rede.objects.filter(nome=nome_rede).exists():
        raise DemoJaExiste(f"Já existe a rede {nome_rede!r}; use outro --nome-rede.")
    if min(escolas, turmas, estudantes, aulas) < 1:
        raise ValueError("Quantidades devem ser positivas.")
    rng = random.Random(semente)  # noqa: S311 (dados fictícios, não é criptografia)
    ano = ano or date.today().year
    rede = Rede.objects.create(nome=nome_rede)
    ano_letivo = AnoLetivo.objects.create(
        rede=rede, ano=ano, inicio=date(ano, 2, 1), fim=date(ano, 12, 15)
    )
    limites = [(2, 1, 4, 30), (5, 1, 7, 31), (8, 1, 9, 30), (10, 1, 12, 15)]
    periodos = [
        PeriodoLetivo.objects.create(
            ano_letivo=ano_letivo,
            ordem=i + 1,
            nome=f"{i + 1}º bimestre",
            inicio=date(ano, a, b),
            fim=date(ano, c, d),
        )
        for i, (a, b, c, d) in enumerate(limites)
    ]
    etapas = [Etapa.objects.create(rede=rede, nome=n) for n in ETAPAS]
    disciplinas = [Disciplina.objects.create(rede=rede, nome=n) for n in DISCIPLINAS]

    def usuario(email_local):
        u = Usuario.objects.create_user(email=f"{email_local}@{DOMINIO}", password=senha)
        return u

    acessos = {"admin_rede": f"admin.{semente}@{DOMINIO}"}
    admin = Usuario.objects.create_user(email=acessos["admin_rede"], password=senha)
    Vinculo.objects.create(usuario=admin, papel=Papel.ADMIN_REDE, rede=rede)
    escolas_criadas, professores_compartilhado = [], None
    n_est = 0
    totais = dict(escolas=0, turmas=0, estudantes=0, matriculas=0, aulas=0, frequencias=0, notas=0)
    dias = _dias_de_aula(date(ano, 3, 2), aulas)
    hoje = date.today()
    dias = [d for d in dias if d <= hoje] or dias[:1]
    for e in range(1, escolas + 1):
        escola = Escola.objects.create(rede=rede, nome=f"Escola Demo {e:02d}")
        escolas_criadas.append(escola)
        for papel, rotulo in (
            (Papel.GESTOR, "gestor"),
            (Papel.SECRETARIA, "secretaria"),
            (Papel.COORDENADOR, "coordenador"),
        ):
            u = usuario(f"{rotulo}.e{e}.{semente}")
            Vinculo.objects.create(usuario=u, papel=papel, rede=rede, escola=escola)
            acessos[f"{rotulo}_escola_{e}"] = u.email
        professores = []
        for p in range(1, 4):
            u = usuario(f"prof{p}.e{e}.{semente}")
            Vinculo.objects.create(usuario=u, papel=Papel.PROFESSOR, rede=rede, escola=escola)
            professores.append(u)
            acessos[f"professor_{p}_escola_{e}"] = u.email
        if professores_compartilhado is None:
            professores_compartilhado = professores[0]
        elif e == 2:  # cenário: professor em mais de uma escola
            Vinculo.objects.create(
                usuario=professores_compartilhado, papel=Papel.PROFESSOR, rede=rede, escola=escola
            )
        for t in range(1, turmas + 1):
            turma = Turma.objects.create(
                escola=escola,
                ano_letivo=ano_letivo,
                etapa=etapas[(t - 1) % len(etapas)],
                nome=f"{(t - 1) % len(etapas) + 1}{chr(64 + (t - 1) // len(etapas) + 1)}",
                turno=Turno.MATUTINO if t % 2 else Turno.VESPERTINO,
                vagas=estudantes + 3,
            )
            grades = [
                TurmaDisciplina.objects.create(
                    turma=turma,
                    disciplina=d,
                    professor=(
                        professores_compartilhado
                        if e in (1, 2) and i == 0
                        else professores[i % len(professores)]
                    ),
                )
                for i, d in enumerate(disciplinas)
            ]
            ests = Estudante.objects.bulk_create(
                Estudante(
                    rede=rede,
                    escola_cadastro=escola,
                    nome_completo=f"Estudante Demo {(n_est := n_est + 1):05d}",
                    data_nascimento=date(
                        ano - 6 - (t - 1) % 5, rng.randint(1, 12), rng.randint(1, 28)
                    ),
                )
                for _ in range(estudantes)
            )
            mats = Matricula.objects.bulk_create(
                Matricula(
                    estudante=est,
                    turma=turma,
                    ano_letivo=ano_letivo,
                    data_inicio=date(ano, 2, 1),
                    situacao=Situacao.TRANSFERIDA if i == 0 and t == 1 else Situacao.ATIVA,
                    data_fim=date(ano, 6, 1) if i == 0 and t == 1 else None,
                    motivo_encerramento="Mudança de cidade (demo)" if i == 0 and t == 1 else "",
                )
                for i, est in enumerate(ests)
            )
            ativas = [m for m in mats if m.situacao == Situacao.ATIVA]
            resp = Responsavel.objects.create(
                rede=rede, nome_completo=f"Responsável Demo {n_est:05d}"
            )
            VinculoResponsavel.objects.create(
                estudante=ests[-1],
                responsavel=resp,
                parentesco=Parentesco.MAE,
                inicio=date(ano, 2, 1),
            )
            for grade in grades:
                aulas_g = Aula.objects.bulk_create(
                    Aula(turma_disciplina=grade, data=d, numero=1) for d in dias
                )
                totais["aulas"] += len(aulas_g)
                freq = Frequencia.objects.bulk_create(
                    Frequencia(
                        aula=a,
                        matricula=m,
                        situacao=rng.choices(
                            ["presente", "falta", "justificada"], weights=[88, 8, 4]
                        )[0],
                    )
                    for a in aulas_g
                    for m in ativas
                )
                totais["frequencias"] += len(freq)
                if t == turmas and turmas > 1:
                    continue  # cenário: a última turma ainda não tem notas lançadas
                notas = Nota.objects.bulk_create(
                    Nota(
                        matricula=m,
                        turma_disciplina=grade,
                        periodo=p,
                        valor=Decimal(rng.randint(30, 100)) / 10,
                    )
                    for p in periodos[:2]
                    for m in ativas
                )
                totais["notas"] += len(notas)
            totais["turmas"] += 1
            totais["estudantes"] += len(ests)
            totais["matriculas"] += len(mats)
        totais["escolas"] += 1
    return {"rede": rede, "totais": totais, "acessos": acessos}
