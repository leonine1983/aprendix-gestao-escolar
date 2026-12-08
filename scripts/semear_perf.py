"""Semeia uma rede fictícia grande num banco DESCARTÁVEL para medir tempo (não é teste).

Uso: DB_NAME=aprendix_perf ... python scripts/semear_perf.py [escolas turmas estudantes aulas]
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
import django  # noqa: E402

django.setup()
from apps.estrutura_academica.demo import semear  # noqa: E402

args = [int(a) for a in sys.argv[1:5]] or [10, 8, 30, 40]
t0 = time.perf_counter()
r = semear(escolas=args[0], turmas=args[1], estudantes=args[2], aulas=args[3], ano=2026)
print("semeado em", round(time.perf_counter() - t0, 1), "s", r["totais"])
