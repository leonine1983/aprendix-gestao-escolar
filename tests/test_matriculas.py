"""Estudantes, turmas e matrículas: escopo, regras de negócio, banco e concorrência."""

import threading
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connection, transaction
from django.http import Http404

from apps.auditoria.models import RegistroAuditoria
from apps.estrutura_academica.models import AnoLetivo, Etapa, Turma, Turno
from apps.estudantes import policies as pol_estudantes
from apps.estudantes.models import Estudante
from apps.estudantes.services import cadastrar_estudante
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from apps.matriculas.models import Matricula, Situacao
from apps.matriculas.services import encerrar_matricula, matricular
from tests.helpers import verificar

NASC = date(2015, 3, 10)


@pytest.fixture
def esc(cenario):
    """Estrutura acadêmica fictícia sobre o cenário de redes/escolas."""
    c = cenario
    a = SimpleNamespace(**vars(c))
    a.ano = AnoLetivo.objects.create(
        rede=c.rede_a, ano=2026, inicio=date(2026, 2, 1), fim=date(2026, 12, 15)
    )
    a.ano_prox = AnoLetivo.objects.create(
        rede=c.rede_a, ano=2027, inicio=date(2027, 2, 1), fim=date(2027, 12, 15)
    )
    a.ano_b = AnoLetivo.objects.create(
        rede=c.rede_b, ano=2026, inicio=date(2026, 2, 1), fim=date(2026, 12, 15)
    )
    a.etapa = Etapa.objects.create(rede=c.rede_a, nome="1º ano")
    a.etapa_b = Etapa.objects.create(rede=c.rede_b, nome="1º ano")
    mk = lambda escola, ano, etapa, nome, vagas=2: Turma.objects.create(  # noqa: E731
        escola=escola, ano_letivo=ano, etapa=etapa, nome=nome, turno=Turno.MATUTINO, vagas=vagas
    )
    a.t_a1 = mk(c.a1, a.ano, a.etapa, "1A")
    a.t_a1_outra = mk(c.a1, a.ano, a.etapa, "1B")
    a.t_a1_prox = mk(c.a1, a.ano_prox, a.etapa, "1A")
    a.t_a2 = mk(c.a2, a.ano, a.etapa, "2A")
    a.t_b1 = mk(c.b1, a.ano_b, a.etapa_b, "1A")
    a.sec_a1 = Usuario.objects.create_user(email="sec.a1@exemplo.invalid")
    Vinculo.objects.create(usuario=a.sec_a1, papel=Papel.SECRETARIA, rede=c.rede_a, escola=c.a1)
    a.gestor_a2 = Usuario.objects.create_user(email="gestor.a2@exemplo.invalid")
    Vinculo.objects.create(usuario=a.gestor_a2, papel=Papel.GESTOR, rede=c.rede_a, escola=c.a2)
    verificar(
        a.sec_a1, a.gestor_a2, c.u.gestor_a1, c.u.admin_a, c.u.prof_a1, c.u.gestor_b1, c.u.superuser
    )
    a.joao = Estudante.objects.create(
        rede=c.rede_a, escola_cadastro=c.a1, nome_completo="João Fictício", data_nascimento=NASC
    )
    a.maria = Estudante.objects.create(
        rede=c.rede_a, escola_cadastro=c.a1, nome_completo="Maria Fictícia", data_nascimento=NASC
    )
    a.beto = Estudante.objects.create(
        rede=c.rede_b, escola_cadastro=c.b1, nome_completo="Beto Fictício", data_nascimento=NASC
    )
    return a


pytestmark = pytest.mark.django_db

# --- Autorização -----------------------------------------------------------------------------


@pytest.mark.parametrize("quem", ["sec_a1", "gestor_a1", "admin_a"])
def test_papeis_administrativos_matriculam(esc, quem):
    usuario = esc.sec_a1 if quem == "sec_a1" else getattr(esc.u, quem)
    m = matricular(usuario, esc.joao.pk, esc.t_a1.pk)
    assert m.situacao == Situacao.ATIVA
    assert m.ano_letivo_id == esc.ano.pk


