import pytest
from django.db import DatabaseError, connection, transaction

from apps.auditoria.models import RegistroAuditoria, RegistroImutavelError
from apps.auditoria.services import registrar, sanitizar
from apps.identidade.models import Usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def registro():
    return registrar("teste.acao", "Entidade", 7, escola_id=3, depois={"campo": "valor"})


def test_registrar_grava_campos():
    usuario = Usuario.objects.create_user(email="quem@exemplo.invalid")
    r = registrar("nota.alterada", "Nota", 42, usuario=usuario, antes={"v": 5}, depois={"v": 6})
    r.refresh_from_db()
    assert (r.acao, r.entidade, r.entidade_id) == ("nota.alterada", "Nota", "42")
    assert r.usuario_id == usuario.pk
    assert r.usuario_email == "quem@exemplo.invalid"
    assert r.antes == {"v": 5}
    assert r.depois == {"v": 6}
    assert r.criado_em is not None


def test_sanitiza_chaves_sensiveis_em_qualquer_nivel():
    limpo = sanitizar(
        {
            "nome": "ok",
            "password": "x",
            "Token_Acesso": "y",
            "aninhado": {"senha_nova": "z", "lista": [{"secret": "w", "ok": 1}]},
        }
    )
    assert limpo["nome"] == "ok"
    assert limpo["password"] == "[removido]"
    assert limpo["Token_Acesso"] == "[removido]"
    assert limpo["aninhado"]["senha_nova"] == "[removido]"
    assert limpo["aninhado"]["lista"][0] == {"secret": "[removido]", "ok": 1}


def test_registro_nao_guarda_segredo_no_banco():
    r = registrar(
        "x", "Y", 1, depois={"password": "segredo-123"}, contexto={"authorization": "Bearer abc"}
    )
    r.refresh_from_db()
    assert "segredo-123" not in str(r.depois)
    assert "Bearer abc" not in str(r.contexto)


def test_ip_ignora_x_forwarded_for(rf):
    requisicao = rf.get("/", REMOTE_ADDR="10.0.0.5", HTTP_X_FORWARDED_FOR="6.6.6.6")
    r = registrar("x", "Y", 1, request=requisicao)
    assert r.ip == "10.0.0.5"


def test_registro_sobrevive_a_remocao_do_usuario():
    usuario = Usuario.objects.create_user(email="saiu@exemplo.invalid")
    r = registrar("x", "Y", 1, usuario=usuario)
    usuario.delete()
    r.refresh_from_db()
    assert r.usuario_email == "saiu@exemplo.invalid"


# --- Imutabilidade no ORM ----------------------------------------------------------------


def test_nao_altera_via_save(registro):
    registro.acao = "adulterada"
    with pytest.raises(RegistroImutavelError):
        registro.save()


def test_nao_apaga_instancia(registro):
    with pytest.raises(RegistroImutavelError):
        registro.delete()


def test_nao_altera_nem_apaga_em_massa(registro):
    with pytest.raises(RegistroImutavelError):
        RegistroAuditoria.objects.update(acao="x")
    with pytest.raises(RegistroImutavelError):
        RegistroAuditoria.objects.all().delete()
    with pytest.raises(RegistroImutavelError):
        RegistroAuditoria.objects.filter(pk=registro.pk).update(acao="x")


def test_bulk_update_tambem_e_bloqueado(registro):
    registro.acao = "outra"
    with pytest.raises(RegistroImutavelError):
        RegistroAuditoria.objects.bulk_update([registro], ["acao"])


# --- Imutabilidade no banco (gatilho PostgreSQL) -----------------------------------------


@pytest.mark.skipif(connection.vendor != "postgresql", reason="gatilho só existe no PostgreSQL")
def test_sql_direto_nao_altera_nem_apaga(registro):
    tabela = RegistroAuditoria._meta.db_table
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as c:
        c.execute(f"UPDATE {tabela} SET acao = 'adulterada' WHERE id = %s", [registro.pk])  # noqa: S608
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as c:
        c.execute(f"DELETE FROM {tabela} WHERE id = %s", [registro.pk])  # noqa: S608
    registro.refresh_from_db()
    assert registro.acao == "teste.acao"
