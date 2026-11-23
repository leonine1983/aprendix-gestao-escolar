"""Gatilho que torna a tabela de auditoria append-only no PostgreSQL.

Bloqueia UPDATE e DELETE por linha, mesmo para SQL direto. Não bloqueia TRUNCATE
(o Django usa TRUNCATE para limpar o banco em testes) nem impede o dono do banco de
remover o gatilho: a garantia completa exige um papel de banco sem esses privilégios
(Fase 10). Em SQLite (testes rápidos locais) a proteção é só a do ORM.

Atenção ao editar o SQL abaixo: o caractere de porcentagem não pode aparecer nem em
comentários, porque o driver o trata como marcador de parâmetro.
"""

from django.db import migrations

CRIAR = """
CREATE OR REPLACE FUNCTION auditoria_registro_imutavel() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION USING
        MESSAGE = 'auditoria_registroauditoria é append-only (' || TG_OP || ' bloqueado)',
        ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER auditoria_registro_imutavel
    BEFORE UPDATE OR DELETE ON auditoria_registroauditoria
    FOR EACH ROW EXECUTE FUNCTION auditoria_registro_imutavel();
"""

REMOVER = """
DROP TRIGGER IF EXISTS auditoria_registro_imutavel ON auditoria_registroauditoria;
DROP FUNCTION IF EXISTS auditoria_registro_imutavel();
"""


def _aplicar(sql):
    def operacao(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql)

    return operacao


class Migration(migrations.Migration):
    dependencies = [("auditoria", "0001_initial")]

    operations = [migrations.RunPython(_aplicar(CRIAR), _aplicar(REMOVER))]