def test_professor_nao_matricula(esc):
    with pytest.raises(PermissionDenied):
        matricular(esc.u.prof_a1, esc.joao.pk, esc.t_a1.pk)
    assert not Matricula.objects.exists()


@pytest.mark.parametrize("quem", ["gestor_b1", "sem_vinculo"])
def test_fora_do_escopo_e_404_e_nada_muda(esc, quem):
    with pytest.raises(Http404):
        matricular(verificar(getattr(esc.u, quem)), esc.joao.pk, esc.t_a1.pk)
    assert not Matricula.objects.exists()


def test_gestor_de_outra_escola_da_mesma_rede_recebe_404(esc):
    with pytest.raises(Http404):
        matricular(esc.gestor_a2, esc.joao.pk, esc.t_a1.pk)


def test_gestor_nao_matricula_estudante_invisivel_a_ele(esc):
    """Turma da escola dele, mas estudante cadastrado em outra escola e sem matrícula lá."""
    outro = Estudante.objects.create(
        rede=esc.rede_a, escola_cadastro=esc.a2, nome_completo="Cadastrado A2", data_nascimento=NASC
    )
    with pytest.raises(Http404):
        matricular(esc.u.gestor_a1, outro.pk, esc.t_a1.pk)


def test_estudante_de_outra_rede_e_404(esc):
    with pytest.raises(Http404):
        matricular(esc.u.superuser, esc.beto.pk, esc.t_a1.pk)


def test_sem_mfa_verificado_nao_matricula(esc):
    gestor = Usuario.objects.get(pk=esc.u.gestor_a1.pk)  # objeto novo: sem is_verified
    with pytest.raises(Http404):
        matricular(gestor, esc.joao.pk, esc.t_a1.pk)


def test_vinculo_vencido_perde_acesso(esc):
    v = Vinculo.objects.get(usuario=esc.sec_a1)
    v.inicio = esc.hoje - timedelta(days=10)
    v.fim = esc.hoje - timedelta(days=1)
    v.save()
    with pytest.raises(Http404):
        matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)


def test_superusuario_matricula_e_fica_marcado_como_privilegiado(esc):
    matricular(esc.u.superuser, esc.joao.pk, esc.t_a1.pk)
    r = RegistroAuditoria.objects.get(acao="matricula.criada")
    assert r.contexto["acesso_privilegiado"] is True


@pytest.mark.parametrize("valor", ["abc", "9999999", None, "' OR 1=1"])
def test_ids_hostis_viram_404(esc, valor):
    with pytest.raises(Http404):
        matricular(esc.u.gestor_a1, valor, esc.t_a1.pk)
    with pytest.raises(Http404):
        matricular(esc.u.gestor_a1, esc.joao.pk, valor)
    with pytest.raises(Http404):
        encerrar_matricula(esc.u.gestor_a1, valor, Situacao.CONCLUIDA)


# --- Regras de negócio -----------------------------------------------------------------------


def test_nao_matricula_duas_vezes_no_mesmo_ano(esc):
    matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)
    with pytest.raises(ValidationError):
        matricular(esc.sec_a1, esc.joao.pk, esc.t_a1_outra.pk)
    assert Matricula.objects.filter(situacao=Situacao.ATIVA).count() == 1


def test_pode_matricular_em_outro_ano(esc):
    matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)
    matricular(esc.sec_a1, esc.joao.pk, esc.t_a1_prox.pk)
    assert esc.joao.matriculas.count() == 2


def test_turma_lotada(esc):
    est3 = Estudante.objects.create(
        rede=esc.rede_a, escola_cadastro=esc.a1, nome_completo="Terceiro", data_nascimento=NASC
    )
    matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)
    matricular(esc.sec_a1, esc.maria.pk, esc.t_a1.pk)
    with pytest.raises(ValidationError, match="vagas"):
        matricular(esc.sec_a1, est3.pk, esc.t_a1.pk)


