# Aprendix IA — provedor, dados e limites (ADR 009, ADR 011)

## Estado
- Padrão: **desligado** e provedor **simulado**. Em produção só liga com `IA_HABILITADA=true` **e** a rede habilitada.
- Provedor real implementado: **Gemini** (API REST, só pelo backend). O contrato é independente de fornecedor (`apps/ia/provedores.py`); trocar de provedor é adicionar uma classe e uma linha em `PROVEDORES`.
- A diretriz de 10/12 apontava a OpenAI; em 13/12 o responsável decidiu usar o Gemini pelo plano gratuito. Um `ProvedorOpenAI` pode ser adicionado depois sem mudar o resto.

## Painel da plataforma (recomendado)
O superusuário (com MFA) configura tudo em **Painel → Plataforma → Aprendix IA** (`/plataforma/ia/`): ligar, provedor, modelo, plano, aceite do plano gratuito, chave e **testar conexão**. A configuração do painel vale sobre as variáveis abaixo. Para guardar a chave pelo painel, o servidor precisa de `SEGREDOS_CHAVES` (chave Fernet; gere com `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`). **Guarde essa chave mestra fora do banco e dos backups** — sem ela, a chave da API guardada vira ilegível e a IA para de funcionar (é só cadastrar a chave de novo). Depois de ligar aqui, o administrador de cada rede ainda habilita a IA na sua rede.

## Configuração por variáveis de ambiente (alternativa; nunca no repositório)
| Variável | Uso |
|---|---|
| `IA_HABILITADA` | chave global (padrão `false`) |
| `IA_PROVEDOR` | `simulado` ou `gemini` |
| `GEMINI_API_KEY` | chave da API (segredo; não aparece em log, auditoria nem erro) |
| `GEMINI_MODELO` | nome do modelo da sua conta (sem padrão, de propósito) |
| `GEMINI_PLANO` | `gratuito` ou `pago` (obrigatório declarar em produção) |
| `GEMINI_ACEITA_GRATUITO_EM_PRODUCAO` | `true` = aceito os riscos abaixo (exigido se plano gratuito em produção) |

## O que o plano gratuito significa (termos lidos em 13/12/2026, versão arquivada de 17/10/2025 — **confirmar a vigente**)
1. O Google **usa o conteúdo enviado e as respostas** para fornecer, melhorar e desenvolver produtos; **revisores humanos podem ler**.
2. Os termos pedem **não enviar informação sensível, confidencial ou pessoal** ao serviço gratuito.
3. O cliente da API **não pode ser dirigido a, nem provavelmente acessado por, menores de 18 anos**.
No plano pago, o Google informa que não usa os prompts/respostas para melhorar produtos (mantém registros por tempo limitado para detectar abuso).

## Como o Aprendix se protege (confirmado por testes)
- O pedido do usuário **não pode conter dado pessoal** (nome de estudante da rede, CPF, e-mail, telefone, número longo); recusado **antes** de qualquer chamada.
- O único dado interno que pode ir é o **resumo agregado de indicadores** de uma escola (sem nomes).
- Instrução fixa e conteúdo do usuário em campos separados; conteúdo marcado como dado.
- A resposta é só um **rascunho**; nunca altera nota, frequência, matrícula nem resultado; revisão humana obrigatória.
- Limite diário por usuário (1–500, padrão 20); `maxOutputTokens` 1500; timeout 3 s/30 s; sem repetição automática; resposta limitada a 1 MB.
- Auditoria só com ids, tamanhos e provedor; falhas viram mensagem genérica (sem corpo da resposta, sem chave).

## Risco aberto — decisão do responsável antes de uso com escolas reais
O item 3 acima **não é resolvido por código**: o Aprendix tem contas de estudantes (menores). Dúvida a esclarecer com o Google/jurídico: se a restrição alcança uma plataforma em que a IA só é usada por adultos (professores/gestão) mas que também é acessada por menores. Até lá:
- use o plano gratuito apenas em **desenvolvimento e demonstração**, com texto fictício;
- em produção, prefira `GEMINI_PLANO=pago` (ou outro provedor) e documente a base legal (LGPD) e o contrato (DPA) da rede;
- o sistema **recusa** subir em produção com plano gratuito sem o aceite explícito acima.

## Custos e monitoramento
- Plano gratuito tem cota própria do Google (consulte o painel da sua conta). Excedida a cota, o provedor falha e o usuário vê "O serviço de IA não respondeu".
- Cada sugestão registra tokens de entrada/saída (`Sugestao`) — base para relatório de uso. **Pendente**: painel/alerta de consumo e de taxa de falhas.

## Não verificado
Nenhuma chamada real ao Gemini foi feita nesta sessão (sem chave e sem acesso de rede do shell). O formato da chamada segue a documentação oficial (campos `systemInstruction`, `contents`, `generationConfig.maxOutputTokens`, `usageMetadata`) e é testado com sessão falsa. Faça um teste manual com sua chave num ambiente de desenvolvimento antes de ligar.
