# Testes pendentes

## Existentes (Fase 3)
- Configuração de segurança de produção (falha sem segredos, cookies, HTTPS, HSTS).
- Regressão: nenhum segredo ou chave privada no código.
- Endpoints de saúde, incluindo verificação de banco.

## A criar
- **Fase 4:** autenticação, limite de tentativas, sessão, MFA, IDOR/BOLA por papel e escola, escalada de privilégio, CSRF, auditoria append-only.
- **Fase 5:** regras de matrícula (inclusive concorrência: duas matrículas ativas simultâneas para o mesmo estudante e ano), frequência única por dia, notas dentro da faixa, rastreabilidade de alterações.
- **Fase 7:** testes de contrato das APIs e dos mocks de RH e Merenda; indisponibilidade de serviço externo.
- **Fase 9:** XSS, injeção, upload, rate limiting, desempenho e carga, restauração de backup.

## Observação
Testes de concorrência e de índices parciais exigem PostgreSQL; o CI já o fornece.
