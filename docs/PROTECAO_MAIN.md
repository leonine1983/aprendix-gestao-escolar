# Proteção da branch `main` (a aplicar por quem tem permissão de administrador)

Autorizada pelo dono do repositório em 10/12/2026, mas **não aplicada**: a sessão de desenvolvimento não consegue escrever nesse endpoint do GitHub (proxy devolve 403) e uma segunda tentativa por *rulesets* foi barrada por verificação automática de segurança. Nada foi alterado no GitHub.

## Pela interface (Settings → Branches → Add branch ruleset / protection rule, padrão `main`)
- Require a pull request before merging (aprovações exigidas: 0, pois há um único desenvolvedor; aumentar quando houver revisor).
- Require status checks to pass: `testes` e `segredos` (não exigir "up to date" para não bloquear merges em fila).
- Block force pushes e Restrict deletions.
- Include administrators (recomendado).
- Observação: no plano gratuito, repositório **privado** pode não oferecer proteção de branch; nesse caso é preciso plano pago ou repositório público.

## Pela linha de comando (equivalente)
```
gh api -X PUT repos/leonine1983/aprendix-gestao-escolar/branches/main/protection --input - <<'JSON'
{"required_status_checks":{"strict":false,"contexts":["testes","segredos"]},
 "enforce_admins":true,
 "required_pull_request_reviews":{"required_approving_review_count":0},
 "restrictions":null,"allow_force_pushes":false,"allow_deletions":false}
JSON
```
Depois de aplicada, o fluxo atual (PR + CI verde + merge) continua funcionando; push direto em `main` deixa de ser possível.
