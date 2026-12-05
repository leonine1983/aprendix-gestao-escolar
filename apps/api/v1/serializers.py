from rest_framework import serializers

from apps.avaliacao.models import CampoExperiencia


class SaudeSerializer(serializers.Serializer):
    status = serializers.CharField()
    versao = serializers.CharField()


class RotuloIdSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    nome = serializers.CharField()


class VinculoSerializer(serializers.Serializer):
    papel = serializers.CharField()
    papel_rotulo = serializers.CharField()
    rede = RotuloIdSerializer()
    escola = RotuloIdSerializer(allow_null=True)
    inicio = serializers.DateField()
    fim = serializers.DateField(allow_null=True)


class PerfilSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    nome = serializers.CharField()
    email = serializers.EmailField()
    vinculos = VinculoSerializer(many=True)


class ErroSerializer(serializers.Serializer):
    """Corpo de todo erro da API."""

    codigo = serializers.CharField(help_text="Código estável, para o app decidir o que fazer.")
    mensagem = serializers.CharField(help_text="Texto para pessoas; pode mudar.")
    detalhes = serializers.JSONField(allow_null=True, help_text="Erros por campo, se houver.")


class DisciplinaDoProfessorSerializer(serializers.Serializer):
    id = serializers.IntegerField(help_text="Id da disciplina na turma (grade).")
    disciplina = serializers.CharField(source="disciplina.nome")
    turma = serializers.CharField(source="turma.nome")
    escola = RotuloIdSerializer(source="turma.escola")
    ano_letivo = serializers.IntegerField(source="turma.ano_letivo.ano")


class EstudanteDaTurmaSerializer(serializers.Serializer):
    matricula = serializers.IntegerField(source="pk", help_text="Id a usar nos lançamentos.")
    nome = serializers.CharField(source="estudante.nome_completo")


class MarcacaoSerializer(serializers.Serializer):
    matricula = serializers.IntegerField(min_value=1)
    situacao = serializers.ChoiceField(choices=["presente", "falta", "justificada"])


class FrequenciaEntradaSerializer(serializers.Serializer):
    data = serializers.DateField()
    numero = serializers.IntegerField(min_value=1, max_value=20, default=1)
    marcacoes = MarcacaoSerializer(many=True, allow_empty=False, max_length=200)

    def validate_marcacoes(self, valor):
        ids = [m["matricula"] for m in valor]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Matrícula repetida.")
        return valor


class FrequenciaSerializer(serializers.Serializer):
    data = serializers.DateField()
    numero = serializers.IntegerField()
    marcacoes = MarcacaoSerializer(many=True)


class MatriculaDoResponsavelSerializer(serializers.Serializer):
    matricula = serializers.IntegerField(source="pk", help_text="Id a usar no boletim.")
    estudante = serializers.CharField(source="estudante.nome_completo")
    turma = serializers.CharField(source="turma.nome")
    escola = RotuloIdSerializer(source="turma.escola")
    ano_letivo = serializers.IntegerField(source="ano_letivo.ano")


class PeriodoSerializer(serializers.Serializer):
    ordem = serializers.IntegerField()
    nome = serializers.CharField()


class NotaDoPeriodoSerializer(serializers.Serializer):
    periodo = serializers.IntegerField(help_text="Ordem do período.")
    valor = serializers.DecimalField(max_digits=5, decimal_places=2, coerce_to_string=True)


class DisciplinaBoletimSerializer(serializers.Serializer):
    disciplina = serializers.CharField()
    notas = NotaDoPeriodoSerializer(many=True)
    media_final = serializers.DecimalField(
        max_digits=5, decimal_places=2, allow_null=True, coerce_to_string=True
    )
    resultado = serializers.CharField()
    faltas = serializers.IntegerField()
    explicacao = serializers.ListField(
        child=serializers.DictField(), help_text="Passos do cálculo; formato livre, só para exibir."
    )


class ResultadoFinalSerializer(serializers.Serializer):
    situacao = serializers.CharField()
    explicacao = serializers.JSONField()


class ParecerSerializer(serializers.Serializer):
    periodo = serializers.CharField()
    ordem = serializers.IntegerField()
    texto = serializers.CharField()


class BoletimSerializer(serializers.Serializer):
    matricula = serializers.IntegerField()
    estudante = serializers.CharField()
    turma = serializers.CharField()
    ano_letivo = serializers.IntegerField()
    situacao_matricula = serializers.CharField()
    periodos = PeriodoSerializer(many=True)
    disciplinas = DisciplinaBoletimSerializer(many=True)
    resultado_final = ResultadoFinalSerializer(allow_null=True)
    pareceres = ParecerSerializer(many=True, help_text="Vazio se a rede não habilitou.")


class PeriodoLancamentoSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    ordem = serializers.IntegerField()
    nome = serializers.CharField()
    fechado = serializers.BooleanField(help_text="Período fechado para a turma: sem lançamentos.")


class CriterioSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    nome = serializers.CharField()
    pontuacao_maxima = serializers.DecimalField(
        max_digits=5, decimal_places=2, coerce_to_string=True
    )


class ModoDeLancamentoSerializer(serializers.Serializer):
    lancamento = serializers.ChoiceField(
        choices=["direto", "criterios"],
        help_text="`direto`: nota do período por estudante. `criterios`: por avaliação.",
    )
    periodos = PeriodoLancamentoSerializer(many=True)
    criterios = CriterioSerializer(many=True, help_text="Vazio no lançamento direto.")


class NotaDiretaSerializer(serializers.Serializer):
    matricula = serializers.IntegerField(min_value=1)
    valor = serializers.DecimalField(
        max_digits=4, decimal_places=2, min_value=0, max_value=10, coerce_to_string=True
    )


class NotasEntradaSerializer(serializers.Serializer):
    periodo = serializers.IntegerField(min_value=1)
    notas = NotaDiretaSerializer(many=True, allow_empty=False, max_length=200)

    def validate_notas(self, valor):
        ids = [n["matricula"] for n in valor]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Matrícula repetida.")
        return valor


class NotasSerializer(serializers.Serializer):
    periodo = serializers.IntegerField()
    notas = NotaDiretaSerializer(many=True)


class AvaliacaoSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    periodo = serializers.IntegerField(source="periodo_id")
    criterio = serializers.IntegerField(source="criterio_id")
    criterio_nome = serializers.CharField(source="criterio.nome")
    descricao = serializers.CharField()
    pontuacao_maxima = serializers.DecimalField(
        max_digits=5, decimal_places=2, coerce_to_string=True
    )
    notas_lancadas = serializers.IntegerField(source="total_notas")


class AvaliacaoEntradaSerializer(serializers.Serializer):
    periodo = serializers.IntegerField(min_value=1)
    criterio = serializers.IntegerField(min_value=1)
    descricao = serializers.CharField(max_length=120)
    pontuacao_maxima = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0)


class AvaliacaoEdicaoSerializer(serializers.Serializer):
    descricao = serializers.CharField(max_length=120, required=False)
    pontuacao_maxima = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=0, required=False
    )

    def validate(self, dados):
        if not dados:
            raise serializers.ValidationError("Informe descricao e/ou pontuacao_maxima.")
        return dados


class NotaDeAvaliacaoSerializer(serializers.Serializer):
    matricula = serializers.IntegerField(min_value=1)
    valor = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=0, allow_null=True, coerce_to_string=True,
        help_text="Pontos de 0 até a pontuação da avaliação; null apaga a nota.",
    )  # fmt: skip


class NotasDeAvaliacaoEntradaSerializer(serializers.Serializer):
    notas = NotaDeAvaliacaoSerializer(many=True, allow_empty=False, max_length=200)

    def validate_notas(self, valor):
        ids = [n["matricula"] for n in valor]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Matrícula repetida.")
        return valor


class NotasDeAvaliacaoSerializer(serializers.Serializer):
    avaliacao = serializers.IntegerField()
    pontuacao_maxima = serializers.DecimalField(
        max_digits=5, decimal_places=2, coerce_to_string=True
    )
    notas = NotaDeAvaliacaoSerializer(many=True)


class RecuperacaoEntradaSerializer(serializers.Serializer):
    notas = NotaDiretaSerializer(many=True, allow_empty=False, max_length=200)

    def validate_notas(self, valor):
        ids = [n["matricula"] for n in valor]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Matrícula repetida.")
        return valor


class LinhaRecuperacaoSerializer(serializers.Serializer):
    matricula = serializers.IntegerField()
    estudante = serializers.CharField()
    media_final = serializers.DecimalField(
        max_digits=5, decimal_places=2, allow_null=True, coerce_to_string=True
    )
    resultado = serializers.CharField(
        help_text="Resultado calculado da disciplina (ex.: abaixo_da_media)."
    )
    recuperacao = serializers.DecimalField(
        max_digits=4, decimal_places=2, allow_null=True, coerce_to_string=True
    )
    pode_decidir_conselho = serializers.BooleanField(
        help_text="Verdadeiro só para a gestão e só se a disciplina está sem aprovação por nota."
    )


