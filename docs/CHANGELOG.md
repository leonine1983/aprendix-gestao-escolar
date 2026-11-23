# Changelog

## [Não lançado]

### Adicionado
- Estrutura inicial do projeto Django, settings por ambiente e endpoints de saúde.
- Leitura de configuração por variáveis de ambiente, com falha ao iniciar quando faltam segredos em produção.
- Docker Compose com PostgreSQL e Dockerfile sem root.
- CI com lint, testes em PostgreSQL, verificação de implantação, auditoria de dependências e varredura de segredos.
- Documentação base, ADRs propostos e auditoria do projeto antigo.
