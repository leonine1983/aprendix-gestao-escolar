"""Mede tempo de resposta (Django test Client, banco local) e analisa as consultas mais lentas.

Banco DESCARTÁVEL semeado por scripts/semear_perf.py. NÃO é teste de carga: uma requisição por
vez, sem rede, sem servidor web, sem concorrência. Serve para achar consultas caras.
Uso: DB_NAME=aprendix_perf ... python scripts/medir_desempenho.py [repeticoes]
"""

import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
import django  # noqa: E402

django.setup()
from django.db import connection  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from apps.estrutura_academica.models import Turma, TurmaDisciplina  # noqa: E402
from apps.identidade.models import Usuario  # noqa: E402
from apps.instituicoes.models import Escola, Papel, Vinculo  # noqa: E402
from apps.matriculas.models import Matricula  # noqa: E402
from tests.helpers import logar  # noqa: E402

REP = int(sys.argv[1]) if len(sys.argv) > 1 else 7
escola = Escola.objects.order_by("pk").first()
turma = Turma.objects.filter(escola=escola).order_by("pk").first()
grade = TurmaDisciplina.objects.filter(turma=turma, professor__isnull=False).first()
matricula = Matricula.objects.filter(turma=turma).first()


def de(papel):
    v = Vinculo.objects.filter(papel=papel).order_by("pk").first()
    return v.usuario


admin, professor = de(Papel.ADMIN_REDE), grade.professor
gestor = Usuario.objects.get(
    pk=Vinculo.objects.filter(papel=Papel.GESTOR, escola=escola).first().usuario_id
)
CASOS = [
    ("painel (admin da rede)", admin, reverse("portal:painel")),
    ("painel (gestor)", gestor, reverse("portal:painel")),
    ("painel (professor)", professor, reverse("portal:painel")),
    ("turma", gestor, reverse("portal:turma", args=[turma.pk])),
    ("frequência (professor)", professor, reverse("portal:frequencia", args=[grade.pk])),
    ("notas (professor)", professor, reverse("portal:notas", args=[grade.pk])),
    ("recuperação (professor)", professor, reverse("portal:recuperacao", args=[grade.pk])),
    ("fechamento (gestor)", gestor, reverse("portal:fechamento", args=[turma.pk])),
    ("boletim", gestor, reverse("portal:boletim", args=[matricula.pk])),
    ("indicadores (gestor)", gestor, reverse("portal:indicadores", args=[escola.pk])),
    ("API disciplinas (prof)", professor, reverse("v1:prof_disciplinas")),
    ("API pendências (prof)", professor, reverse("v1:prof_pendencias")),
    ("API estudantes (prof)", professor, reverse("v1:prof_estudantes", args=[grade.pk])),
]
coletadas = []


def espiar(execute, sql, params, many, context):
    t = time.perf_counter()
    try:
        return execute(sql, params, many, context)
    finally:
        coletadas.append((time.perf_counter() - t, sql, params))


print(f"Base: {Turma.objects.count()} turmas, {Matricula.objects.count()} matrículas")
print(f"{'cenário':<28}{'status':>7}{'consultas':>10}{'min ms':>9}{'mediana':>9}{'máx ms':>9}")
for nome, usuario, url in CASOS:
    cliente = logar(Client(HTTP_HOST="localhost"), usuario)
    cliente.get(url)  # aquece
    tempos, qs = [], 0
    for _ in range(REP):
        antes = len(coletadas)
        with connection.execute_wrapper(espiar):
            t = time.perf_counter()
            r = cliente.get(url)
            tempos.append((time.perf_counter() - t) * 1000)
        qs = len(coletadas) - antes
    print(
        f"{nome:<28}{r.status_code:>7}{qs:>10}{min(tempos):>9.0f}"
        f"{statistics.median(tempos):>9.0f}{max(tempos):>9.0f}"
    )

print("\nConsultas mais lentas (por execução; ANALYZE em transação revertida):")
vistas, lentas = set(), []
for dur, sql, params in sorted(coletadas, key=lambda x: -x[0]):
    chave = sql[:200]
    if chave in vistas or sql.lstrip().upper().startswith(("SAVEPOINT", "RELEASE")):
        continue
    vistas.add(chave)
    lentas.append((dur, sql, params))
    if len(lentas) == 8:
        break
with connection.cursor() as c:
    for dur, sql, params in lentas:
        print(f"\n--- {dur * 1000:.1f} ms: {sql[:230]}")
        try:
            c.execute("EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) " + sql, params)
            plano = [linha[0] for linha in c.fetchall()]
            print("\n".join("    " + p for p in plano[:14]))
        except Exception as e:  # noqa: BLE001
            print("    (não foi possível explicar:", type(e).__name__, ")")
