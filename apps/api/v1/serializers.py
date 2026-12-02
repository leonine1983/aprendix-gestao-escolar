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
