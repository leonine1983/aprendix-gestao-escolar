# Guia de instalação do Aprendix no Windows

## Configuração do PostgreSQL e conexão com Django

Este documento reúne os passos para preparar o banco de dados PostgreSQL
em uma nova instalação do Aprendix em um computador Windows, usando o
PowerShell.

> **Importante:** os comandos abaixo consideram PostgreSQL 19 instalado
> no caminho padrão `C:\Program Files\PostgreSQL\19`. Se você instalar
> outra versão, ajuste o número da versão nos caminhos. Nunca
> compartilhe o arquivo `.env` nem publique senhas.

------------------------------------------------------------------------

## 1. Pré-requisitos

-   Windows com PowerShell.
-   Git instalado.
-   Python instalado e disponível pelo comando `py`.
-   PostgreSQL instalado.
-   Código-fonte do Aprendix disponível no computador.

Durante a instalação do PostgreSQL: - Instale o PostgreSQL Server e as
ferramentas de linha de comando. - Defina uma senha para o usuário
administrador `postgres` e guarde-a em local seguro. - Use a porta
padrão `5432`, salvo se houver conflito. - O pgAdmin é opcional; os
passos deste guia usam o PowerShell.

## 2. Abra o PowerShell na pasta do projeto

Abra a pasta do Aprendix no Explorador de Arquivos, clique na barra de
endereço, digite `powershell` e pressione Enter.

Confirme que está na pasta que contém `manage.py`:

``` powershell
Get-ChildItem manage.py
```

Se o arquivo não aparecer, navegue até a pasta correta antes de
continuar.

## 3. Atualize o código do projeto

``` powershell
git pull
```

Se o Git informar conflitos, pare e resolva-os antes de continuar.

## 4. Confira as configurações do arquivo `.env`

O arquivo `.env` deve ficar na raiz do projeto. Abra-o:

``` powershell
notepad .env
```

Na seção do banco de dados, configure:

``` dotenv
DB_NAME=aprendix
DB_USER=aprendix
DB_PASSWORD=COLOQUE_UMA_SENHA_FORTE_AQUI
DB_HOST=127.0.0.1
DB_PORT=5432
```

Use uma senha forte e exclusiva. A senha definida aqui deverá ser
exatamente a mesma que será atribuída ao usuário `aprendix` no
PostgreSQL.

Confira os campos sem exibir a senha:

``` powershell
Select-String -Path .env -Pattern '^DB_(HOST|PORT|NAME|USER)='
```

O resultado esperado é semelhante a:

``` text
DB_NAME=aprendix
DB_USER=aprendix
DB_HOST=127.0.0.1
DB_PORT=5432
```

## 5. Verifique se o serviço PostgreSQL está em execução

``` powershell
Get-Service *postgres*
```

O serviço deve aparecer com status `Running`.

Se estiver parado, inicie-o (abra o PowerShell como Administrador se
necessário):

``` powershell
Get-Service *postgres* | Where-Object {$_.Status -ne 'Running'} | Start-Service
```

Se nenhum serviço aparecer, verifique se o PostgreSQL foi instalado.

## 6. Teste a porta 5432

``` powershell
Test-NetConnection 127.0.0.1 -Port 5432
```

O resultado esperado é:

``` text
TcpTestSucceeded : True
```

Se aparecer `False`, não avance para a criação do banco. Verifique se o
serviço está ativo, qual porta foi configurada e se o PostgreSQL está
escutando nela.

Para verificar as portas comuns:

``` powershell
Get-NetTCPConnection -State Listen |
  Where-Object { $_.LocalPort -in 5432,5433,5434 } |
  Format-Table LocalAddress,LocalPort,State,OwningProcess
```

O arquivo de configuração padrão, na instalação descrita neste guia,
fica em:

``` text
C:\Program Files\PostgreSQL\19\data\postgresql.conf
```

Para consultar a porta configurada:

``` powershell
Select-String -Path "C:\Program Files\PostgreSQL\19\data\postgresql.conf" -Pattern '^\s*#?\s*port\s*='
```

## 7. Entre no PostgreSQL como administrador

No PowerShell, execute:

``` powershell
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" -h 127.0.0.1 -p 5432 -U postgres -d postgres -W
```

Digite a senha do usuário `postgres` definida durante a instalação.

Quando aparecer `postgres=#`, você está dentro do terminal SQL do
PostgreSQL.

Se o comando `psql.exe` não for encontrado, confirme o caminho de
instalação e ajuste o número da versão.

## 8. Crie o usuário e o banco do Aprendix

Primeiro, crie o usuário. Use a mesma senha definida em `DB_PASSWORD` no
`.env`:

``` sql
CREATE USER aprendix WITH PASSWORD 'COLOQUE_A_MESMA_SENHA_DO_ENV';
```

Depois, crie o banco de dados:

``` sql
CREATE DATABASE aprendix OWNER aprendix;
```

Conceda as permissões no banco:

``` sql
GRANT ALL PRIVILEGES ON DATABASE aprendix TO aprendix;
```

**Atenção:** substitua o texto de exemplo pela senha escolhida. Não
digite literalmente `COLOQUE_A_MESMA_SENHA_DO_ENV`.

