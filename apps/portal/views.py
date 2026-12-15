"""Telas do portal (templates Django, sem JavaScript inline, compatíveis com a CSP)."""

from datetime import date
from functools import wraps
from urllib.parse import urlencode

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from apps.avaliacao.boletim import (
    boletim_da_matricula,
    boletim_do_aluno,
    boletim_do_responsavel,
)
from apps.avaliacao.configuracao import (
    _autorizar_escopo as _autorizar_escopo_modelo,
)
from apps.avaliacao.configuracao import (
    atualizar_configuracao,
    configuracao_da_rede,
    criar_escala,
    criar_modelo,
    definir_criterios,
    definir_regra,
    modelo_aplicavel,
    nova_versao,
    parametros_da_regra,
    publicar_modelo,
    substituir_niveis,
)
from apps.avaliacao.fechamento import (
    _obter_turma as _turma_da_gestao,
)
from apps.avaliacao.fechamento import (
    fechar_ano,
    fechar_periodo,
    pendencias_do_periodo,
    reabrir_ano,
    reabrir_periodo,
)
from apps.avaliacao.lancamento import (
    criar_avaliacao,
    editar_avaliacao,
    excluir_avaliacao,
    lancar_notas_avaliacao,
    usa_criterios,
)
from apps.avaliacao.models import (
    Avaliacao,
    CampoExperiencia,
    ConceitoLancado,
    EscalaAvaliativa,
    EstadoFechamento,
    EstadoModelo,
    FechamentoPeriodo,
    Modalidade,
    ModeloAvaliacao,
    Nota,
    NotaAvaliacao,
    NotaRecuperacao,
    ResultadoFinal,
    SituacaoFinal,
    TipoEscala,
)
from apps.avaliacao.registros import (
    lancar_conceito,
    registrar_desenvolvimento,
    registrar_parecer,
    registros_da_matricula,
)
from apps.avaliacao.regras import avaliar_disciplina
from apps.avaliacao.services import (
    _exigir_pode_lancar_nota,
    calcular_resultados_da_grade,
    decidir_conselho,
    lancar_nota,
    lancar_recuperacao,
)
from apps.estrutura_academica import policies as pol_ano
from apps.estrutura_academica.models import (
    AnoLetivo,
    Disciplina,
    Etapa,
    PeriodoLetivo,
    Turma,
)
from apps.estrutura_academica.policies import e_admin_da_rede
from apps.estrutura_academica.services import (
    CAMPOS_OPERACIONAIS,
    MODELOS_PERIODO,
    ajustar_periodo,
    configurar_periodos,
)
from apps.frequencia.models import Frequencia, Presenca
from apps.frequencia.services import exigir_pode_lancar, obter_grade, registrar_frequencia
from apps.identidade import mfa
from apps.indicadores.services import indicadores_da_escola
from apps.instituicoes import policies
from apps.instituicoes.models import Escola, Rede
from apps.matriculas.models import Matricula
from apps.planejamento.services import PAPEIS_LEITORES

from . import acesso, guia