def test_encerrada_libera_a_vaga_e_permite_nova_matricula(esc):
    m = matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)
    matricular(esc.sec_a1, esc.maria.pk, esc.t_a1.pk)
    encerrar_matricula(esc.sec_a1, m.pk, Situacao.TRANSFERIDA, "mudou de cidade")
    matricular(esc.sec_a1, esc.joao.pk, esc.t_a1_outra.pk)  # estudante livre outra vez
    assert esc.t_a1.matriculas.filter(situacao=Situacao.ATIVA).count() == 1


def test_turma_encerrada_nao_recebe(esc):
    esc.t_a1.encerrada = True
    esc.t_a1.save()
    with pytest.raises(ValidationError):
        matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)


def test_encerrar_exige_motivo_para_transferencia_e_cancelamento(esc):
    m = matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)
    for situacao in (Situacao.TRANSFERIDA, Situacao.CANCELADA):
        with pytest.raises(ValidationError):
            encerrar_matricula(esc.sec_a1, m.pk, situacao, "  ")
    m.refresh_from_db()
    assert m.situacao == Situacao.ATIVA


def test_encerrar_com_situacao_invalida(esc):
    m = matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)
    for invalida in (Situacao.ATIVA, "aprovado", "", None):
        with pytest.raises(ValidationError):
            encerrar_matricula(esc.sec_a1, m.pk, invalida, "motivo valido")


def test_encerrar_duas_vezes_e_recusado(esc):
    m = matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)
    encerrar_matricula(esc.sec_a1, m.pk, Situacao.CONCLUIDA)
    with pytest.raises(ValidationError):
        encerrar_matricula(esc.sec_a1, m.pk, Situacao.CANCELADA, "motivo valido")
    m.refresh_from_db()
    assert m.situacao == Situacao.CONCLUIDA
    assert m.data_fim is not None


def test_professor_e_outra_escola_nao_encerram(esc):
    m = matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)
    with pytest.raises(PermissionDenied):
        encerrar_matricula(esc.u.prof_a1, m.pk, Situacao.CONCLUIDA)
    with pytest.raises(Http404):
        encerrar_matricula(esc.gestor_a2, m.pk, Situacao.CONCLUIDA)
    m.refresh_from_db()
    assert m.situacao == Situacao.ATIVA


def test_auditoria_de_matricula_e_encerramento(esc):
    m = matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)
    encerrar_matricula(esc.sec_a1, m.pk, Situacao.CANCELADA, "desistiu da vaga")
    criada = RegistroAuditoria.objects.get(acao="matricula.criada")
    assert criada.escola_id == esc.a1.pk
    assert criada.usuario_email == esc.sec_a1.email
    enc = RegistroAuditoria.objects.get(acao="matricula.encerrada")
    assert enc.antes == {"situacao": "ativa"}
    assert enc.depois == {"situacao": "cancelada"}
    assert enc.contexto["motivo"] == "desistiu da vaga"
    assert "acesso_privilegiado" not in criada.contexto


def test_nome_do_estudante_nao_vai_para_a_auditoria(esc):
    matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)
    texto = " ".join(f"{r.antes} {r.depois} {r.contexto}" for r in RegistroAuditoria.objects.all())
    assert "João" not in texto


# --- Estudantes ------------------------------------------------------------------------------


def test_cadastrar_estudante_e_visibilidade(esc):
    e = cadastrar_estudante(esc.sec_a1, esc.a1.pk, "  Ana   Fictícia ", NASC)
    assert e.nome_completo == "Ana Fictícia"
    assert e.rede_id == esc.rede_a.pk
    assert pol_estudantes.obter_estudante(esc.u.gestor_a1, e.pk) == e
    with pytest.raises(Http404):
        pol_estudantes.obter_estudante(esc.gestor_a2, e.pk)
    with pytest.raises(Http404):
        pol_estudantes.obter_estudante(esc.u.gestor_b1, e.pk)
    assert pol_estudantes.obter_estudante(esc.u.admin_a, e.pk) == e


