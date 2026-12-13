# ADR 011 — Decisões de produto e arquitetura aprovadas (12/12/2026)

Estado: **aprovado** pelo responsável do projeto (diretriz executiva de 10/12/2026). Estas decisões não voltam à lista de pendências.

1. **IA**: OpenAI API como provedor inicial; arquitetura independente de fornecedor (interface `ProvedorIA`); chamadas somente pelo backend; segredo só por ambiente; limite e controle de custo; monitoramento. Mantém o ADR 009 (revisão humana; sem dados pessoais de alunos a serviço externo sem base legal).
2. **Contas de alunos**: login individual, RBAC (papel `aluno`), isolamento por objeto (aluno só vê os próprios dados), histórico de aprendizagem, LGPD (menores: minimização, sem exposição pública de desempenho).
3. **Planejamento e comunicados**: dois módulos com permissões, histórico de versões, organização por turma e confirmação de leitura.
4. **Etapas**: Educação Infantil, Ensino Fundamental — Anos Iniciais, Anos Finais e Ensino Médio, com faixas etárias de referência **configuráveis** por rede.
5. **Métricas de aprendizagem**: domínio, evolução, retenção, autonomia e engajamento. XP/gamificação ficam em estruturas separadas e nunca entram como evidência de aprendizagem.

> **Emenda 13/12/2026**: o responsável decidiu usar o **Gemini** (plano gratuito) como provedor inicial no lugar da OpenAI. O restante do item 1 vale igual. Riscos do plano gratuito (uso dos dados pelo provedor, menores de idade) em `docs/IA.md`.

## Ordem de execução
Governança/segurança/infra → contas de alunos → IA → planejamento e comunicados → indicadores e relatórios → homologação.

## Consequências
- Ainda vale: nenhum dado real em testes; nenhuma chamada externa sem controle; segurança antes de funcionalidade.
- Dados pessoais de alunos só irão ao provedor de IA se houver base legal documentada, contrato (DPA) e configuração explícita da rede; o padrão continua desligado.
