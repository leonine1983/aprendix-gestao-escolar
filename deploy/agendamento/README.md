# Agendamento (systemd)

Decisões (tomadas em 10/12/2026 por delegação do dono do projeto): backup diário às 03:00 (RPO de
24 h), limpeza diária às 04:00, retenção de 30 diários + 12 semanais, falha de qualquer etapa
dispara `aprendix-alerta@%n.service` (a unidade de alerta é da infraestrutura: e-mail, chat etc.;
**não incluída aqui**).

Instalação (como root):
1. Copie os quatro arquivos para `/etc/systemd/system/`, o código para `/opt/aprendix` e crie os
   usuários `aprendix` e `aprendix-backup`.
2. `/etc/aprendix/aprendix.env` (modo 600): variáveis de produção (`.env.example`).
   `/etc/aprendix/backup.env` (modo 600): `DB_*` com um usuário de banco SOMENTE LEITURA para o
   backup, `BACKUP_DESTINO=/var/backups/aprendix`, `BACKUP_AGE_DESTINATARIO=age1...` (chave pública),
   `BACKUP_AGE_IDENTIDADE=` caminho da chave privada **só se a verificação rodar nesta máquina**.
   Recomendado: verificar em OUTRA máquina que tenha a chave privada (o servidor da aplicação não
   deve guardá-la); nesse caso rode só `fazer` aqui e `verificar` lá.
3. `systemctl daemon-reload && systemctl enable --now aprendix-backup.timer aprendix-limpeza.timer`
4. Copie os backups para armazenamento FORA do servidor (outra conta/região).
5. Teste de restauração real ao menos uma vez por mês, e a cada mudança de versão do PostgreSQL.

Alternativa com cron: `0 3 * * * . /etc/aprendix/backup.env; /opt/aprendix/scripts/rotina_backup.sh`
e `0 4 * * * cd /opt/aprendix && python manage.py cleartokens && python manage.py limpar_tentativas_login --dias 30`.

**Não verificado**: execução dos arquivos de unidade em um systemd real (aqui só a rotina foi
executada, ver docs/PRODUCAO.md). Gere os arquivos `age` com `age-keygen -o chave.txt`; guarde a chave
privada offline (cofre), pois sem ela o backup não pode ser restaurado.