def test_estudante_matriculado_fica_visivel_para_a_escola_da_turma(esc):
    with pytest.raises(Http404):
        pol_estudantes.obter_estudante(esc.gestor_a2, esc.joao.pk)
    # a secretaria de A1 pode matricular na turma de A1; para A2 seria necessário vê-lo antes
    matricular(esc.u.admin_a, esc.joao.pk, esc.t_a2.pk)
    assert pol_estudantes.obter_estudante(esc.gestor_a2, esc.joao.pk) == esc.joao


def test_listagem_de_estudantes_nao_vaza(esc):
    visiveis = set(pol_estudantes.estudantes_acessiveis(esc.u.gestor_a1))
    assert esc.joao in visiveis
    assert esc.beto not in visiveis
    assert set(pol_estudantes.estudantes_acessiveis(esc.u.gestor_b1)) == {esc.beto}


def test_cadastro_com_dados_invalidos(esc):
    for nome, nasc in [("", NASC), ("x" * 201, NASC), ("Ok", None), ("Ok", date.today())]:
        with pytest.raises(ValidationError):
            cadastrar_estudante(esc.sec_a1, esc.a1.pk, nome, nasc)


def test_cadastro_duplicado_e_recusado_e_nao_quebra_a_transacao(esc):
    with pytest.raises(ValidationError):
        cadastrar_estudante(esc.sec_a1, esc.a1.pk, "João Fictício", NASC)
    assert Estudante.objects.filter(nome_completo="João Fictício").count() == 1


def test_professor_nao_cadastra_e_escola_alheia_e_404(esc):
    with pytest.raises(PermissionDenied):
        cadastrar_estudante(esc.u.prof_a1, esc.a1.pk, "Novo", NASC)
    with pytest.raises(Http404):
        cadastrar_estudante(esc.sec_a1, esc.a2.pk, "Novo", NASC)


def test_auditoria_do_cadastro_nao_guarda_nome(esc):
    cadastrar_estudante(esc.sec_a1, esc.a1.pk, "Sigilosa Fictícia", NASC)
    r = RegistroAuditoria.objects.get(acao="estudante.cadastrado")
    assert "Sigilosa" not in f"{r.antes} {r.depois} {r.contexto} {r.entidade_id}"


# --- Restrições no banco (não dependem do serviço) -------------------------------------------


def _bruta(esc, **extra):
    campos = {
        "estudante": esc.joao,
        "turma": esc.t_a1,
        "data_inicio": esc.hoje,
        "situacao": Situacao.ATIVA,
    }
    campos.update(extra)
    return Matricula(**campos)


def test_banco_impede_duas_ativas_no_mesmo_ano(esc):
    _bruta(esc).save()
    with pytest.raises(IntegrityError), transaction.atomic():
        _bruta(esc, turma=esc.t_a1_outra).save()


@pytest.mark.parametrize(
    "extra",
    [
        {"situacao": Situacao.ATIVA, "data_fim": date(2026, 12, 1)},
        {"situacao": Situacao.CANCELADA, "data_fim": None},
        {"situacao": Situacao.CONCLUIDA, "data_fim": date(2000, 1, 1)},
    ],
)
def test_banco_impede_estados_incoerentes(esc, extra):
    with pytest.raises(IntegrityError), transaction.atomic():
        _bruta(esc, **extra).save()


def test_matricula_de_estudante_de_outra_rede_e_recusada_ate_no_model(esc):
    with pytest.raises(ValidationError):
        _bruta(esc, estudante=esc.beto).save()


def test_turma_com_ano_ou_etapa_de_outra_rede_e_recusada(esc):
    with pytest.raises(ValidationError):
        Turma.objects.create(
            escola=esc.a1,
            ano_letivo=esc.ano_b,
            etapa=esc.etapa,
            nome="X",
            turno="matutino",
            vagas=5,
        )
    with pytest.raises(ValidationError):
        Turma.objects.create(
            escola=esc.a1,
            ano_letivo=esc.ano,
            etapa=esc.etapa_b,
            nome="X",
            turno="matutino",
            vagas=5,
        )


