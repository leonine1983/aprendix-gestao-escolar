"""Configuração da avaliação: chaves da rede, escalas e modelos versionados.

Autorização: configuração da rede e escalas = administrador da rede. Modelo da rede =
administrador da rede. Modelo de escola = administrador da rede, ou gestor da escola se a
rede permitir (`escola_pode_personalizar`). Fora do escopo = 404; papel insuficiente = 403.
Modelo publicado é imutável: muda-se criando nova versão.
"""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone

from apps.auditoria.services import registrar
from apps.estrutura_academica.models import AnoLetivo, Disciplina, Etapa
from apps.estrutura_academica.policies import e_admin_da_rede
from apps.instituicoes import policies
from apps.instituicoes.models import Escola, Papel, Rede

from .models import (
    ConfiguracaoAvaliacao,
    CriterioAvaliacao,
    EscalaAvaliativa,
    EstadoModelo,
    Modalidade,
    ModeloAvaliacao,
    NivelEscala,
    RegraResultado,
    TipoEscala,
)
from .regras import FORMULAS, MODOS_RECUPERACAO, Formula, ModoRecuperacao, Parametros

CAMPOS_CONFIG = (
    "coordenador_pode_lancar",
    "escola_pode_personalizar",
    "dependencia_habilitada",
    "dependencia_max_disciplinas",
    "parecer_visivel_ao_responsavel",
)
CAMPOS_REGRA = (
    "formula",
    "pesos",
    "media_minima",
    "recuperacao",
    "percentual_faltas",
    "conselho_permitido",
    "permite_dependencia",
)
MAX_CRITERIOS = 10
MAX_NIVEIS = 10


# --- Escopo e autorização ------------------------------------------------------------------


def _super(usuario):
    return policies._superusuario(usuario)  # noqa: SLF001


