from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.estrutura_academica.demo import DemoJaExiste, semear


class Command(BaseCommand):
    help = (
        "Cria uma rede FICTÍCIA completa para demonstração e testes de escala. "
        "Nunca apaga nem altera dados existentes. Só em ambiente local de desenvolvimento."
    )

    def add_arguments(self, parser):
        parser.add_argument("--nome-rede", default="Rede Fictícia de Demonstração")
        parser.add_argument("--escolas", type=int, default=3)
        parser.add_argument("--turmas", type=int, default=4, help="por escola")
        parser.add_argument("--estudantes", type=int, default=20, help="por turma")
        parser.add_argument("--aulas", type=int, default=10, help="por disciplina")
        parser.add_argument("--semente", type=int, default=1)
        parser.add_argument(
            "--senha",
            help="Senha local de TODOS os usuários fictícios (só com DEBUG ligado). "
            "Sem ela as contas ficam sem senha utilizável. O MFA continua obrigatório.",
        )

    def handle(self, *args, **o):
        if not settings.DEBUG:
            raise CommandError("semear_demo só roda com DEBUG ligado (ambiente local).")
        try:
            r = semear(
                nome_rede=o["nome_rede"], escolas=o["escolas"], turmas=o["turmas"],
                estudantes=o["estudantes"], aulas=o["aulas"], semente=o["semente"],
                senha=o["senha"],
            )  # fmt: skip
        except DemoJaExiste as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Rede criada: {r['rede'].nome}"))
        for chave, n in r["totais"].items():
            self.stdout.write(f"  {chave}: {n}")
        self.stdout.write("Contas fictícias (e-mail):")
        for papel, email in r["acessos"].items():
            self.stdout.write(f"  {papel}: {email}")
