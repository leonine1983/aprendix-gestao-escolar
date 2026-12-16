# Recuperação da verificação em duas etapas

1. Códigos de recuperação (mostrados no cadastro).
2. Código por e-mail: uso único, 10 minutos, 1 envio por minuto e 5 por hora. Ao confirmar,
   o autenticador e os códigos antigos são apagados, as outras sessões e tokens são encerrados,
   o usuário recebe um aviso e cadastra um novo autenticador.
3. Suporte: `python manage.py resetar_mfa --email ... --motivo "..."`.

Configuração: `EMAIL_SERVIDOR`, `EMAIL_PORTA` (587), `EMAIL_USUARIO`, `EMAIL_SENHA`, `EMAIL_TLS`,
`EMAIL_REMETENTE`. Sem `EMAIL_SERVIDOR`, a opção por e-mail fica oculta em produção; em
desenvolvimento, a mensagem aparece no terminal. Rode `python manage.py migrate`.

**Não vale** para superusuário, contas `is_staff` e administradores da rede (vínculo vigente):
para esses, só códigos de recuperação ou suporte.

Risco aceito: nas demais contas, inclusive gestor, secretaria e coordenação, quem tiver a senha
**e** o e-mail da pessoa consegue trocar o autenticador.