def _obter_rede(usuario, rede_id):
    try:
        rede = Rede.objects.get(pk=int(rede_id))
    except (Rede.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    if not _super(usuario) and not policies.vinculos_vigentes(usuario).filter(rede=rede).exists():
        raise Http404
    return rede


def _exigir_admin(usuario, rede):
    if _super(usuario) or e_admin_da_rede(usuario, rede.pk):
        return
    raise PermissionDenied


def _contexto(usuario, rede, extra=None):
    ctx = {"rede_id": rede.pk, **(extra or {})}
    if _super(usuario) and not e_admin_da_rede(usuario, rede.pk):
        ctx["acesso_privilegiado"] = True
    return ctx


def configuracao_da_rede(rede_id):
    """Configuração salva ou, se não houver, os padrões (não gravados)."""
    return ConfiguracaoAvaliacao.objects.filter(rede_id=rede_id).first() or ConfiguracaoAvaliacao(
        rede_id=rede_id
    )


def _config_dict(c):
    return {campo: getattr(c, campo) for campo in CAMPOS_CONFIG}


# --- Chaves da rede ------------------------------------------------------------------------


@transaction.atomic
def atualizar_configuracao(usuario, rede_id, *, request=None, **campos):
    rede = _obter_rede(usuario, rede_id)
    _exigir_admin(usuario, rede)
    if not campos or set(campos) - set(CAMPOS_CONFIG):
        raise ValidationError("Campos de configuração inválidos.")
    for nome in (
        "coordenador_pode_lancar",
        "escola_pode_personalizar",
        "dependencia_habilitada",
        "parecer_visivel_ao_responsavel",
    ):
        if nome in campos and not isinstance(campos[nome], bool):
            raise ValidationError("Valor inválido.")
    if "dependencia_max_disciplinas" in campos:
        v = campos["dependencia_max_disciplinas"]
        if v is not None and (isinstance(v, bool) or not isinstance(v, int)):
            raise ValidationError("Limite de dependência inválido.")
    ConfiguracaoAvaliacao.objects.get_or_create(rede=rede)
    config = ConfiguracaoAvaliacao.objects.select_for_update().get(rede=rede)
    antes = _config_dict(config)
    for k, v in campos.items():
        setattr(config, k, v)
    if config.dependencia_habilitada:
        lim = config.dependencia_max_disciplinas
        if lim is None or not 1 <= lim <= 20:
            raise ValidationError("Informe o máximo de disciplinas em dependência (1 a 20).")
    else:
        config.dependencia_max_disciplinas = None
    config.save()
    depois = _config_dict(config)
    if depois != antes:
        registrar(
            "avaliacao.config_atualizada",
            "ConfiguracaoAvaliacao",
            config.pk,
            usuario=usuario,
            antes=antes,
            depois=depois,
            contexto=_contexto(usuario, rede),
            request=request,
        )
    return config


# --- Escalas -------------------------------------------------------------------------------


def _validar_niveis(niveis):
    if not isinstance(niveis, list) or not 2 <= len(niveis) <= MAX_NIVEIS:
        raise ValidationError(f"Informe de 2 a {MAX_NIVEIS} níveis.")
    limpos, siglas = [], set()
    for item in niveis:
        if not isinstance(item, dict) or set(item) - {"sigla", "descricao"}:
            raise ValidationError("Nível inválido.")
        sigla = " ".join(str(item.get("sigla") or "").split())
        descricao = " ".join(str(item.get("descricao") or "").split())
        if not sigla or len(sigla) > 10 or not descricao or len(descricao) > 100:
            raise ValidationError("Sigla (até 10) e descrição (até 100) são obrigatórias.")
        if sigla.casefold() in siglas:
            raise ValidationError("Siglas repetidas na escala.")
        siglas.add(sigla.casefold())
        limpos.append((sigla, descricao))
    return limpos


def _niveis_resumo(escala):
    return [[n.sigla, n.descricao] for n in escala.niveis.all()]


@transaction.atomic
def criar_escala(usuario, rede_id, nome, tipo, niveis, *, request=None):
    rede = _obter_rede(usuario, rede_id)
    _exigir_admin(usuario, rede)
    nome = " ".join(str(nome or "").split())
    if not nome or len(nome) > 60:
        raise ValidationError("Nome de escala inválido.")
    if tipo not in TipoEscala.values:
        raise ValidationError("Tipo de escala inválido.")
    limpos = _validar_niveis(niveis)
    if EscalaAvaliativa.objects.filter(rede=rede, nome=nome).exists():
        raise ValidationError("Já existe uma escala com este nome na rede.")
    escala = EscalaAvaliativa.objects.create(rede=rede, nome=nome, tipo=tipo)
    for i, (sigla, descricao) in enumerate(limpos, start=1):
        NivelEscala.objects.create(escala=escala, ordem=i, sigla=sigla, descricao=descricao)
    registrar(
        "avaliacao.escala_criada",
        "EscalaAvaliativa",
        escala.pk,
        usuario=usuario,
        depois={"nome": nome, "tipo": tipo, "niveis": _niveis_resumo(escala)},
        contexto=_contexto(usuario, rede),
        request=request,
    )
    return escala


@transaction.atomic
def substituir_niveis(usuario, escala_id, niveis, *, request=None):
    """Troca os níveis; recusado se a escala é usada por algum modelo publicado."""
    try:
        escala = EscalaAvaliativa.objects.select_for_update().get(pk=int(escala_id))
    except (EscalaAvaliativa.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    rede = _obter_rede(usuario, escala.rede_id)
    _exigir_admin(usuario, rede)
    limpos = _validar_niveis(niveis)
    if escala.modelos.exclude(estado=EstadoModelo.RASCUNHO).exists():
        raise ValidationError("A escala já é usada por um modelo publicado e não pode mudar.")
    antes = _niveis_resumo(escala)
    escala.niveis.all().delete()
    for i, (sigla, descricao) in enumerate(limpos, start=1):
        NivelEscala.objects.create(escala=escala, ordem=i, sigla=sigla, descricao=descricao)
    registrar(
        "avaliacao.escala_niveis_substituidos",
        "EscalaAvaliativa",
        escala.pk,
        usuario=usuario,
        antes={"niveis": antes},
        depois={"niveis": _niveis_resumo(escala)},
        contexto=_contexto(usuario, rede),
        request=request,
    )
    return escala


# --- Modelos de avaliação ------------------------------------------------------------------


def _decimal(valor, maximo=Decimal("1000")):
    if isinstance(valor, bool) or valor is None:
        raise ValidationError("Valor numérico inválido.")
    try:
        d = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError) as exc:
        raise ValidationError("Valor numérico inválido.") from exc
    if not d.is_finite() or d <= 0 or d > maximo or d != d.quantize(Decimal("0.01")):
        raise ValidationError("Use um valor positivo com até duas casas decimais.")
    return d.quantize(Decimal("0.01"))


def _validar_criterios(criterios):
    if not isinstance(criterios, list) or not 1 <= len(criterios) <= MAX_CRITERIOS:
        raise ValidationError(f"Informe de 1 a {MAX_CRITERIOS} critérios.")
    limpos, nomes = [], set()
    for item in criterios:
        if not isinstance(item, dict) or set(item) - {"nome", "pontuacao_maxima"}:
            raise ValidationError("Critério inválido.")
        nome = " ".join(str(item.get("nome") or "").split())
        if not nome or len(nome) > 60:
            raise ValidationError("Nome de critério inválido.")
        if nome.casefold() in nomes:
            raise ValidationError("Nomes de critério repetidos.")
        nomes.add(nome.casefold())
        limpos.append((nome, _decimal(item.get("pontuacao_maxima"))))
    return limpos


def _item_da_rede(modelo_cls, pk, rede, rotulo):
    if pk is None:
        return None
    try:
        return modelo_cls.objects.get(pk=int(pk), rede=rede)
    except (modelo_cls.DoesNotExist, ValueError, TypeError) as exc:
        raise ValidationError(f"{rotulo} inválido para esta rede.") from exc


def _autorizar_escopo(usuario, rede, escola):
    if escola is None:
        _exigir_admin(usuario, rede)
        return
    escola = policies.obter_escola(usuario, escola.pk)  # 404 fora do escopo
    papeis = policies.papeis_na_escola(usuario, escola)
    if _super(usuario) or Papel.ADMIN_REDE in papeis:
        return
    if Papel.GESTOR in papeis and configuracao_da_rede(rede.pk).escola_pode_personalizar:
        return
    raise PermissionDenied


def _validar_regra(campos):
    """Valida e normaliza os campos da regra (os não informados ficam no padrão)."""
    if not isinstance(campos, dict) or set(campos) - set(CAMPOS_REGRA):
        raise ValidationError("Campos de regra inválidos.")
    limpos = dict(campos)
    formula = limpos.get("formula", Formula.SIMPLES)
    if formula not in FORMULAS:
        raise ValidationError("Fórmula desconhecida.")
    pesos = limpos.get("pesos", [])
    if formula == Formula.PONDERADA:
        if (
            not isinstance(pesos, list)
            or not 1 <= len(pesos) <= 12
            or any(
                isinstance(p, bool) or not isinstance(p, int) or not 1 <= p <= 100 for p in pesos
            )
        ):
            raise ValidationError("Informe de 1 a 12 pesos inteiros de 1 a 100.")
    elif pesos:
        raise ValidationError("Pesos só existem na fórmula ponderada.")
    if limpos.get("recuperacao", ModoRecuperacao.SUBSTITUI_SE_MAIOR) not in MODOS_RECUPERACAO:
        raise ValidationError("Modo de recuperação desconhecido.")
    if "media_minima" in limpos:
        limpos["media_minima"] = _decimal(limpos["media_minima"], Decimal("10"))
    if "percentual_faltas" in limpos:
        limpos["percentual_faltas"] = _decimal(limpos["percentual_faltas"], Decimal("100"))
    for nome in ("conselho_permitido", "permite_dependencia"):
        if nome in limpos and not isinstance(limpos[nome], bool):
            raise ValidationError("Valor inválido.")
    limpos["formula"], limpos["pesos"] = formula, pesos
    return limpos


def _regra_dict(m):
    r = getattr(m, "regra", None)
    if r is None:
        return None
    return {
        "formula": r.formula,
        "pesos": r.pesos,
        "media_minima": str(r.media_minima),
        "recuperacao": r.recuperacao,
        "percentual_faltas": str(r.percentual_faltas),
        "conselho_permitido": r.conselho_permitido,
        "permite_dependencia": r.permite_dependencia,
    }


def parametros_da_regra(regra):
    """Converte a regra gravada em parâmetros puros; sem regra, o padrão confirmado."""
    if regra is None:
        return Parametros()
    return Parametros(
        formula=regra.formula,
        pesos=tuple(regra.pesos),
        media_minima=regra.media_minima,
        recuperacao=regra.recuperacao,
        percentual_faltas=regra.percentual_faltas,
        conselho_permitido=regra.conselho_permitido,
        permite_dependencia=regra.permite_dependencia,
    )


def parametros_da_grade(turma_disciplina):
    """Parâmetros de resultado da disciplina da turma (modelo aplicável ou padrão)."""
    modelo = modelo_aplicavel(turma_disciplina)
    if modelo is None:
        return Parametros()
    return parametros_da_regra(RegraResultado.objects.filter(modelo=modelo).first())


def _resumo_modelo(m):
    return {
        "nome": m.nome,
        "versao": m.versao,
        "modalidade": m.modalidade,
        "estado": m.estado,
        "escola_id": m.escola_id,
        "etapa_id": m.etapa_id,
        "disciplina_id": m.disciplina_id,
        "pontuacao_total": str(m.pontuacao_total),
        "criterios": [[c.nome, str(c.pontuacao_maxima)] for c in m.criterios.all()],
        "regra": _regra_dict(m),
    }


def _gravar_criterios(modelo, limpos):
    modelo.criterios.all().delete()
    for i, (nome, pontos) in enumerate(limpos, start=1):
        CriterioAvaliacao.objects.create(modelo=modelo, ordem=i, nome=nome, pontuacao_maxima=pontos)


def _proxima_versao(ano, escola_id, etapa_id, disciplina_id):
    ultimas = ModeloAvaliacao.objects.filter(
        ano_letivo=ano, escola_id=escola_id, etapa_id=etapa_id, disciplina_id=disciplina_id
    ).order_by("-versao")
    ultima = ultimas.first()
    return (ultima.versao if ultima else 0) + 1


@transaction.atomic
def criar_modelo(
    usuario,
    ano_letivo_id,
    *,
    nome,
    modalidade,
    escola_id=None,
    etapa_id=None,
    disciplina_id=None,
    escala_id=None,
    pontuacao_total=10,
    criterios=None,
    regra=None,
    request=None,
):
    """Cria um modelo em rascunho (versão seguinte do escopo)."""
    try:
        ano = AnoLetivo.objects.get(pk=int(ano_letivo_id))
    except (AnoLetivo.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    rede = _obter_rede(usuario, ano.rede_id)
    escola = _item_da_rede(Escola, escola_id, rede, "Escola")
    _autorizar_escopo(usuario, rede, escola)
    nome = " ".join(str(nome or "").split())
    if not nome or len(nome) > 80:
        raise ValidationError("Nome do modelo inválido.")
    if modalidade not in Modalidade.values:
        raise ValidationError("Modalidade inválida.")
    etapa = _item_da_rede(Etapa, etapa_id, rede, "Etapa")
    disciplina = _item_da_rede(Disciplina, disciplina_id, rede, "Disciplina")
    escala = _item_da_rede(EscalaAvaliativa, escala_id, rede, "Escala")
    if modalidade in (Modalidade.CONCEITO, Modalidade.HABILIDADES):
        esperado = (
            TipoEscala.CONCEITO if modalidade == Modalidade.CONCEITO else TipoEscala.HABILIDADE
        )
        if escala is None or escala.tipo != esperado:
            raise ValidationError("Esta modalidade exige uma escala do tipo correspondente.")
    elif escala is not None:
        raise ValidationError("Esta modalidade não usa escala.")
    if modalidade == Modalidade.NOTA_NUMERICA:
        total = _decimal(pontuacao_total, Decimal("100"))
        limpos = _validar_criterios(criterios) if criterios is not None else None
    else:
        total = Decimal("10.00")
        limpos = None
        if criterios is not None:
            raise ValidationError("Critérios só existem em modelos de nota numérica.")

    regra_limpa = _validar_regra(regra) if regra is not None else None
    AnoLetivo.objects.select_for_update().get(pk=ano.pk)  # serializa as versões do escopo
    modelo = ModeloAvaliacao.objects.create(
        rede=rede,
        escola=escola,
        ano_letivo=ano,
        etapa=etapa,
        disciplina=disciplina,
        nome=nome,
        versao=_proxima_versao(
            ano,
            escola.pk if escola else None,
            etapa_id and etapa.pk,
            disciplina_id and disciplina.pk,
        ),
        modalidade=modalidade,
        pontuacao_total=total,
        escala=escala,
        criado_por=usuario,
    )
    if limpos:
        _gravar_criterios(modelo, limpos)
    if regra_limpa is not None:
        RegraResultado.objects.create(modelo=modelo, **regra_limpa)
    registrar(
        "avaliacao.modelo_criado",
        "ModeloAvaliacao",
        modelo.pk,
        usuario=usuario,
        escola_id=escola.pk if escola else None,
        depois=_resumo_modelo(modelo),
        contexto=_contexto(usuario, rede),
        request=request,
    )
    return modelo


def _obter_modelo(usuario, modelo_id, *, travar=False):
    qs = ModeloAvaliacao.objects.select_related("rede", "escola")
    if travar:
        qs = qs.select_for_update(of=("self",))
    try:
        modelo = qs.get(pk=int(modelo_id))
    except (ModeloAvaliacao.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    _obter_rede(usuario, modelo.rede_id)
    _autorizar_escopo(usuario, modelo.rede, modelo.escola)
    return modelo


@transaction.atomic
def definir_criterios(usuario, modelo_id, criterios, *, request=None):
    """Substitui os critérios de um rascunho."""
    modelo = _obter_modelo(usuario, modelo_id, travar=True)
    if modelo.estado != EstadoModelo.RASCUNHO:
        raise ValidationError("Modelo publicado não pode ser alterado; crie uma nova versão.")
    if modelo.modalidade != Modalidade.NOTA_NUMERICA:
        raise ValidationError("Critérios só existem em modelos de nota numérica.")
    limpos = _validar_criterios(criterios)
    antes = _resumo_modelo(modelo)
    _gravar_criterios(modelo, limpos)
    registrar(
        "avaliacao.modelo_criterios_definidos",
        "ModeloAvaliacao",
        modelo.pk,
        usuario=usuario,
        escola_id=modelo.escola_id,
        antes=antes,
        depois=_resumo_modelo(modelo),
        contexto=_contexto(usuario, modelo.rede),
        request=request,
    )
    return modelo


@transaction.atomic
def definir_regra(usuario, modelo_id, *, request=None, **campos):
    """Define (ou redefine) a regra de resultado de um rascunho."""
    modelo = _obter_modelo(usuario, modelo_id, travar=True)
    if modelo.estado != EstadoModelo.RASCUNHO:
        raise ValidationError("Modelo publicado não pode ser alterado; crie uma nova versão.")
    limpos = _validar_regra(campos)
    antes = _resumo_modelo(modelo)
    RegraResultado.objects.filter(modelo=modelo).delete()
    RegraResultado.objects.create(modelo=modelo, **limpos)
    modelo = ModeloAvaliacao.objects.get(pk=modelo.pk)
    registrar(
        "avaliacao.modelo_regra_definida",
        "ModeloAvaliacao",
        modelo.pk,
        usuario=usuario,
        escola_id=modelo.escola_id,
        antes=antes,
        depois=_resumo_modelo(modelo),
        contexto=_contexto(usuario, modelo.rede),
        request=request,
    )
    return modelo


@transaction.atomic
def publicar_modelo(usuario, modelo_id, *, request=None):
    """Publica o rascunho: a soma dos critérios deve fechar a pontuação total."""
    modelo = _obter_modelo(usuario, modelo_id, travar=True)
    if modelo.estado != EstadoModelo.RASCUNHO:
        raise ValidationError("Só rascunhos podem ser publicados.")
    if modelo.modalidade == Modalidade.NOTA_NUMERICA:
        criterios = list(modelo.criterios.all())
        if not criterios:
            raise ValidationError("Defina os critérios antes de publicar.")
        soma = sum((c.pontuacao_maxima for c in criterios), Decimal("0"))
        if soma != modelo.pontuacao_total:
            raise ValidationError(
                f"A soma dos critérios ({soma}) deve ser igual à pontuação total "
                f"({modelo.pontuacao_total})."
            )
    regra = RegraResultado.objects.filter(modelo=modelo).first()
    if regra is None:
        regra = RegraResultado.objects.create(modelo=modelo)  # padrão explícito e congelado
    if regra.formula == Formula.PONDERADA:
        quantidade = modelo.ano_letivo.periodos.count()
        if len(regra.pesos) != quantidade:
            raise ValidationError(
                f"A fórmula ponderada precisa de um peso por período ({quantidade} períodos)."
            )
    modelo = ModeloAvaliacao.objects.select_related("rede", "escola").get(pk=modelo.pk)
    antes = _resumo_modelo(modelo)
    ModeloAvaliacao.objects.filter(
        ano_letivo=modelo.ano_letivo,
        escola=modelo.escola,
        etapa=modelo.etapa,
        disciplina=modelo.disciplina,
        estado=EstadoModelo.PUBLICADO,
    ).update(estado=EstadoModelo.SUBSTITUIDO)
    ModeloAvaliacao.objects.filter(pk=modelo.pk).update(
        estado=EstadoModelo.PUBLICADO, publicado_em=timezone.now()
    )
    modelo.refresh_from_db()
    registrar(
        "avaliacao.modelo_publicado",
        "ModeloAvaliacao",
        modelo.pk,
        usuario=usuario,
        escola_id=modelo.escola_id,
        antes=antes,
        depois=_resumo_modelo(modelo),
        contexto=_contexto(usuario, modelo.rede),
        request=request,
    )
    return modelo


@transaction.atomic
def nova_versao(usuario, modelo_id, *, request=None):
    """Copia o modelo (qualquer estado) para um novo rascunho com versão seguinte."""
    origem = _obter_modelo(usuario, modelo_id)
    AnoLetivo.objects.select_for_update().get(pk=origem.ano_letivo_id)
    novo = ModeloAvaliacao.objects.create(
        rede=origem.rede,
        escola=origem.escola,
        ano_letivo=origem.ano_letivo,
        etapa=origem.etapa,
        disciplina=origem.disciplina,
        nome=origem.nome,
        versao=_proxima_versao(
            origem.ano_letivo, origem.escola_id, origem.etapa_id, origem.disciplina_id
        ),
        modalidade=origem.modalidade,
        pontuacao_total=origem.pontuacao_total,
        escala=origem.escala,
        criado_por=usuario,
    )
    _gravar_criterios(novo, [(c.nome, c.pontuacao_maxima) for c in origem.criterios.all()])
    regra_origem = RegraResultado.objects.filter(modelo=origem).first()
    if regra_origem is not None:
        RegraResultado.objects.create(
            modelo=novo, **{c: getattr(regra_origem, c) for c in CAMPOS_REGRA}
        )
    registrar(
        "avaliacao.modelo_versionado",
        "ModeloAvaliacao",
        novo.pk,
        usuario=usuario,
        escola_id=novo.escola_id,
        depois={**_resumo_modelo(novo), "origem_id": origem.pk},
        contexto=_contexto(usuario, novo.rede),
        request=request,
    )
    return novo


def _melhor(candidatos):
    def pontos(m):
        return (m.disciplina_id is not None, m.etapa_id is not None, m.escola_id is not None)

    return max(candidatos, key=pontos, default=None)


def modelo_aplicavel(turma_disciplina):
    """Modelo publicado que vale para a disciplina da turma, ou None.

    Precedência: disciplina > etapa > escola > rede (nesta ordem de especificidade).
    """
    turma = turma_disciplina.turma
    candidatos = ModeloAvaliacao.objects.filter(
        ano_letivo_id=turma.ano_letivo_id,
        rede_id=turma.escola.rede_id,
        estado=EstadoModelo.PUBLICADO,
    ).filter(
        Q(escola__isnull=True) | Q(escola_id=turma.escola_id),
        Q(etapa__isnull=True) | Q(etapa_id=turma.etapa_id),
        Q(disciplina__isnull=True) | Q(disciplina_id=turma_disciplina.disciplina_id),
    )
    return _melhor(candidatos)


def modelo_da_turma(turma):
    """Modelo publicado da turma como um todo (sem disciplina), ou None."""
    candidatos = ModeloAvaliacao.objects.filter(
        ano_letivo_id=turma.ano_letivo_id,
        rede_id=turma.escola.rede_id,
        estado=EstadoModelo.PUBLICADO,
        disciplina__isnull=True,
    ).filter(
        Q(escola__isnull=True) | Q(escola_id=turma.escola_id),
        Q(etapa__isnull=True) | Q(etapa_id=turma.etapa_id),
    )
    return _melhor(candidatos)
