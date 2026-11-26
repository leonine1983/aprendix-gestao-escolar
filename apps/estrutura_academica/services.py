from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404

from apps.auditoria.services import registrar
from apps.instituicoes import policies
from apps.instituicoes.models import Papel, Vinculo

from . import policies as pol
from .models import AnoLetivo, EventoCalendario, PeriodoLetivo, TipoEvento, TurmaDisciplina


def _contexto(usuario, escola):
    return {"acesso_privilegiado": True} if policies.acesso_privilegiado(usuario, escola) else {}


@transaction.atomic
def atribuir_professor(usuario, turma_disciplina_id, professor_id, *, request=None):
    """Atribui (ou, com `professor_id=None`, remove) o professor de uma disciplina da turma.

    Exige gestor ou administrador da rede. O professor precisa ter vínculo vigente de
    professor NA escola da turma.
    """
    try:
        grade = TurmaDisciplina.objects.select_related("turma__escola").get(
            pk=turma_disciplina_id, turma__escola__in=policies.escolas_acessiveis(usuario)
        )
    except (TurmaDisciplina.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    escola = grade.turma.escola
    policies.exigir_papel(usuario, escola, policies.PAPEIS_GESTAO)

    if professor_id is not None:
        valido = (
            Vinculo.objects.vigentes()
            .filter(usuario_id=professor_id, papel=Papel.PROFESSOR, escola=escola)
            .exists()
            if isinstance(professor_id, int) and not isinstance(professor_id, bool)
            else False
        )
        if not valido:
            raise ValidationError("O professor não tem vínculo vigente nesta escola.")

    grade = TurmaDisciplina.objects.select_for_update().get(pk=grade.pk)
    antes = {"professor_id": grade.professor_id}
    grade.professor_id = professor_id
    grade.save(update_fields=["professor"])
    registrar(
        "grade.professor_atribuido",
        "TurmaDisciplina",
        grade.pk,
        usuario=usuario,
        escola_id=escola.pk,
        antes=antes,
        depois={"professor_id": professor_id},
        contexto=_contexto(usuario, escola),
        request=request,
    )
    return grade


@transaction.atomic
def criar_evento(usuario, escola_id, data, tipo, descricao="", *, request=None):
    """Cria evento do calendário para a escola. Exige gestor ou administrador da rede."""
    escola = policies.obter_escola(usuario, escola_id)
    policies.exigir_papel(usuario, escola, policies.PAPEIS_GESTAO)
    if tipo not in TipoEvento.values or data is None:
        raise ValidationError("Evento inválido.")
    descricao = " ".join((descricao or "").split())[:150]
    try:
        with transaction.atomic():
            evento = EventoCalendario.objects.create(
                rede_id=escola.rede_id, escola=escola, data=data, tipo=tipo, descricao=descricao
            )
    except IntegrityError as exc:
        raise ValidationError("Já existe este evento nesta data.") from exc
    registrar(
        "calendario.evento_criado",
        "EventoCalendario",
        evento.pk,
        usuario=usuario,
        escola_id=escola.pk,
        depois={"data": data.isoformat(), "tipo": tipo},
        contexto=_contexto(usuario, escola),
        request=request,
    )
    return evento


# --- Períodos letivos configuráveis ----------------------------------------------------------

MODELOS_PERIODO = {
    "bimestral": ("Bimestre", 4),
    "trimestral": ("Trimestre", 3),
    "semestral": ("Semestre", 2),
}
MAX_PERIODOS = 12
CAMPOS_OPERACIONAIS = (
    "prazo_lancamento",
    "recuperacao_inicio",
    "recuperacao_fim",
    "fechamento_previsto",
)
CAMPOS_PERIODO = ("nome", "inicio", "fim", *CAMPOS_OPERACIONAIS)


def _dividir_ano(ano, quantidade, rotulo):
    """Divide o ano letivo em `quantidade` faixas contíguas de duração quase igual."""
    total = (ano.fim - ano.inicio).days + 1
    base, resto = divmod(total, quantidade)
    periodos, inicio = [], ano.inicio
    for i in range(quantidade):
        dias = base + (1 if i < resto else 0)
        fim = inicio + timedelta(days=dias - 1)
        periodos.append({"nome": f"{i + 1}º {rotulo}", "inicio": inicio, "fim": fim})
        inicio = fim + timedelta(days=1)
    return periodos


def _validar_periodos(ano, periodos):
    if not isinstance(periodos, list) or not 1 <= len(periodos) <= MAX_PERIODOS:
        raise ValidationError(f"Informe de 1 a {MAX_PERIODOS} períodos.")
    limpos, anterior_fim = [], None
    for item in periodos:
        if not isinstance(item, dict) or set(item) - set(CAMPOS_PERIODO):
            raise ValidationError("Período com campos inválidos.")
        nome = " ".join(str(item.get("nome") or "").split())
        inicio, fim = item.get("inicio"), item.get("fim")
        if not nome or len(nome) > 40:
            raise ValidationError("Nome de período inválido.")
        if not isinstance(inicio, date) or not isinstance(fim, date) or fim <= inicio:
            raise ValidationError("Datas do período inválidas.")
        if inicio < ano.inicio or fim > ano.fim:
            raise ValidationError("O período deve estar dentro do ano letivo.")
        if anterior_fim is not None and inicio <= anterior_fim:
            raise ValidationError("Os períodos não podem se sobrepor e devem estar em ordem.")
        anterior_fim = fim
        limpos.append({**item, "nome": nome})
    for item in limpos:
        _validar_datas_operacionais(item)
    return limpos


def _validar_datas_operacionais(d):
    for campo in CAMPOS_OPERACIONAIS:
        if d.get(campo) is not None and not isinstance(d[campo], date):
            raise ValidationError("Data inválida.")
    ri, rf = d.get("recuperacao_inicio"), d.get("recuperacao_fim")
    if (ri is None) != (rf is None) or (ri and rf < ri):
        raise ValidationError("Informe o início e o fim da recuperação (fim não antes do início).")
    if d.get("prazo_lancamento") and d["prazo_lancamento"] < d["inicio"]:
        raise ValidationError("O prazo de lançamento não pode ser antes do início do período.")


def _resumo(periodos):
    return [
        {"ordem": p.ordem, "nome": p.nome, "inicio": p.inicio.isoformat(), "fim": p.fim.isoformat()}
        for p in periodos
    ]


@transaction.atomic
def configurar_periodos(usuario, ano_letivo_id, modelo, periodos=None, *, request=None):
    """Define TODOS os períodos do ano letivo (bimestral, trimestral, semestral ou personalizado).

    Só administrador da rede. Substitui a configuração anterior, o que é recusado se algum
    período já tiver notas (a configuração usada nunca muda em silêncio).
    """
    ano = pol.obter_ano_letivo(usuario, ano_letivo_id)
    pol.exigir_admin_da_rede(usuario, ano)
    if modelo in MODELOS_PERIODO:
        rotulo, quantidade = MODELOS_PERIODO[modelo]
        if periodos is not None:
            raise ValidationError("Modelos prontos não aceitam períodos informados.")
        lista = _dividir_ano(ano, quantidade, rotulo)
    elif modelo == "personalizado":
        lista = periodos
    else:
        raise ValidationError("Modelo de períodos inválido.")
    lista = _validar_periodos(ano, lista)

    ano = AnoLetivo.objects.select_for_update().get(pk=ano.pk)
    atuais = list(PeriodoLetivo.objects.filter(ano_letivo=ano).order_by("ordem"))
    if PeriodoLetivo.objects.filter(ano_letivo=ano, notas__isnull=False).exists():
        raise ValidationError(
            "Já há notas lançadas neste ano letivo; a configuração não pode ser trocada."
        )
    antes = _resumo(atuais)
    PeriodoLetivo.objects.filter(ano_letivo=ano).delete()
    criados = [
        PeriodoLetivo.objects.create(ano_letivo=ano, ordem=i, **item)
        for i, item in enumerate(lista, start=1)
    ]
    registrar(
        "periodos.configurados",
        "AnoLetivo",
        ano.pk,
        usuario=usuario,
        antes={"periodos": antes} if antes else None,
        depois={"modelo": modelo, "periodos": _resumo(criados)},
        contexto={
            "rede_id": ano.rede_id,
            **({"acesso_privilegiado": True} if pol.privilegiado(usuario, ano) else {}),
        },
        request=request,
    )
    return criados


@transaction.atomic
def ajustar_periodo(usuario, periodo_id, *, request=None, **campos):
    """Altera um período. Com notas lançadas, só as datas operacionais podem mudar."""
    try:
        periodo = PeriodoLetivo.objects.select_related("ano_letivo").get(
            pk=periodo_id, ano_letivo__in=pol.anos_letivos_acessiveis(usuario)
        )
    except (PeriodoLetivo.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    ano = periodo.ano_letivo
    pol.exigir_admin_da_rede(usuario, ano)
    if not campos or set(campos) - set(CAMPOS_PERIODO):
        raise ValidationError("Campos inválidos.")
    ano = AnoLetivo.objects.select_for_update().get(pk=ano.pk)
    periodo = PeriodoLetivo.objects.get(pk=periodo.pk)
    if periodo.notas.exists() and set(campos) - set(CAMPOS_OPERACIONAIS):
        raise ValidationError("Período com notas: só prazos e datas operacionais podem mudar.")
    novo = {c: getattr(periodo, c) for c in CAMPOS_PERIODO}
    antes = {c: str(v) for c, v in novo.items()}
    novo.update(campos)
    outros = list(PeriodoLetivo.objects.filter(ano_letivo=ano).exclude(pk=periodo.pk))
    todos = sorted(
        [
            *({c: getattr(o, c) for c in CAMPOS_PERIODO} | {"_ordem": o.ordem} for o in outros),
            novo | {"_ordem": periodo.ordem},
        ],
        key=lambda d: d["_ordem"],
    )
    _validar_periodos(ano, [{k: v for k, v in d.items() if k != "_ordem"} for d in todos])
    novo["nome"] = " ".join(str(novo["nome"]).split())
    for campo, valor in novo.items():
        setattr(periodo, campo, valor)
    periodo.save()
    registrar(
        "periodo.ajustado",
        "PeriodoLetivo",
        periodo.pk,
        usuario=usuario,
        antes=antes,
        depois={c: str(getattr(periodo, c)) for c in CAMPOS_PERIODO},
        contexto={
            "rede_id": ano.rede_id,
            **({"acesso_privilegiado": True} if pol.privilegiado(usuario, ano) else {}),
        },
        request=request,
    )
    return periodo