Se o PostgreSQL responder que o usuário ou o banco já existe, não repita
a criação às cegas. Consulte o estado existente ou peça orientação antes
de alterar dados.

Saia do terminal SQL:

``` sql
\q
```

## 9. Teste o acesso com o usuário da aplicação

No PowerShell:

``` powershell
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" -h 127.0.0.1 -p 5432 -U aprendix -d aprendix -W
```

Digite a senha configurada no `.env`.

Se aparecer:

``` text
aprendix=>
```

a autenticação e o acesso ao banco foram confirmados.

Você pode confirmar a identidade com:

``` sql
SELECT current_database(), current_user;
```

Saia com:

``` sql
\q
```

### Se aparecer erro de autenticação

A mensagem `password authentication failed` normalmente indica que a
senha digitada não corresponde à senha do usuário no PostgreSQL. Entre
novamente como `postgres` e redefina a senha:

``` sql
ALTER USER aprendix WITH PASSWORD 'NOVA_SENHA_FORTE';
```

Depois, atualize `DB_PASSWORD` no `.env` com exatamente a mesma senha e
repita o teste de conexão.

### Se aparecer que o usuário não existe

Entre como `postgres` e crie-o:

``` sql
CREATE USER aprendix WITH PASSWORD 'SENHA_DO_ENV';
```

### Se aparecer que o banco não existe

Entre como `postgres` e crie-o:

``` sql
CREATE DATABASE aprendix OWNER aprendix;
```

Não apague nem recrie um banco existente sem confirmar se ele contém
dados que precisam ser preservados.

## 10. Prepare o ambiente Python

Ative o ambiente virtual existente. Use o comando correspondente à pasta
do projeto:

``` powershell
.\.venv\Scripts\Activate.ps1
```

Ou, se o ambiente se chamar `venv`:

``` powershell
.\venv\Scripts\Activate.ps1
```

Se ainda não houver ambiente virtual, crie um:

``` powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Se o PowerShell bloquear a ativação por política de execução, execute
apenas nesta sessão:

``` powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

E tente ativar novamente.

Instale as dependências do projeto:

``` powershell
py -m pip install --upgrade pip
py -m pip install -r requirements.txt
```

Se o projeto exigir o driver psycopg e ele ainda não estiver nas
dependências instaladas:

``` powershell
py -m pip install "psycopg[binary]"
```

## 11. Verifique e prepare o Django

Confirme que o Django consegue carregar as configurações:

``` powershell
py manage.py check
```

Se não houver erros, aplique as migrações:

``` powershell
py manage.py migrate
```

Se o projeto tiver arquivos estáticos e a implantação exigir coletá-los,
siga também as instruções específicas do projeto (por exemplo,
`collectstatic` em produção).

Para iniciar o servidor local de desenvolvimento:

``` powershell
py manage.py runserver
```

Abra no navegador o endereço local indicado pelo Django, normalmente
`http://127.0.0.1:8000/`.

------------------------------------------------------------------------

## 12. Lista rápida de conferência

-   [ ] Estou na pasta que contém `manage.py`.
-   [ ] `git pull` foi concluído sem conflitos pendentes.
-   [ ] PostgreSQL está instalado.
-   [ ] O serviço PostgreSQL está `Running`.
-   [ ] `DB_HOST=127.0.0.1` no `.env`.
-   [ ] `DB_PORT=5432` (ou a porta real do servidor) no `.env`.
-   [ ] `Test-NetConnection 127.0.0.1 -Port 5432` retorna `True`.
-   [ ] O usuário `aprendix` existe.
-   [ ] O banco `aprendix` existe e pertence ao usuário `aprendix`.
-   [ ] O teste `psql` com `aprendix` funciona.
-   [ ] `DB_PASSWORD` no `.env` corresponde à senha do usuário
    PostgreSQL.
-   [ ] Ambiente virtual ativado e `requirements.txt` instalado.
-   [ ] `py manage.py check` não apresenta erros.
-   [ ] `py manage.py migrate` foi concluído.

## 13. Segurança e cuidados

1.  Não envie o `.env` por mensagens, não o publique no Git e não inclua
    senhas em capturas de tela.
2.  Confirme que `.env` está listado no `.gitignore`.
3.  O arquivo `.env.example` ou equivalente deve conter valores
    fictícios, nunca senhas reais.
4.  Faça backup do banco antes de operações de manutenção ou migrações
    arriscadas.
5.  Este guia é para desenvolvimento local. Em produção, use variáveis
    de ambiente seguras, credenciais próprias, backups e as
    configurações de produção do projeto.
6.  Não execute `DROP DATABASE`, não apague a pasta `data` do PostgreSQL
    e não reinstale o servidor para resolver um erro simples de senha.

------------------------------------------------------------------------

## Resumo dos comandos de diagnóstico

Execute na pasta do projeto:

``` powershell
git pull
Select-String -Path .env -Pattern '^DB_(HOST|PORT|NAME|USER)='
Get-Service *postgres*
Test-NetConnection 127.0.0.1 -Port 5432
```

Teste de autenticação do usuário da aplicação:

``` powershell
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" -h 127.0.0.1 -p 5432 -U aprendix -d aprendix -W
```

Verificação do Django:

``` powershell
py manage.py check
py manage.py migrate
```