def _logado(view):
    @wraps(view)
    def interna(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if mfa.pendente(request.user):
            return redirect("identidade:mfa")
        return view(request, *args, **kwargs)

    return interna


ROTULOS_DISCIPLINA = {
    "sem_notas": "Sem notas",
    "aprovado": "Aprovado",
    "aprovado_recuperacao": "Aprovado na recuperação",
    "aprovado_conselho": "Aprovado pelo conselho",
    "abaixo_da_media": "Abaixo da média",
    "reprovado_recuperacao": "Reprovado na recuperação",
    "reprovado_faltas": "Reprovado por faltas",
}


def _linhas(b):
    """Alinha as notas de cada disciplina com a ordem dos períodos (o template não indexa dict)."""
    for d in b["disciplinas"]:
        d["rotulo"] = ROTULOS_DISCIPLINA.get(d["resultado"], d["resultado"])
        d["colunas"] = [d["notas_por_periodo"].get(p["ordem"]) for p in b["periodos"]]
    final = b["resultado_final"]
    if final:
        final["rotulo"] = SituacaoFinal(final["situacao"]).label
    return b


@require_GET
def inicio(request):
    """Página inicial pública. Quem já entrou vai direto ao painel."""
    if request.user.is_authenticated:
        return redirect("portal:painel")
    return render(request, "portal/inicio.html")


@_logado
@require_GET
def painel(request):
    return render(
        request,
        "portal/painel.html",
        {
            "turmas": acesso.turmas_da_equipe(request.user),
            "filhos": acesso.matriculas_do_responsavel(request.user),
            "minhas_matriculas": acesso.matriculas_do_aluno(request.user),
            "redes": acesso.redes_administradas(request.user),
            "escolas_indicadores": acesso.escolas_com_indicadores(request.user),
            "escolas_ia": acesso.escolas_com_ia(request.user),
            "escolas_comunicados": policies.escolas_acessiveis(request.user).order_by("nome")[:50],
            "recebe_comunicados": acesso.recebe_comunicados(request.user),
        },
    )


@_logado
@require_GET
def indicadores(request, pk):
    """Indicadores de gestão da escola; autorização e cálculo ficam no serviço."""
    ano = request.GET.get("ano")
    dados = indicadores_da_escola(
        request.user, _inteiro(pk), _inteiro(ano) if ano else None, request=request
    )
    anos = AnoLetivo.objects.filter(rede_id=dados["escola"].rede_id).order_by("-ano")
    return render(request, "portal/indicadores.html", {**dados, "anos": anos})


@_logado
@require_GET
def turma(request, pk):
    try:
        t = Turma.objects.select_related("escola", "ano_letivo").get(
            pk=int(pk), escola__in=policies.escolas_acessiveis(request.user)
        )
    except (Turma.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    if not acesso.turma_da_equipe(request.user, t):
        raise Http404
    matriculas = (
        Matricula.objects.filter(turma=t)
        .select_related("estudante")
        .order_by("estudante__nome_completo")
    )
    try:
        _autorizar_escopo_modelo(request.user, t.escola.rede, t.escola)
        personalizar = True
    except PermissionDenied:
        personalizar = False
    papeis = policies.papeis_na_escola(request.user, t.escola)
    ver_boletim = (
        bool(papeis & policies.PAPEIS_SECRETARIA)
        or request.user.is_superuser
        or t.grade.filter(professor=request.user).exists()
    )
    grades = []
    for g in t.grade.select_related("disciplina").order_by("disciplina__nome"):
        try:
            _exigir_pode_lancar_nota(request.user, g)
        except PermissionDenied:
            continue
        try:
            exigir_pode_lancar(request.user, g)
            g.pode_frequencia = True
        except PermissionDenied:
            g.pode_frequencia = False
        g.pode_planos = g.professor_id == request.user.pk or bool(papeis & PAPEIS_LEITORES)
        grades.append(g)
    return render(
        request,
        "portal/turma.html",
        {
            "turma": t,
            "matriculas": matriculas,
            "grades": grades,
            "ver_boletim": ver_boletim,
            "personalizar": personalizar,
            "gestao": bool(
                policies.papeis_na_escola(request.user, t.escola) & policies.PAPEIS_GESTAO
            )
            or request.user.is_superuser,
        },
    )


def _data(texto):
    try:
        return date.fromisoformat(texto)
    except (TypeError, ValueError):
        return None


@_logado
@require_http_methods(["GET", "POST"])
def frequencia(request, pk):
    """Lançamento de frequência de uma aula (a autorização e as regras são do serviço)."""
    grade = obter_grade(request.user, pk)
    exigir_pode_lancar(request.user, grade)
    dados = request.POST if request.method == "POST" else request.GET
    data = _data(dados.get("data")) or timezone.localdate()
    try:
        numero = int(dados.get("numero", 1))
    except ValueError:
        numero = 1
    matriculas = list(
        Matricula.objects.filter(turma=grade.turma, situacao="ativa")
        .select_related("estudante")
        .order_by("estudante__nome_completo")
    )
    erro = None
    if request.method == "POST":
        marcacoes = {m.pk: dados.get(f"m_{m.pk}", "") for m in matriculas if dados.get(f"m_{m.pk}")}
        try:
            registrar_frequencia(
                request.user, grade.pk, data, marcacoes, numero=numero, request=request
            )
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?data={data.isoformat()}&numero={numero}&salvo=1")
    atuais = dict(
        Frequencia.objects.filter(
            aula__turma_disciplina=grade, aula__data=data, aula__numero=numero
        ).values_list("matricula_id", "situacao")
    )
    escolhidas = {m.pk: dados.get(f"m_{m.pk}") for m in matriculas} if erro else atuais
    linhas = [{"m": m, "valor": escolhidas.get(m.pk) or Presenca.PRESENTE} for m in matriculas]
    return render(
        request,
        "portal/frequencia.html",
        {
            "grade": grade,
            "linhas": linhas,
            "data": data,
            "numero": numero,
            "erro": erro,
            "salvo": request.method == "GET" and dados.get("salvo") == "1",
            "opcoes": Presenca.choices,
        },
    )


@_logado
@require_http_methods(["GET", "POST"])
def notas(request, pk):
    """Lançamento direto de notas por período; regras e auditoria são do serviço `lancar_nota`."""
    grade = obter_grade(request.user, pk)
    _exigir_pode_lancar_nota(request.user, grade)
    periodos = list(
        PeriodoLetivo.objects.filter(ano_letivo_id=grade.turma.ano_letivo_id).order_by("ordem")
    )
    dados = request.POST if request.method == "POST" else request.GET
    escolhido = next((p for p in periodos if str(p.pk) == dados.get("periodo")), None)
    contexto = {"grade": grade, "periodos": periodos, "periodo": escolhido, "erro": None}
    if usa_criterios(grade) is not None:
        contexto["por_criterio"] = True
        return render(request, "portal/notas.html", contexto)
    matriculas = list(
        Matricula.objects.filter(turma=grade.turma, situacao="ativa")
        .select_related("estudante")
        .order_by("estudante__nome_completo")
    )
    erro = None
    if escolhido and request.method == "POST":
        digitados = {m.pk: dados.get(f"n_{m.pk}", "").strip() for m in matriculas}
        try:
            with transaction.atomic():  # tudo ou nada
                for matricula_id, texto in digitados.items():
                    if texto:
                        lancar_nota(
                            request.user,
                            grade.pk,
                            matricula_id,
                            escolhido.pk,
                            texto,
                            request=request,
                        )
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?periodo={escolhido.pk}&salvo=1")
    atuais = {}
    if escolhido:
        atuais = {
            n.matricula_id: n.valor
            for n in Nota.objects.filter(turma_disciplina=grade, periodo=escolhido)
        }
    linhas = [
        {
            "m": m,
            "valor": (digitados.get(m.pk) if erro else atuais.get(m.pk)) if escolhido else None,
        }
        for m in matriculas
    ]
    contexto.update(
        linhas=linhas,
        erro=erro,
        salvo=request.method == "GET" and dados.get("salvo") == "1",
    )
    return render(request, "portal/notas.html", contexto)


CHAVES = (
    "coordenador_pode_lancar",
    "escola_pode_personalizar",
    "dependencia_habilitada",
    "parecer_visivel_ao_responsavel",
)


def _rede_administrada(request, pk):
    """Rede acessível só a administrador da rede ou superusuário (403 com vínculo, 404 fora)."""
    try:
        rede = Rede.objects.get(pk=int(pk))
    except (Rede.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    if not (policies._superusuario(request.user) or e_admin_da_rede(request.user, rede.pk)):  # noqa: SLF001
        if policies.escolas_acessiveis(request.user).filter(rede=rede).exists():
            raise PermissionDenied
        raise Http404
    return rede


@_logado
@require_http_methods(["GET", "POST"])
def configuracao_avaliacao(request, pk):
    """Chaves da rede para a avaliação (só administrador da rede; regras no serviço)."""
    rede = _rede_administrada(request, pk)
    erro = None
    if request.method == "POST":
        campos = {nome: nome in request.POST for nome in CHAVES}
        limite = request.POST.get("dependencia_max_disciplinas", "").strip()
        try:
            campos["dependencia_max_disciplinas"] = int(limite) if limite else None
        except ValueError:
            erro = "O máximo de disciplinas em dependência deve ser um número inteiro."
        if erro is None:
            try:
                atualizar_configuracao(request.user, rede.pk, request=request, **campos)
            except ValidationError as exc:
                erro = " ".join(exc.messages)
            else:
                return redirect(f"{request.path}?salvo=1")
    config = configuracao_da_rede(rede.pk)
    if erro:
        valores = {nome: nome in request.POST for nome in CHAVES}
        valores["dependencia_max_disciplinas"] = request.POST.get("dependencia_max_disciplinas", "")
    else:
        valores = {nome: getattr(config, nome) for nome in CHAVES}
        valores["dependencia_max_disciplinas"] = config.dependencia_max_disciplinas
    return render(
        request,
        "portal/configuracao.html",
        {
            "rede": rede,
            "v": valores,
            "anos": AnoLetivo.objects.filter(rede=rede).order_by("-ano"),
            "erro": erro,
            "salvo": request.method == "GET" and request.GET.get("salvo") == "1",
        },
    )


def _data_do_texto(texto):
    """Aceita dd/mm/aaaa ou aaaa-mm-dd; qualquer outra coisa vira erro de validação."""
    texto = texto.strip()
    try:
        if "/" in texto:
            dia, mes, ano = texto.split("/")
            return date(int(ano), int(mes), int(dia))
        return date.fromisoformat(texto)
    except (ValueError, TypeError) as exc:
        raise ValidationError(f"Data inválida: {texto[:20]}.") from exc


def _periodos_do_texto(texto, maximo=24):
    """Uma linha por período: `Nome - início - fim`. Datas operacionais ficam em branco."""
    periodos = []
    for numero, linha in enumerate((texto or "").splitlines(), start=1):
        if not linha.strip():
            continue
        if len(periodos) >= maximo:
            raise ValidationError("Linhas demais.")
        partes = linha.rsplit(" - ", 2)
        if len(partes) != 3:
            raise ValidationError(f"Linha {numero}: use Nome - início - fim.")
        periodos.append(
            {
                "nome": partes[0],
                "inicio": _data_do_texto(partes[1]),
                "fim": _data_do_texto(partes[2]),
            }
        )
    return periodos


def _niveis_do_texto(texto):
    """Uma linha por nível, no formato `SIGLA - descrição`."""
    niveis = []
    for linha in (texto or "").splitlines():
        if not linha.strip():
            continue
        sigla, separador, descricao = linha.partition(" - ")
        if not separador:
            raise ValidationError("Use uma linha por nível no formato: SIGLA - descrição.")
        niveis.append({"sigla": sigla, "descricao": descricao})
    return niveis


@_logado
@require_http_methods(["GET", "POST"])
def escalas(request, pk):
    """Escalas de conceitos e habilidades da rede (regras e auditoria nos serviços)."""
    rede = _rede_administrada(request, pk)
    erro = None
    if request.method == "POST":
        try:
            niveis = _niveis_do_texto(request.POST.get("niveis", ""))
            if request.POST.get("acao") == "criar":
                criar_escala(
                    request.user,
                    rede.pk,
                    request.POST.get("nome", ""),
                    request.POST.get("tipo", ""),
                    niveis,
                    request=request,
                )
            elif request.POST.get("acao") == "niveis":
                escala_id = request.POST.get("escala", "")
                if not EscalaAvaliativa.objects.filter(pk=_inteiro(escala_id), rede=rede).exists():
                    raise Http404
                substituir_niveis(request.user, escala_id, niveis, request=request)
            else:
                raise ValidationError("Ação inválida.")
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?salvo=1")
    lista = [
        {
            "escala": e,
            "texto": "\n".join(f"{n.sigla} - {n.descricao}" for n in e.niveis.order_by("ordem")),
            "em_uso": e.modelos.exclude(estado="rascunho").exists(),
        }
        for e in EscalaAvaliativa.objects.filter(rede=rede).order_by("nome")
    ]
    return render(
        request,
        "portal/escalas.html",
        {
            "rede": rede,
            "escalas": lista,
            "tipos": TipoEscala.choices,
            "erro": erro,
            "salvo": request.method == "GET" and request.GET.get("salvo") == "1",
        },
    )


def _criterios_do_texto(texto):
    """Uma linha por critério, no formato `nome - pontos`."""
    criterios = []
    for linha in (texto or "").splitlines():
        if not linha.strip():
            continue
        nome, separador, pontos = linha.rpartition(" - ")
        if not separador:
            raise ValidationError("Use uma linha por critério no formato: nome - pontos.")
        criterios.append({"nome": nome, "pontuacao_maxima": pontos.strip().replace(",", ".")})
    return criterios


def _inteiro(texto):
    """Converte o id vindo do formulário; qualquer coisa que não seja número vira 0 (não existe)."""
    try:
        return int(texto)
    except (TypeError, ValueError):
        return 0


def _id_ou_none(texto):
    return (texto or "").strip() or None


@_logado
@require_http_methods(["GET", "POST"])
def modelos(request, pk):
    """Modelos de avaliação do ano (rascunho, publicação, nova versão); regras nos serviços."""
    ano = pol_ano.obter_ano_letivo(request.user, pk)  # 404 fora do escopo
    pol_ano.exigir_admin_da_rede(request.user, ano)  # 403 sem ser administrador
    erro = None
    if request.method == "POST":
        acao = request.POST.get("acao")
        try:
            if acao == "criar":
                modalidade = request.POST.get("modalidade", "")
                criterios = (
                    _criterios_do_texto(request.POST.get("criterios", ""))
                    if modalidade == Modalidade.NOTA_NUMERICA
                    else None
                )
                criar_modelo(
                    request.user,
                    ano.pk,
                    nome=request.POST.get("nome", ""),
                    modalidade=modalidade,
                    escola_id=_id_ou_none(request.POST.get("escola")),
                    etapa_id=_id_ou_none(request.POST.get("etapa")),
                    disciplina_id=_id_ou_none(request.POST.get("disciplina")),
                    escala_id=_id_ou_none(request.POST.get("escala")),
                    pontuacao_total=request.POST.get("pontuacao_total", "10"),
                    criterios=criterios,
                    request=request,
                )
            elif acao in ("publicar", "nova_versao"):
                alvo = ModeloAvaliacao.objects.filter(
                    pk=_inteiro(request.POST.get("modelo")), ano_letivo=ano
                ).first()
                if alvo is None:
                    raise Http404
                servico = publicar_modelo if acao == "publicar" else nova_versao
                servico(request.user, alvo.pk, request=request)
            else:
                raise ValidationError("Ação inválida.")
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?salvo=1")
    return render(
        request,
        "portal/modelos.html",
        {
            "ano": ano,
            "modelos": ModeloAvaliacao.objects.filter(ano_letivo=ano)
            .select_related("etapa", "escola", "escala", "disciplina")
            .order_by("nome", "-versao"),
            "modalidades": Modalidade.choices,
            "etapas": Etapa.objects.filter(rede_id=ano.rede_id).order_by("nome"),
            "escolas": Escola.objects.filter(rede_id=ano.rede_id).order_by("nome"),
            "disciplinas": Disciplina.objects.filter(rede_id=ano.rede_id).order_by("nome"),
            "escalas": EscalaAvaliativa.objects.filter(rede_id=ano.rede_id).order_by("nome"),
            "erro": erro,
            "salvo": request.method == "GET" and request.GET.get("salvo") == "1",
        },
    )


def _numero(texto):
    return (texto or "").strip().replace(",", ".")


@_logado
@require_http_methods(["GET", "POST"])
def modelo(request, pk):
    """Critérios e regra de resultado de um rascunho (regras e auditoria nos serviços)."""
    try:
        alvo = ModeloAvaliacao.objects.select_related("ano_letivo", "rede", "escola").get(
            pk=_inteiro(pk)
        )
    except ModeloAvaliacao.DoesNotExist as exc:
        raise Http404 from exc
    _autorizar_modelo(request, alvo)
    erro = None
    if request.method == "POST":
        try:
            if request.POST.get("acao") == "criterios":
                definir_criterios(
                    request.user,
                    alvo.pk,
                    _criterios_do_texto(request.POST.get("criterios", "")),
                    request=request,
                )
            elif request.POST.get("acao") == "regra":
                pesos = [
                    _inteiro(p) for p in request.POST.get("pesos", "").replace(",", " ").split()
                ]
                definir_regra(
                    request.user,
                    alvo.pk,
                    request=request,
                    formula=request.POST.get("formula", ""),
                    pesos=pesos,
                    media_minima=_numero(request.POST.get("media_minima")),
                    recuperacao=request.POST.get("recuperacao", ""),
                    percentual_faltas=_numero(request.POST.get("percentual_faltas")),
                    conselho_permitido="conselho_permitido" in request.POST,
                    permite_dependencia="permite_dependencia" in request.POST,
                )
            else:
                raise ValidationError("Ação inválida.")
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?salvo=1")
    regra = getattr(ModeloAvaliacao.objects.get(pk=alvo.pk), "regra", None)
    criterios = "\n".join(f"{c.nome} - {c.pontuacao_maxima}" for c in alvo.criterios.all())
    return render(
        request,
        "portal/modelo.html",
        {
            "m": alvo,
            "regra": regra,
            "pesos": " ".join(str(p) for p in (regra.pesos if regra else [])),
            "criterios": criterios,
            "editavel": alvo.estado == EstadoModelo.RASCUNHO,
            "formulas": [
                ("simples", "Média simples"),
                ("ponderada", "Média ponderada"),
                ("maior", "Maior nota"),
            ],
            "recuperacoes": [
                ("nenhuma", "Nenhuma"),
                ("substitui_se_maior", "Substitui a média se for maior"),
                ("media_das_duas", "Média entre a média e a recuperação"),
            ],
            "erro": erro,
            "salvo": request.method == "GET" and request.GET.get("salvo") == "1",
        },
    )


@_logado
@require_http_methods(["GET", "POST"])
def periodos(request, pk):
    """Períodos do ano letivo: modelo pronto e datas operacionais (regras nos serviços)."""
    ano = pol_ano.obter_ano_letivo(request.user, pk)  # 404 fora do escopo
    pol_ano.exigir_admin_da_rede(request.user, ano)  # 403 sem ser administrador
    erro = None
    if request.method == "POST":
        try:
            if request.POST.get("acao") == "modelo":
                configurar_periodos(
                    request.user, ano.pk, request.POST.get("modelo", ""), request=request
                )
            elif request.POST.get("acao") == "personalizado":
                configurar_periodos(
                    request.user,
                    ano.pk,
                    "personalizado",
                    _periodos_do_texto(request.POST.get("periodos", "")),
                    request=request,
                )
            elif request.POST.get("acao") == "ajustar":
                campos = {c: request.POST.get(c, "").strip() or None for c in CAMPOS_OPERACIONAIS}
                for c, v in campos.items():
                    if v is not None:
                        try:
                            campos[c] = date.fromisoformat(v)
                        except ValueError as exc:
                            raise ValidationError("Data inválida.") from exc
                ajustar_periodo(
                    request.user, request.POST.get("periodo", ""), request=request, **campos
                )
            else:
                raise ValidationError("Ação inválida.")
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?salvo=1")
    return render(
        request,
        "portal/periodos.html",
        {
            "ano": ano,
            "periodos": PeriodoLetivo.objects.filter(ano_letivo=ano).order_by("ordem"),
            "modelos": [(k, r + "s") for k, (r, _q) in MODELOS_PERIODO.items()],
            "erro": erro,
            "salvo": request.method == "GET" and request.GET.get("salvo") == "1",
        },
    )


@_logado
@require_http_methods(["GET", "POST"])
def avaliacoes(request, pk):
    """Avaliações por critério de uma disciplina; regras e auditoria nos serviços."""
    grade = obter_grade(request.user, pk)
    _exigir_pode_lancar_nota(request.user, grade)
    modelo = usa_criterios(grade)
    periodos_ = list(
        PeriodoLetivo.objects.filter(ano_letivo_id=grade.turma.ano_letivo_id).order_by("ordem")
    )
    dados = request.POST if request.method == "POST" else request.GET
    escolhido = next((p for p in periodos_ if str(p.pk) == dados.get("periodo")), None)
    erro = None
    if modelo is not None and escolhido and request.method == "POST":
        try:
            if request.POST.get("acao") == "criar":
                criar_avaliacao(
                    request.user,
                    grade.pk,
                    escolhido.pk,
                    _inteiro(request.POST.get("criterio")),
                    request.POST.get("descricao", ""),
                    _numero(request.POST.get("pontuacao_maxima")),
                    request=request,
                )
            elif request.POST.get("acao") == "excluir":
                alvo = Avaliacao.objects.filter(
                    pk=_inteiro(request.POST.get("avaliacao")),
                    turma_disciplina=grade,
                    periodo=escolhido,
                ).first()
                if alvo is None:
                    raise Http404
                excluir_avaliacao(request.user, alvo.pk, request=request)
            elif request.POST.get("acao") == "editar":
                alvo = Avaliacao.objects.filter(
                    pk=_inteiro(request.POST.get("avaliacao")),
                    turma_disciplina=grade,
                    periodo=escolhido,
                ).first()
                if alvo is None:
                    raise Http404
                pontos = request.POST.get("pontuacao_maxima")
                editar_avaliacao(
                    request.user,
                    alvo.pk,
                    descricao=request.POST.get("descricao"),  # ausente = não muda
                    pontuacao_maxima=_numero(pontos) if pontos else None,
                    request=request,
                )
            else:
                raise ValidationError("Ação inválida.")
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?periodo={escolhido.pk}&salvo=1")
    lista = []
    if modelo is not None and escolhido:
        lista = list(
            Avaliacao.objects.filter(turma_disciplina=grade, periodo=escolhido)
            .select_related("criterio")
            .annotate(total_notas=Count("notas"))
            .order_by("criterio__id", "id")
        )
    return render(
        request,
        "portal/avaliacoes.html",
        {
            "grade": grade,
            "modelo": modelo,
            "criterios": list(modelo.criterios.all()) if modelo else [],
            "periodos": periodos_,
            "periodo": escolhido,
            "avaliacoes": lista,
            "erro": erro,
            "salvo": request.method == "GET" and dados.get("salvo") == "1",
        },
    )


@_logado
@require_http_methods(["GET", "POST"])
def notas_avaliacao(request, pk):
    """Notas (em pontos) de uma avaliação; tudo ou nada em `lancar_notas_avaliacao`."""
    try:
        av = Avaliacao.objects.select_related(
            "turma_disciplina__turma", "turma_disciplina__disciplina", "periodo", "criterio"
        ).get(pk=_inteiro(pk))
    except Avaliacao.DoesNotExist as exc:
        raise Http404 from exc
    grade = obter_grade(request.user, av.turma_disciplina_id)  # 404 fora do escopo
    _exigir_pode_lancar_nota(request.user, grade)
    matriculas = list(
        Matricula.objects.filter(turma=grade.turma, situacao="ativa")
        .select_related("estudante")
        .order_by("estudante__nome_completo")
    )
    erro = None
    digitados = {}
    if request.method == "POST":
        digitados = {m.pk: request.POST.get(f"n_{m.pk}", "").strip() for m in matriculas}
        notas_ = {mid: _numero(t) for mid, t in digitados.items() if t}
        try:
            if notas_:
                lancar_notas_avaliacao(request.user, av.pk, notas_, request=request)
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?salvo=1")
    atuais = {n.matricula_id: n.valor for n in NotaAvaliacao.objects.filter(avaliacao=av)}
    return render(
        request,
        "portal/notas_avaliacao.html",
        {
            "av": av,
            "grade": grade,
            "linhas": [
                {"m": m, "valor": digitados.get(m.pk) if erro else atuais.get(m.pk)}
                for m in matriculas
            ],
            "erro": erro,
            "salvo": request.method == "GET" and request.GET.get("salvo") == "1",
        },
    )


@_logado
@require_http_methods(["GET", "POST"])
def conceitos(request, pk):
    """Lançamento de conceito ou habilidade por período; regras e auditoria em `lancar_conceito`."""
    grade = obter_grade(request.user, pk)
    _exigir_pode_lancar_nota(request.user, grade)
    modelo = modelo_aplicavel(grade)
    if modelo is not None and modelo.modalidade not in (
        Modalidade.CONCEITO,
        Modalidade.HABILIDADES,
    ):
        modelo = None
    periodos = list(
        PeriodoLetivo.objects.filter(ano_letivo_id=grade.turma.ano_letivo_id).order_by("ordem")
    )
    dados = request.POST if request.method == "POST" else request.GET
    escolhido = next((p for p in periodos if str(p.pk) == dados.get("periodo")), None)
    habilidade = modelo is not None and modelo.modalidade == Modalidade.HABILIDADES
    descritor = " ".join(dados.get("descritor", "").split()) if habilidade else ""
    contexto = {
        "grade": grade,
        "modelo": modelo,
        "periodos": periodos,
        "periodo": escolhido,
        "habilidade": habilidade,
        "descritor": descritor,
        "erro": None,
    }
    if modelo is None:
        return render(request, "portal/conceitos.html", contexto)
    niveis = list(modelo.escala.niveis.order_by("ordem"))
    matriculas = list(
        Matricula.objects.filter(turma=grade.turma, situacao="ativa")
        .select_related("estudante")
        .order_by("estudante__nome_completo")
    )
    erro = None
    escolhas = {}
    if escolhido and request.method == "POST":
        escolhas = {m.pk: dados.get(f"c_{m.pk}", "") for m in matriculas}
        try:
            with transaction.atomic():  # tudo ou nada
                for matricula_id, nivel_id in escolhas.items():
                    if nivel_id:
                        lancar_conceito(
                            request.user,
                            grade.pk,
                            matricula_id,
                            escolhido.pk,
                            nivel_id,
                            descritor=descritor,
                            request=request,
                        )
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            consulta = {"periodo": escolhido.pk, "salvo": 1}
            if descritor:
                consulta["descritor"] = descritor
            return redirect(f"{request.path}?{urlencode(consulta)}")
    atuais = {}
    if escolhido and (descritor or not habilidade):
        atuais = {
            c.matricula_id: str(c.nivel_id)
            for c in ConceitoLancado.objects.filter(
                turma_disciplina=grade, periodo=escolhido, descritor=descritor
            )
        }
    contexto.update(
        niveis=niveis,
        erro=erro,
        salvo=request.method == "GET" and dados.get("salvo") == "1",
        linhas=[
            {"m": m, "valor": escolhas.get(m.pk, "") if erro else atuais.get(m.pk, "")}
            for m in matriculas
        ],
    )
    return render(request, "portal/conceitos.html", contexto)


@_logado
@require_http_methods(["GET", "POST"])
def parecer(request, pk):
    """Parecer geral e desenvolvimento por campo de experiência; regras e auditoria nos serviços."""
    try:
        matricula = Matricula.objects.select_related(
            "estudante", "turma__escola", "turma__ano_letivo"
        ).get(pk=int(pk), turma__escola__in=policies.escolas_acessiveis(request.user))
    except (Matricula.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    registros = registros_da_matricula(request.user, matricula.pk)  # 404 sem relação com a turma
    periodos = list(
        PeriodoLetivo.objects.filter(ano_letivo_id=matricula.ano_letivo_id).order_by("ordem")
    )
    dados = request.POST if request.method == "POST" else request.GET
    escolhido = next((p for p in periodos if str(p.pk) == dados.get("periodo")), None)
    campos = CampoExperiencia.choices
    erro = None
    if escolhido and request.method == "POST":
        try:
            with transaction.atomic():  # tudo ou nada
                geral = dados.get("parecer", "").strip()
                if geral:
                    registrar_parecer(
                        request.user, matricula.pk, escolhido.pk, geral, request=request
                    )
                for valor, _rotulo in campos:
                    texto = dados.get(f"campo_{valor}", "").strip()
                    if texto:
                        registrar_desenvolvimento(
                            request.user, matricula.pk, escolhido.pk, valor, texto, request=request
                        )
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?periodo={escolhido.pk}&salvo=1")
    atual_geral, atuais = "", {}
    if escolhido:
        atual_geral = next(
            (
                p.texto
                for p in registros["pareceres"]
                if p.periodo_id == escolhido.pk and p.turma_disciplina_id is None
            ),
            "",
        )
        atuais = {
            r.campo: r.texto for r in registros["desenvolvimento"] if r.periodo_id == escolhido.pk
        }
    return render(
        request,
        "portal/parecer.html",
        {
            "matricula": matricula,
            "periodos": periodos,
            "periodo": escolhido,
            "erro": erro,
            "salvo": request.method == "GET" and dados.get("salvo") == "1",
            "geral": dados.get("parecer", "") if erro else atual_geral,
            "campos": [
                {
                    "valor": v,
                    "rotulo": r,
                    "texto": dados.get(f"campo_{v}", "") if erro else atuais.get(v, ""),
                }
                for v, r in campos
            ],
        },
    )


@_logado
@require_GET
def boletim(request, pk):
    return render(
        request,
        "portal/boletim.html",
        {"b": _linhas(boletim_da_matricula(request.user, pk, request=request))},
    )


@_logado
@require_GET
def boletim_responsavel(request, pk):
    return render(
        request,
        "portal/boletim.html",
        {"b": _linhas(boletim_do_responsavel(request.user, pk, request=request)), "externo": True},
    )


@_logado
@require_GET
def boletim_aluno(request, pk):
    return render(
        request,
        "portal/boletim.html",
        {"b": _linhas(boletim_do_aluno(request.user, pk, request=request)), "externo": True},
    )


def _autorizar_modelo(request, alvo):
    """Modelo da rede: administrador da rede. Modelo de escola: administrador da rede ou gestor
    da escola quando a rede permite personalizar. 404 fora do escopo, 403 sem papel."""
    if alvo.escola_id is None:
        return _rede_administrada(request, alvo.rede_id)
    policies.obter_escola(request.user, alvo.escola_id)
    return _autorizar_escopo_modelo(request.user, alvo.rede, alvo.escola)


def _decimal_simulador(texto, rotulo, maximo=None):
    """Número do formulário do simulador; vazio = None; inválido = ValidationError."""
    from decimal import Decimal, InvalidOperation

    texto = _numero(texto)
    if not texto:
        return None
    try:
        valor = Decimal(texto)
    except InvalidOperation as exc:
        raise ValidationError(f"{rotulo}: valor inválido.") from exc
    if not valor.is_finite() or valor < 0 or (maximo is not None and valor > maximo):
        raise ValidationError(f"{rotulo}: valor fora do limite.")
    return valor


@_logado
@require_http_methods(["GET", "POST"])
def simulador(request, pk):
    """Simula o cálculo de uma disciplina com a regra do modelo; não grava nada."""
    from decimal import Decimal

    try:
        alvo = ModeloAvaliacao.objects.select_related("ano_letivo", "rede", "escola").get(
            pk=_inteiro(pk)
        )
    except ModeloAvaliacao.DoesNotExist as exc:
        raise Http404 from exc
    _autorizar_modelo(request, alvo)
    periodos = list(PeriodoLetivo.objects.filter(ano_letivo=alvo.ano_letivo).order_by("ordem"))
    parametros = parametros_da_regra(getattr(alvo, "regra", None))
    campos = {f"n_{p.ordem}": request.POST.get(f"n_{p.ordem}", "") for p in periodos}
    for nome in ("recuperacao", "faltas", "carga_horaria"):
        campos[nome] = request.POST.get(nome, "")
    erro = calculo = None
    if request.method == "POST":
        try:
            notas = [
                (p.ordem, _decimal_simulador(campos[f"n_{p.ordem}"], p.nome, Decimal(10)))
                for p in periodos
            ]
            faltas = _decimal_simulador(campos["faltas"], "Faltas", Decimal(100000)) or 0
            carga = _decimal_simulador(campos["carga_horaria"], "Carga horária", Decimal(100000))
            calculo = avaliar_disciplina(
                notas,
                recuperacao=_decimal_simulador(campos["recuperacao"], "Recuperação", Decimal(10)),
                faltas=int(faltas),
                carga_horaria=int(carga) if carga else None,
                parametros=parametros,
            )
        except ValidationError as exc:
            erro = " ".join(exc.messages)
    return render(
        request,
        "portal/simulador.html",
        {
            "m": alvo,
            "periodos": [(p, campos[f"n_{p.ordem}"]) for p in periodos],
            "campos": campos,
            "p": parametros,
            "calculo": calculo,
            "rotulo": ROTULOS_DISCIPLINA.get(str(calculo.resultado)) if calculo else None,
            "erro": erro,
        },
    )


def _pode_ver_guia(usuario):
    return usuario.is_superuser or bool(acesso.redes_administradas(usuario))


@_logado
@require_GET
def guia_indice(request):
    """Guia de configuração da avaliação (só texto); para administradores de rede."""
    if not _pode_ver_guia(request.user):
        raise PermissionDenied
    return render(
        request,
        "portal/guia.html",
        {"titulo": guia.TITULO, "licoes": list(enumerate(guia.LICOES, start=1))},
    )


@_logado
@require_GET
def guia_licao(request, numero):
    if not _pode_ver_guia(request.user):
        raise PermissionDenied
    if not 1 <= numero <= len(guia.LICOES):
        raise Http404
    licao = guia.LICOES[numero - 1]
    anos, redes = [], acesso.redes_administradas(request.user)
    if redes:
        anos = list(AnoLetivo.objects.filter(rede__in=redes).order_by("-ano")[:3])
    return render(
        request,
        "portal/licao.html",
        {
            "licao": licao,
            "numero": numero,
            "total": len(guia.LICOES),
            "anterior": numero - 1 if numero > 1 else None,
            "proxima": numero + 1 if numero < len(guia.LICOES) else None,
            "redes": redes if licao["tela"][1] == "rede" else [],
            "anos": anos if licao["tela"][1] == "ano" else [],
            "tela": licao["tela"][0],
        },
    )


@_logado
@require_http_methods(["GET", "POST"])
def fechamento(request, pk):
    """Fechar/reabrir períodos da turma; regras, prazo e auditoria em `fechamento`."""
    t = _turma_da_gestao(request.user, _inteiro(pk))  # 404 fora do escopo, 403 sem gestão
    erro = None
    if request.method == "POST":
        periodo_id = _inteiro(request.POST.get("periodo"))
        try:
            if request.POST.get("acao") == "fechar":
                fechar_periodo(
                    request.user,
                    t.pk,
                    periodo_id,
                    permitir_pendencias="permitir_pendencias" in request.POST,
                    request=request,
                )
            elif request.POST.get("acao") == "reabrir":
                reabrir_periodo(
                    request.user,
                    t.pk,
                    periodo_id,
                    request.POST.get("justificativa", ""),
                    request=request,
                )
            elif request.POST.get("acao") == "fechar_ano":
                fechar_ano(
                    request.user,
                    t.pk,
                    evadidos=[_inteiro(x) for x in request.POST.getlist("evadido")],
                    request=request,
                )
            elif request.POST.get("acao") == "reabrir_ano":
                reabrir_ano(
                    request.user, t.pk, request.POST.get("justificativa", ""), request=request
                )
            else:
                raise ValidationError("Ação inválida.")
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?salvo=1")
    fechados = set(
        FechamentoPeriodo.objects.filter(turma=t, estado=EstadoFechamento.FECHADO).values_list(
            "periodo_id", flat=True
        )
    )
    resultados = list(
        ResultadoFinal.objects.filter(turma=t)
        .select_related("matricula__estudante")
        .order_by("matricula__estudante__nome_completo")
    )
    periodos = [
        {
            "periodo": p,
            "fechado": p.pk in fechados,
            "pendencias": len(pendencias_do_periodo(t, p)),
        }
        for p in PeriodoLetivo.objects.filter(ano_letivo_id=t.ano_letivo_id).order_by("ordem")
    ]
    return render(
        request,
        "portal/fechamento.html",
        {
            "turma": t,
            "periodos": periodos,
            "ano_fechado": bool(resultados),
            "resultados": resultados,
            "canceladas": Matricula.objects.filter(turma=t, situacao="cancelada")
            .select_related("estudante")
            .order_by("estudante__nome_completo")
            if not resultados
            else [],
            "erro": erro,
            "salvo": request.method == "GET" and request.GET.get("salvo") == "1",
        },
    )


PENDENTES_DE_CONSELHO = ("abaixo_da_media", "reprovado_recuperacao", "reprovado_faltas")


@_logado
@require_http_methods(["GET", "POST"])
def recuperacao(request, pk):
    """Recuperação (quem lança nota) e conselho (só gestão) de uma disciplina."""
    grade = obter_grade(request.user, pk)
    _exigir_pode_lancar_nota(request.user, grade)
    papeis = policies.papeis_na_escola(request.user, grade.turma.escola)
    gestao = bool(papeis & policies.PAPEIS_GESTAO) or request.user.is_superuser
    matriculas = list(
        Matricula.objects.filter(turma=grade.turma, situacao="ativa")
        .select_related("estudante")
        .order_by("estudante__nome_completo")
    )
    digitados, erro = {}, None
    if request.method == "POST":
        try:
            if request.POST.get("acao") == "recuperacao":
                digitados = {m.pk: request.POST.get(f"r_{m.pk}", "").strip() for m in matriculas}
                with transaction.atomic():  # tudo ou nada
                    for matricula_id, texto in digitados.items():
                        if texto:
                            lancar_recuperacao(
                                request.user, grade.pk, matricula_id, texto, request=request
                            )
            elif request.POST.get("acao") == "conselho":
                decidir_conselho(
                    request.user,
                    grade.pk,
                    _inteiro(request.POST.get("matricula")),
                    request.POST.get("justificativa", ""),
                    request=request,
                )
            else:
                raise ValidationError("Ação inválida.")
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?salvo=1")
    atuais = {
        r.matricula_id: r.valor for r in NotaRecuperacao.objects.filter(turma_disciplina=grade)
    }
    linhas = []
    calculos = calcular_resultados_da_grade(grade, matriculas)
    for m in matriculas:
        calculo = calculos[m.pk]
        resultado = str(calculo["resultado"])
        linhas.append(
            {
                "m": m,
                "media": calculo["media_final"],
                "resultado": ROTULOS_DISCIPLINA.get(resultado, resultado),
                "valor": digitados.get(m.pk) if erro and digitados else atuais.get(m.pk),
                "conselho": gestao and resultado in PENDENTES_DE_CONSELHO,
            }
        )
    return render(
        request,
        "portal/recuperacao.html",
        {
            "grade": grade,
            "linhas": linhas,
            "erro": erro,
            "salvo": request.method == "GET" and request.GET.get("salvo") == "1",
        },
    )


@_logado
@require_http_methods(["GET", "POST"])
def escola_modelos(request, pk):
    """Modelos de avaliação próprios da escola (personalização); regras nos serviços."""
    escola = policies.obter_escola(request.user, _inteiro(pk))  # 404 fora do escopo
    _autorizar_escopo_modelo(request.user, escola.rede, escola)  # 403 sem papel/chave
    anos = list(AnoLetivo.objects.filter(rede_id=escola.rede_id).order_by("-ano"))
    dados = request.POST if request.method == "POST" else request.GET
    ano = next((a for a in anos if str(a.pk) == dados.get("ano")), anos[0] if anos else None)
    erro = None
    if request.method == "POST" and ano is not None:
        acao = request.POST.get("acao")
        try:
            if acao == "criar":
                modalidade = request.POST.get("modalidade", "")
                criar_modelo(
                    request.user,
                    ano.pk,
                    nome=request.POST.get("nome", ""),
                    modalidade=modalidade,
                    escola_id=escola.pk,
                    etapa_id=_id_ou_none(request.POST.get("etapa")),
                    disciplina_id=_id_ou_none(request.POST.get("disciplina")),
                    escala_id=_id_ou_none(request.POST.get("escala")),
                    pontuacao_total=request.POST.get("pontuacao_total", "10"),
                    criterios=(
                        _criterios_do_texto(request.POST.get("criterios", ""))
                        if modalidade == Modalidade.NOTA_NUMERICA
                        else None
                    ),
                    request=request,
                )
            elif acao in ("publicar", "nova_versao"):
                alvo = ModeloAvaliacao.objects.filter(
                    pk=_inteiro(request.POST.get("modelo")), ano_letivo=ano, escola=escola
                ).first()
                if alvo is None:
                    raise Http404
                servico = publicar_modelo if acao == "publicar" else nova_versao
                servico(request.user, alvo.pk, request=request)
            else:
                raise ValidationError("Ação inválida.")
        except ValidationError as exc:
            erro = " ".join(exc.messages)
        else:
            return redirect(f"{request.path}?ano={ano.pk}&salvo=1")
    return render(
        request,
        "portal/escola_modelos.html",
        {
            "escola": escola,
            "anos": anos,
            "ano": ano,
            "modelos": ModeloAvaliacao.objects.filter(ano_letivo=ano, escola=escola)
            .select_related("etapa", "disciplina")
            .order_by("nome", "-versao")
            if ano
            else [],
            "modalidades": Modalidade.choices,
            "etapas": Etapa.objects.filter(rede_id=escola.rede_id).order_by("nome"),
            "disciplinas": Disciplina.objects.filter(rede_id=escola.rede_id).order_by("nome"),
            "escalas": EscalaAvaliativa.objects.filter(rede_id=escola.rede_id).order_by("nome"),
            "erro": erro,
            "salvo": request.method == "GET" and request.GET.get("salvo") == "1",
        },
    )