class RecuperacaoSerializer(serializers.Serializer):
    resultados = LinhaRecuperacaoSerializer(many=True)


class ConselhoEntradaSerializer(serializers.Serializer):
    matricula = serializers.IntegerField(min_value=1)
    justificativa = serializers.CharField(max_length=500)


CAMPOS_DE_EXPERIENCIA = [valor for valor, _rotulo in CampoExperiencia.choices]


class TextoEstrito(serializers.CharField):
    """Só aceita texto de verdade: número, lista ou booleano não viram texto."""

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class DesenvolvimentoSerializer(serializers.Serializer):
    campo = serializers.ChoiceField(choices=CAMPOS_DE_EXPERIENCIA)
    texto = serializers.CharField()


class ParecerDaMatriculaSerializer(serializers.Serializer):
    matricula = serializers.IntegerField()
    periodo = serializers.IntegerField()
    parecer = serializers.CharField(allow_null=True, help_text="Parecer geral; null se não há.")
    desenvolvimento = DesenvolvimentoSerializer(many=True)


class ParecerEntradaSerializer(serializers.Serializer):
    periodo = serializers.IntegerField(min_value=1)
    parecer = TextoEstrito(max_length=4000, required=False)
    desenvolvimento = serializers.DictField(
        child=TextoEstrito(max_length=2000), required=False, allow_empty=False
    )

    def validate_desenvolvimento(self, valor):
        invalidos = sorted(set(valor) - set(CAMPOS_DE_EXPERIENCIA))
        if invalidos:
            raise serializers.ValidationError("Campo de experiência inválido.")
        return valor

    def validate(self, dados):
        if "parecer" not in dados and "desenvolvimento" not in dados:
            raise serializers.ValidationError("Informe parecer e/ou desenvolvimento.")
        return dados


class NivelEscalaSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    sigla = serializers.CharField()
    descricao = serializers.CharField()


class ConceitoDoEstudanteSerializer(serializers.Serializer):
    matricula = serializers.IntegerField(min_value=1)
    nivel = serializers.IntegerField(min_value=1)


class ConceitosSerializer(serializers.Serializer):
    modalidade = serializers.CharField(help_text="conceito ou habilidades.")
    periodo = serializers.IntegerField()
    descritor = serializers.CharField(allow_blank=True)
    niveis = NivelEscalaSerializer(many=True)
    conceitos = ConceitoDoEstudanteSerializer(many=True)


class ConceitosEntradaSerializer(serializers.Serializer):
    periodo = serializers.IntegerField(min_value=1)
    descritor = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    conceitos = ConceitoDoEstudanteSerializer(many=True, allow_empty=False, max_length=200)

    def validate_conceitos(self, valor):
        ids = [c["matricula"] for c in valor]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Matrícula repetida.")
        return valor


class PeriodoDoCalendarioSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    nome = serializers.CharField()
    inicio = serializers.DateField()
    fim = serializers.DateField()
    prazo_lancamento = serializers.DateField(allow_null=True)


class EventoDoCalendarioSerializer(serializers.Serializer):
    data = serializers.DateField()
    tipo = serializers.CharField(help_text="feriado, recesso ou sabado_letivo.")
    descricao = serializers.CharField(allow_blank=True)
    escopo = serializers.CharField(help_text="rede ou escola.")


class CalendarioSerializer(serializers.Serializer):
    de = serializers.DateField()
    ate = serializers.DateField()
    periodos = PeriodoDoCalendarioSerializer(many=True)
    eventos = EventoDoCalendarioSerializer(many=True)


class PendenciaSerializer(serializers.Serializer):
    disciplina = serializers.IntegerField(help_text="Id da disciplina na turma.")
    disciplina_nome = serializers.CharField()
    turma_nome = serializers.CharField()
    periodo = serializers.IntegerField()
    periodo_nome = serializers.CharField()
    prazo_lancamento = serializers.DateField(allow_null=True)
    notas_pendentes = serializers.IntegerField(
        help_text="Estudantes ativos sem nota do período nesta disciplina."
    )


class RegistroDeFrequenciaSerializer(serializers.Serializer):
    data = serializers.DateField(source="aula.data")
    aula = serializers.IntegerField(source="aula.numero", help_text="Número da aula no dia.")
    disciplina = serializers.CharField(source="aula.turma_disciplina.disciplina.nome")
    situacao = serializers.CharField(help_text="presente, falta ou justificada.")


class AplicativoAutorizadoSerializer(serializers.Serializer):
    id = serializers.IntegerField(source="pk")
    nome = serializers.CharField(source="name")
