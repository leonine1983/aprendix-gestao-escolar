# Testes pendentes

## Existentes (Fase 3)
- Configuração de segurança de produção (falha sem segredos, cookies, HTTPS, HSTS).
- Regressão: nenhum segredo ou chave privada no código.
- Endpoints de saúde, incluindo verificação de banco.

## Existentes (Fase 4, primeira fatia)
- Identidade: e-mail único sem caixa (app e banco), login sem caixa, hash de senha, conta sem senha.
- Isolamento: IDOR/BOLA entre escolas e redes, superusuário sem acesso, vínculo desativado/encerrado/futuro, usuário inativo, escalada de papel, CSRF, JSON malformado, nome inválido, restrições de banco dos vínculos.
- Auditoria: sanitização, IP, imutabilidade no ORM e por SQL direto (PostgreSQL).

- Login: fluxo normal, bloqueio por e-mail e por IP, janela, reset por sucesso, enumeração de contas, `X-Forwarded-For` forjado, entradas hostis, redirect aberto, CSRF, logout, comando de limpeza.

- Superusuário: acesso total, auditoria de consulta e alteração privilegiadas, acesso comum não marcado, `is_staff` sem acesso, inativo e revogado sem acesso.

## A criar
- **MFA:** testar com aplicativo autenticador real e em navegador (fluxo, QR, acessibilidade); concorrência na confirmação do dispositivo.
- **Fase 4 (restante):** recuperação de senha; **concorrência no limite de login** (contagem não atômica) e **em `renomear_escola`** (duas alterações simultâneas); `bulk_create` de vínculo entre redes; limite de requisições; incluir o teste de mutação no CI ou em rotina periódica.
- **Fase 5:** regras de matrícula (inclusive concorrência: duas matrículas ativas simultâneas para o mesmo estudante e ano), frequência única por dia, notas dentro da faixa, rastreabilidade de alterações.
- **Fase 7:** testes de contrato das APIs e dos mocks de RH e Merenda; indisponibilidade de serviço externo.
- **Fase 9:** XSS, injeção, upload, rate limiting, desempenho e carga, restauração de backup.

## Observação
Testes de concorrência e de índices parciais exigem PostgreSQL; o CI já o fornece.

## Etapa A (períodos configuráveis)
- Mutante equivalente: remover `fim > ano.fim` em `_validar_periodos` não é detectado porque `PeriodoLetivo.save()` repete a validação (defesa em profundidade).
- Pendente: tela de configuração de períodos (Fase 6) e verificação em navegador real.