def test_banco_impede_turma_sem_vagas_e_ano_invertido(esc):
    with pytest.raises(IntegrityError), transaction.atomic():
        Turma.objects.create(
            escola=esc.a1, ano_letivo=esc.ano, etapa=esc.etapa, nome="Z", turno="matutino", vagas=0
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        AnoLetivo.objects.create(
            rede=esc.rede_a, ano=2030, inicio=date(2030, 5, 1), fim=date(2030, 5, 1)
        )


def test_registros_academicos_nao_podem_ser_apagados_com_dependentes(esc):
    from django.db.models import ProtectedError

    matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)
    with pytest.raises(ProtectedError):
        esc.joao.delete()
    with pytest.raises(ProtectedError):
        esc.t_a1.delete()


# --- Concorrência (PostgreSQL) ---------------------------------------------------------------


def _em_paralelo(tarefas):
    resultados = []

    def rodar(tarefa):
        try:
            resultados.append(("ok", tarefa()))
        except (ValidationError, Http404) as exc:
            resultados.append(("recusado", exc))
        except Exception as exc:  # noqa: BLE001 - qualquer outra coisa é falha do teste
            resultados.append(("erro", exc))
        finally:
            connection.close()

    barreira = threading.Barrier(len(tarefas))

    def com_barreira(tarefa):
        barreira.wait()
        rodar(tarefa)

    fios = [threading.Thread(target=com_barreira, args=(t,)) for t in tarefas]
    for f in fios:
        f.start()
    for f in fios:
        f.join()
    return resultados


requer_postgres = pytest.mark.skipif(
    connection.vendor != "postgresql", reason="concorrência real só no PostgreSQL"
)


@requer_postgres
@pytest.mark.django_db(transaction=True)
def test_concorrencia_nao_ultrapassa_as_vagas(esc):
    turma = Turma.objects.create(
        escola=esc.a1, ano_letivo=esc.ano, etapa=esc.etapa, nome="Lotação", turno="noturno", vagas=3
    )
    estudantes = [
        Estudante.objects.create(
            rede=esc.rede_a,
            escola_cadastro=esc.a1,
            nome_completo=f"Concorrente {i}",
            data_nascimento=NASC,
        )
        for i in range(8)
    ]
    resultados = _em_paralelo(
        [lambda e=e: matricular(esc.sec_a1, e.pk, turma.pk) for e in estudantes]
    )
    assert [r for r in resultados if r[0] == "erro"] == []
    assert sum(1 for r in resultados if r[0] == "ok") == 3
    assert turma.matriculas.filter(situacao=Situacao.ATIVA).count() == 3


@requer_postgres
@pytest.mark.django_db(transaction=True)
def test_concorrencia_mesmo_estudante_em_duas_turmas_do_mesmo_ano(esc):
    resultados = _em_paralelo(
        [
            lambda: matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk),
            lambda: matricular(esc.sec_a1, esc.joao.pk, esc.t_a1_outra.pk),
            lambda: matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk),
        ]
    )
    assert [r for r in resultados if r[0] == "erro"] == []
    assert sum(1 for r in resultados if r[0] == "ok") == 1
    assert Matricula.objects.filter(estudante=esc.joao, situacao=Situacao.ATIVA).count() == 1


@requer_postgres
@pytest.mark.django_db(transaction=True)
def test_concorrencia_encerrar_a_mesma_matricula(esc):
    m = matricular(esc.sec_a1, esc.joao.pk, esc.t_a1.pk)
    resultados = _em_paralelo(
        [
            lambda s=s: encerrar_matricula(esc.sec_a1, m.pk, s, "motivo valido")
            for s in (Situacao.CANCELADA, Situacao.TRANSFERIDA, Situacao.CONCLUIDA)
        ]
    )
    assert [r for r in resultados if r[0] == "erro"] == []
    assert sum(1 for r in resultados if r[0] == "ok") == 1
    assert RegistroAuditoria.objects.filter(acao="matricula.encerrada").count() == 1
