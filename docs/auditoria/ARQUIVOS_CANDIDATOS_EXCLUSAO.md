# Candidatos à exclusão no projeto antigo (`aprendix`)

Resultado da auditoria estática de 22/11/2026, commit `7df5ee4`. **Nada foi excluído.** Este repositório novo não herda nenhum desses itens.

Antes de excluir qualquer item do repositório antigo: pesquisar referências diretas e dinâmicas, rodar testes, documentar e fazer em etapas reversíveis.

| Item | Tamanho / nota | Classe | Estado da verificação |
|---|---|---|---|
| `base_static/hub/` (8 modelos `.onnx`) | 482 MB; sem referência em Python, HTML, JS ou CSS | F, H (HUB) | Referências estáticas verificadas |
| `media/` (vídeos, `.wav`, `.cdr`, tutoriais) | ~139 MB; ativos de design | E | Não verificado se há uso em templates |
| `media/imagem_aluno`, `media/escolas`, `media/avatares` | Possível dado pessoal | — | Conteúdo não inspecionado; verificar LGPD |
| `gestao_escolar/happy birthday code/`, `rascunho_documentacao/` | Rascunhos | E | Não verificado |
| `iniciar_registros.py`, `run_migrations.py`, `makemigrations`, `utils.py`, `test_db_env.py` | Scripts na raiz | E ou B | Função não verificada |
| `google60fbdd8d0818c3d6.html` | Verificação de propriedade do Google Search Console | B | Manter até confirmar que o site ainda usa |
| `.DS_Store` e `*.map` | Lixo de sistema e de build | E | Seguro remover |
| `atividadesPedagogicas.html` (27 MB) e `profile.jpg` (9 MB) | Arquivos anormalmente grandes | B | Causa não investigada |
| Nomes de template duplicados entre apps | Risco de colisão | B | Não verificado em execução |

Classes: A essencial, B utilizado e passível de melhoria, C duplicado, D obsoleto, E temporário, F sem referências identificadas, G dependente de sistema externo, H fora do escopo.
