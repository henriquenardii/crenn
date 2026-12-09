# CreNN · Acordou? O Cre já apurou.

Jornal diário de política (Brasil, mundo e Goiás) escrito com o Claude, publicado num site e enviado por e-mail às 7h.

## Como funciona

Todo dia, às 5h45 de Brasília, o GitHub roda o robô (`.github/workflows/edicao.yml`):

1. O script `scripts/gerar_edicao.py` pede ao Claude a edição do dia, com pesquisa na web.
2. O site (`docs/`) é atualizado: edição do dia, arquivo em `docs/edicoes/` e feed RSS.
3. O e-mail é criado no Buttondown. A **prévia chega no seu e-mail** e o envio para os inscritos fica **agendado para as 7h**.
4. Se não gostar da prévia, cancele antes das 7h (veja "Cancelar o envio").

Nada de chave ou senha fica no código: as chaves ficam guardadas nos *Secrets* do GitHub.

---

## Passo a passo (uma vez só, ~30 min)

### 1. GitHub: criar o repositório

1. Crie uma conta em github.com (se ainda não tiver).
2. Clique em **New repository**. Nome: `crenn`. Marque **Public** (o GitHub Pages é grátis para repositórios públicos; as chaves continuam secretas). Clique em **Create repository**.
3. Na página do repositório vazio, clique em **uploading an existing file**. Descompacte o `crenn.zip` no computador e arraste **o conteúdo** da pasta (`docs`, `scripts`, `.github`, `README.md`, `requirements.txt`) para a página. Clique em **Commit changes**.
   - A pasta `.github` começa com ponto e pode estar escondida. No Mac, aperte `Cmd + Shift + .` no Finder para ver; no Windows, ative "Itens ocultos" no menu Exibir.
   - Confira depois se existe `.github/workflows/edicao.yml` no repositório. Se não subiu, use **Add file → Create new file**, digite `.github/workflows/edicao.yml` no nome e cole o conteúdo do arquivo. Repita para `cancelar.yml` e `site.yml`.
4. Vá em **Settings → Pages** e, em **Source**, escolha **GitHub Actions**.
5. Seu site vai ficar em `https://SEU-USUARIO.github.io/crenn/`.

### 2. Buttondown: a lista de e-mails

1. Crie uma conta em buttondown.com. O plano grátis vale até 100 inscritos e já inclui a API.
2. Escolha o nome de usuário do jornal (ex.: `crenn`); ele aparece no endereço de inscrição.
3. Em **Settings**, preencha o nome do remetente (CreNN) e, se quiser, uma descrição curta.
4. Em **Settings → API**, copie a **API key**. Não cole em lugar nenhum além do GitHub (passo 4).
5. Inscreva o seu próprio e-mail para ver o que os leitores recebem.

### 3. Anthropic: a chave do Claude

1. Entre em console.anthropic.com e crie uma conta.
2. Em **Billing**, adicione créditos (US$ 10 a 20 já dão para começar) e defina um **limite de gasto mensal** (ex.: US$ 40) para não ter surpresa.
3. Em **API Keys**, crie uma chave chamada `crenn` e copie.

### 4. Guardar as chaves no GitHub

No repositório: **Settings → Secrets and variables → Actions**.

Aba **Secrets** → **New repository secret** (estes ficam escondidos):

| Nome | Valor |
|---|---|
| `ANTHROPIC_API_KEY` | a chave do passo 3 |
| `BUTTONDOWN_API_KEY` | a chave do passo 2 |

Aba **Variables** → **New repository variable**:

| Nome | Valor |
|---|---|
| `BUTTONDOWN_USERNAME` | seu usuário no Buttondown (ex.: `crenn`) |
| `EMAIL_PREVIA` | o e-mail onde você quer receber a prévia |
| `SITE_URL` | `https://SEU-USUARIO.github.io/crenn/` |
| `MODELO` | opcional. Padrão: `claude-sonnet-5-5`. Para textos ainda melhores (e mais caros): `claude-opus-5-5` |

### 5. Testar (nessa ordem)

Vá em **Actions → Edição das 7h → Run workflow** e escolha o modo:

1. **`sem-ia`**: não gasta nada com o Claude. Reaproveita a edição que já está no site e manda a prévia para você. Serve para conferir se o e-mail e o site estão funcionando.
2. **`teste`**: gera uma edição de verdade (custa cerca de US$ 1) e manda **só a prévia** para você. Nada vai para os inscritos.
3. Pronto: a partir do dia seguinte, tudo roda sozinho no modo `normal`.

Se algo falhar, clique na execução com o ✗ vermelho e depois no passo que falhou: a mensagem diz o que faltou (quase sempre uma chave ou variável com nome errado).

---

## Cancelar o envio de hoje

Recebeu a prévia e algo está errado? Antes das 7h, faça **um** destes:

- No GitHub: **Actions → Cancelar o envio de hoje → Run workflow**. O e-mail volta a ser rascunho.
- No Buttondown (dá pelo celular): abra o e-mail agendado e tire o agendamento.

Depois de corrigir, você pode enviar o rascunho manualmente pelo próprio Buttondown.

## Quanto custa

| Item | Custo |
|---|---|
| GitHub (site e robô) | grátis |
| Buttondown | grátis até 100 inscritos; depois, a partir de US$ 9/mês |
| Claude (Sonnet) | estimativa de US$ 0,50 a 1,50 por edição, ou US$ 15 a 45 por mês. Confira o valor real em console.anthropic.com → Usage depois dos primeiros dias |

## Ajustes rápidos

- **Horário do e-mail**: crie a variável `HORA_ENVIO` (padrão `7`). Se mudar muito, ajuste também o horário em `.github/workflows/edicao.yml` (o GitHub usa o horário de Londres, UTC: Brasília + 3h).
- **Plantão urgente**: quando o Claude marca uma história como `urgente` (só em fatos extraordinários), ela abre o site na aba URGENTE e o e-mail com o bloco vermelho do plantão e o Cre reagindo. Em tragédias ele usa a reação de susto, sem explosão.
- **Visual do e-mail**: montado em `email_html`, em `scripts/gerar_edicao.py`. As animações ficam em `docs/email/`.
- **O que o jornal cobre e como escreve**: está no texto `INSTRUCOES`, no começo de `scripts/gerar_edicao.py`.
- **Atrasos**: o GitHub às vezes atrasa o robô em até meia hora. Se a edição ficar pronta depois das 7h, o envio sai 10 minutos depois de pronta.

## Antes de abrir ao público

- O nome **CreNN** é provisório: vale uma consulta com um especialista em marcas por causa da semelhança com a CNN.
- O site e o e-mail já avisam que o texto é feito com IA e pode conter erros. Mantenha esse aviso.
