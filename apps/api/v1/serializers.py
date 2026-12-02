from rest_framework import serializers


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
