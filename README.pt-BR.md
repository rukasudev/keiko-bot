[English](README.md) | **Português**

<p align="center">
  <img src="docs/readme/keiko.png" alt="Keiko, um corgi laranja de óculos com uma coleira azul" width="110">
</p>

<h1 align="center">Keiko Bot</h1>

<p align="center">
  Um bot de Discord com moderação, avisos de lives, vídeos do YouTube, lembretes de aniversário, compartilhamento de tela, XP e muito mais! Tudo dentro do próprio Discord, em múltiplas línguas.<br>
  Python 3.12 e discord.py, com cada tela de configuração declarada em YAML e executada por um único motor de formulários.
</p>

<p align="center">
  <a href="https://github.com/rukasudev/keiko-bot/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/rukasudev/keiko-bot/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="Dockerfile"><img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-5C5F68"></a>
  <a href="requirements.txt"><img alt="discord.py 2.7.1" src="https://img.shields.io/badge/discord.py-2.7.1-5C5F68"></a>
  <a href="docker-compose.yml"><img alt="MongoDB 7 em replica set" src="https://img.shields.io/badge/MongoDB-7_replica_set-5C5F68"></a>
  <a href="LICENSE"><img alt="Licença AGPL-3.0" src="https://img.shields.io/badge/licen%C3%A7a-AGPL--3.0-5C5F68"></a>
</p>

<p align="center">
  <a href="https://api.keikobot.com/v1/invite">🎂 Adicione o Keiko ao seu servidor!</a> |
  <a href="https://keikobot.com">🐶 keikobot.com</a> |
  <a href="https://discord.gg/Hdg239Cvbd">💬 Servidor de suporte</a>
</p>

## Sumário

- [O que o Keiko faz](#o-que-o-keiko-faz)
- [Tecnologias](#tecnologias)
- [Arquitetura](#arquitetura)
- [O motor de formulários](#o-motor-de-formulários)
- [Design system](#design-system)
- [Modelo de dados e migrations](#modelo-de-dados-e-migrations)
- [Observabilidade](#observabilidade)
- [Releases](#releases)
- [Testes](#testes)
- [Padrões de código para agentes, garantidos por testes](#padrões-de-código-para-agentes-garantidos-por-testes)
- [Ferramentas para agentes](#ferramentas-para-agentes)
- [Decisões de engenharia](#decisões-de-engenharia)
- [Rodar, testar e contribuir](#rodar-testar-e-contribuir)

## O que o Keiko faz

Cada funcionalidade é configurada pelo `/configurar` com passos guiados e uma revisão, e depois
gerenciada pelo painel dela.

Seguem alguns dos truques que o Keiko sabe atualmente:

**Moderação**

- **Mensagens de Boas-Vindas**: recebe cada membro novo num canal, com um banner personalizado
  a partir da foto do membro sobre a imagem do servidor, uma imagem sua ou só o banner.
- **Cargos Automáticos**: dá cargos na entrada de membros ou bots no seu servidor, e você pode
  configurar para os membros também receberem mais cargos conforme o tempo de servidor!
- **Cargos por Reação**: uma mensagem fixa em um canal para os membros poderem escolher os
  cargos que querem receber com base numa lista que você configura!
- **Bloqueio de Links**: bloqueia mensagens com links, e você configura exceções por sites,
  cargos e canais.
- **Bloqueio de Palavras**: você também pode criar uma lista de palavras proibidas no seu
  servidor!

**Notificações**

- **Lembretes de Aniversário**: manda os parabéns para cada membro no dia do aniversário, no
  horário e fuso que você escolher. Se você deixar, os próprios membros cadastram a data deles.
- **Lives da Twitch**: avisa no seu servidor quando um streamer que você segue entra ao vivo, e
  atualiza o aviso quando a live acaba, com quanto tempo ela durou.
- **Lives da Kick**: avisa quando um streamer da Kick que você segue entra ao vivo, e atualiza
  o aviso quando a live acaba.
- **Lives do YouTube**: avisa quando um canal do YouTube que você segue começa uma live, e
  atualiza o aviso quando ela acaba.
- **Vídeos do YouTube**: avisa no seu servidor cada vídeo novo de um canal que você segue!

**Comunidade**

- **XP e Níveis**: XP por conversar no chat e por tempo em call, imagens de comemoração de
  novos níveis ou um resumo diário. Você também pode configurar para os membros receberem
  cargos ao chegar em cada nível.

**Integrações**

- **Comandos do StreamElements**: responde no Discord aos comandos de chat do
  StreamElements de um streamer, com o prefixo do servidor (`ke!` por padrão).

**Seguem alguns exemplos reais dessas funcionalidades:**

<p align="center">
  <img src="app/assets/intros/welcome.pt-br.gif" alt="Um membro novo chega e o Keiko publica uma mensagem de boas-vindas com um banner com o nome do servidor e a foto do membro" height="280">
  <img src="app/assets/intros/twitch.pt-br.gif" alt="O Keiko avisando que caioplays está ao vivo na Twitch, com o título da live, a categoria e um botão Assistir na Twitch" height="280">
</p>

Todas as funcionalidades são configuradas a partir do `/configurar`, que lista cada uma por
categoria, e a opção `funcionalidade` dele abre uma direto. Os comandos que o Keiko registra,
como o Discord mostra em cada idioma:

| Comando (português, inglês) | O que faz | Quem pode usar |
|---|---|---|
| `/configurar`, `/setup` | Todas as funcionalidades a serem configuradas, e também as configurações gerais do Keiko no servidor, como quem pode gerenciar o Keiko, o idioma, o fuso, o prefixo e uma checagem de permissões | Admins e Tutores do Keiko |
| `/moderação limpar`, `/moderation clear` | Apaga as mensagens que os seus filtros escolhem, depois de mostrar quantas são | Gerenciar mensagens, admins e Tutores do Keiko |
| `/aniversário`, `/birthday` | Salva o seu aniversário | Todos, quando os admins permitem |
| `/perfil`, `/profile` | O seu nível, XP e atividade, ou os de outro membro | Todos, com XP e Níveis ativo |
| `/ranking`, `/leaderboard` | Quem está no topo da semana, do mês ou de todos os tempos | Todos, com XP e Níveis ativo |
| `/ajuda`, `/help` | O que o Keiko faz e por onde começar | Todos |
| `/comandos`, `/commands` | Os comandos que você pode usar aqui | Todos |
| `/convidar`, `/invite` | Um card para levar o Keiko a outro servidor | Todos |
| `/ping` | O tempo de resposta do Keiko | Todos |
| `/reportar`, `/report` | Manda um bug para o time, com o andamento por DM | Todos |
| `/suporte`, `/support` | O link do servidor de suporte | Todos |
| Traduzir Mensagem, Translate Message | Menu da mensagem: a mensagem no seu idioma, só para você | Todos |
| Validar Bloqueio de Link, Check Link Blocking | Menu da mensagem: qual regra liberou ou bloqueou cada link | Admins e Tutores do Keiko |

## Tecnologias

| Parte | O que o Keiko usa |
|---|---|
| Linguagem | Python 3.12 |
| Discord | discord.py 2.7.1 |
| Banco de dados | MongoDB 7 |
| Cache | Redis |
| Validação do YAML | pydantic 2 |
| Webhooks | Flask 3.1, para Twitch, YouTube, Kick e lembretes |
| Imagens | Pillow, para os banners e as imagens de XP |
| Criptografia | cryptography e pyrage, para assinaturas e backups |
| Segredos | AWS SSM em produção, `.env` localmente |
| Logs e backups | Grafana Cloud Loki e Cloudflare R2 |
| Métricas | Prometheus e Grafana |
| Containers | Docker e Docker Compose |
| CI e releases | GitHub Actions |
| Testes | pytest, pytest-asyncio e hypothesis |

## Arquitetura

A regra que o código inteiro segue:

> **Python implementa componentes reutilizáveis. O YAML combina esses componentes para criar
> comandos, formulários e fluxos de interação.**

Um comando é uma pasta, `app/commands/<comando>/`, e nada dele mora em outro lugar: a
declaração do comando, o cog, as regras próprias, cada texto nos dois idiomas e a configuração
e o painel ficam todos ali. Todas as pastas são listadas uma vez só, num registro, na ordem de
carga e de execução. As camadas compartilhadas nunca citam um comando: recebem a chave como
parâmetro e só chegam a um comando pelo registro.

```mermaid
flowchart TB
  folder["app/commands/block_words/<br/>a pasta do comando"]
  registry["app/core/commands.py<br/>o registro"]
  forms["app/forms<br/>o motor de formulários"]
  core["app/core, app/ui,<br/>app/integrations"]
  data["app/data<br/>um repositório por coleção"]
  mongo[("MongoDB")]
  redis[("Redis")]
  folder --> registry
  registry -- "command_for(key)" --> forms
  registry -- "hooks, handlers" --> core
  forms --> data
  core --> data
  core --> redis
  data --> mongo
```

Essas regras não são só convenção: testes garantem que o motor e a estrutura continuem
genéricos, sem nada de um comando fora da pasta dele.

## O motor de formulários

Uma configuração ou um painel é uma sessão de um admin sobre um `form.yml` compilado. O
motor fica em `app/forms/`, em camadas com uma direção de dependência fixa:

```
app/forms/
├── vocabulary.yml        definições
├── form/                 motor
│   ├── form_yaml.py      definições
│   ├── actions/          tipos de passo
│   └── responses/        extensões
├── features/             funcionalidades
└── discord/              adaptador do Discord
```

- **Definições**: o schema em que o YAML é escrito, que recusa qualquer chave desconhecida,
  exige os dois idiomas em cada texto e fica congelado depois de montado, e o compilador, que
  aponta o formulário, o passo, o campo e o motivo de cada erro.
- **Motor**: a sessão congelada, os tipos de evento e de efeito e o `decide`, que servem ao
  formulário de configuração e ao painel.
- **Tipos de passo**: cada tipo de passo sabe se desenhar e ler a resposta: abertura, texto,
  escolha única, card, lista e revisão, e um card é montado com vários tipos de seção.
- **Extensões**: validadores, transforms, normalizers e formatadores, cada um registrado pelo
  nome; um validador declara o que precisa ser buscado antes de o `decide` rodar.
- **Funcionalidades**: o contrato que cada comando cumpre: abrir, buscar dados antes, converter
  as respostas em documento e de volta, gravar e rodar ações laterais.
- **Adaptador do Discord**: a única camada do motor que fala com o Discord, com o codec do
  `custom_id`, o lock da sessão, o executor dos efeitos, os cliques atrasados e a
  observabilidade.

### O fluxo de uma interação

Um clique, de ponta a ponta:

```mermaid
sequenceDiagram
  participant D as Discord
  participant A as Adaptador
  participant E as decide
  participant F as Feature
  D->>A: clique k:sessão:revisão:ação
  Note over A: decodifica, trava a sessão
  A->>E: sessão, evento, contexto
  E-->>A: próxima sessão, efeitos
  Note over A: guarda, revisão + 1
  A->>D: Render, OpenModal...
  A->>F: Commit(kind, payload)
  Note over F: grava no MongoDB
  F-->>A: CommitResult
  A->>E: CommitSucceeded
```

Por exemplo, quando dois admins abrem o `/configurar` do Bloqueio de Palavras ao mesmo tempo:

- **Uma sessão por comando rodado.** Cada um ganha a própria sessão, com um id só dela, a
  versão da definição que abriu e uma revisão que só cresce. Um não enxerga as respostas do
  outro.
- **O contexto viaja no botão.** Cada botão da tela leva no `custom_id` o id da sessão, a
  revisão e a ação, então o Keiko sabe de qual sessão e de qual tela veio cada clique.
- **Cada passo é uma revisão nova.** Quando a Ana digita as palavras e avança, a sessão dela
  trava, o `decide` devolve a próxima sessão com as respostas guardadas e a revisão sobe em um.
- **Cliques antigos não bagunçam nada.** Se a Ana clicar num botão de uma tela anterior, o
  Keiko desenha a tela atual de novo em vez de aplicar o clique.
- **No fim, a sessão fecha.** Depois de gravar, a sessão fechada recusa qualquer mudança, e o
  próximo `/configurar` abre uma sessão nova.

### Como se escreve um formulário

Quem escreve um formulário escreve o próprio schema. Um trecho de
`app/commands/block_words/form.yml`, cortado nas chaves comentadas abaixo:

```yaml
steps:
  - type: intro
    key: form
    title:
      en-us: 🔇 Word Blocking
      pt-br: 🔇 Bloqueio de Palavras
    media: intros/block_words.gif

  - type: card
    key: rule
    required:
      all: [words]
    sections:
      - type: modal_input
        key: words
        format: words
        modal:
          validation:
            name: word_list
            # open: the validator's params -> an answer key or a value
            params:
              error: block_words.ui.errors.words
          inputs:
            - multiline: true
              normalize:
                name: word_list
```

O validador e o normalizer `word_list` são compartilhados com outros comandos. O único Python
que é só do Bloqueio de Palavras mantém a regra do AutoMod em dia com o que foi salvo: ele cria
a regra na configuração, edita, desativa enquanto a funcionalidade está pausada, cria de novo
se o Discord a perder e apaga junto com a funcionalidade.

O que mantém o motor confiável:

- **Invariantes I1 a I9** (`tests/forms/test_invariants.py`): o que o exemplo acima mostra vira
  teste, e mais: só o `decide` muda uma sessão; o mesmo id de evento vale uma vez; o render é
  puro; uma funcionalidade nunca recebe a sessão; uma definição inválida nunca compila.
- **Cliques atrasados.** Nenhuma view vive mais que a sessão ou que um restart, então um clique
  atrasado é roteado só pelo `custom_id` e oferece abrir a funcionalidade de novo.
- **Uma primeira resposta por interação.** Toda primeira resposta passa por um lock que o
  relógio de resposta atrasada também usa, então o Keiko nunca responde duas vezes à mesma
  interação (o 40060 do Discord).
- **Os limites do Discord na compilação.** O compilador recusa um card acima dos 40
  componentes do Discord, contados para cada combinação de valores que as regras do card
  podem mostrar.
- **Uma gramática `when`** (`app/core/conditions.py`) compartilhada por formulários e
  arquivos de texto: `is`, `in`, `not_in`, `matches`, `present`, `count`, combinados com
  `all`, `any` e `not`, cada chave conferida contra as respostas produzidas antes dela.

## Design system

Cada tela de configuração e de painel é um card de Components V2. A aparência de todos esses
cards vem de um catálogo só, em `app/design/`, lido uma vez quando o bot sobe:

- **Componentes.** Cada componente é um arquivo YAML que diz o que ele é, quando usar, como o
  Keiko o desenha e quais variantes e regras ele tem.
- **Tokens, estilos e fluxos.** Cores, imagens, textos e botões ficam em `tokens.yml`, qual
  estilo de campo serve para cada dado fica em `styles.yml` e os fluxos ficam em `flows.yml`.
- **Nenhuma aparência no código.** Um teste recusa cor, estilo ou emoji de botão escrito no
  código, e outro confere que cada tela é montada só com componentes do catálogo.
- **Um site do design.** O `make docs` gera uma página com cada componente e cada tela nos dois
  idiomas, e o `design diff` lista as telas que mudaram em relação a uma ref do git.

<p align="center">
  <img src="docs/readme/panel.pt-br.png" alt="O painel do Bloqueio de Links: um card com o título da funcionalidade e a imagem do Keiko, Configurações Gerais e Exceções com um botão Editar cada, o bloco Ações e os botões Pausar, Desativar, Histórico, Estatísticas e Ajuda" width="260">
  <img src="docs/readme/catalog.pt-br.png" alt="O site do design system aberto no Bloqueio de Links: os comandos na lateral, a primeira tela da configuração como aparece no Discord e, ao lado, os componentes, as cores, os textos e os botões dessa tela, cada um com um lápis para editar" width="576">
</p>
<p align="center"><sub>O painel do Bloqueio de Links no Discord e a mesma funcionalidade no site do design system, onde cada tela aparece nos dois idiomas e pode ser editada.</sub></p>

## Modelo de dados e migrations

MongoDB 7 em replica set, acessado pelo cliente assíncrono do pymongo. Cada coleção tem uma
classe pequena de repositório em `app/data/`. O banco define o escopo, e a coleção, o padrão de
acesso:

| Banco | Guarda |
|---|---|
| `keiko` | O Keiko como um todo: configurações, integrações, as contas que ele segue, agendamentos |
| `guild` | O que é de um servidor: configurações, o documento de cada funcionalidade, membros, XP, mensagens publicadas |
| `events` | O que aconteceu: mudanças, guardadas para sempre, atividade e interações por 90 dias e um documento por execução de comando |
| `analytics` | Números derivados dos eventos, escritos só pelo writer do analytics |
| `traces` | Execuções guardadas para depuração, 30 dias |
| `migrations` | O ledger e o lock do runner |

Algumas regras moldam todo documento. O `_id` é a chave natural, então uma escrita repetida não
cria um segundo documento. `options` guarda o que uma pessoa escolheu e `state` o que o Keiko
aprendeu, e um lado nunca escreve no outro. O Redis nunca guarda a verdade: toda chave tem TTL,
então perder o Redis custa velocidade, nunca dados. Toda estrutura em memória tem um teto, e um
teste roda o explain de cada consulta num Mongo de verdade e falha num collection scan que não
tenha um motivo listado.

### Como as migrations rodam

Toda mudança no banco é um arquivo numerado em `app/migrations/`. O `make migrate` roda tudo
nesta ordem:

```mermaid
flowchart TB
  pre["Checagens: nada escrito ainda"] --> schema["arquivos de schema/, em ordem"]
  schema --> data["arquivos de data/, uma transação cada"]
  data --> ledger[("migrations.changelog")]
```

- **Um ledger.** O `migrations.changelog` guarda uma entrada por arquivo aplicado, com o hash
  do arquivo, as contagens e o release que o aplicou.
- **Schema antes de dados.** Os arquivos de schema pendentes rodam antes dos de dados, então um
  arquivo de dados já encontra as coleções e os índices do release dele.
- **Arquivos de dados atômicos.** Cada arquivo de dados e a entrada dele no ledger rodam numa
  transação só, em até 30 segundos.
- **Arquivos aplicados não mudam.** Se um arquivo já aplicado mudar, o run para, e um teste
  confere isso na suíte.
- **Um run por vez.** Um lock impede dois runs juntos e se libera sozinho se um run morrer.
- **O bot não sobe** num banco que ainda não recebeu todas as migrations do código.
- **Expandir, depois contrair.** Um release só acrescenta. Apagar o que a versão anterior lê
  fica para o release seguinte, então o container antigo continua funcionando durante o deploy.
- **A CI migra duas vezes do zero** num replica set de verdade, falha se o segundo run mudar
  qualquer coisa e compara a estrutura com um snapshot.

## Observabilidade

O Keiko registra quatro coisas diferentes, cada uma no seu lugar:

| Tipo | Pergunta | Onde | Por quanto tempo |
|---|---|---|---|
| Operacional | Está saudável? | Prometheus, lido pelo Grafana | A retenção do Grafana |
| Analytics de produto | Como os servidores usam o Keiko? | `events.*` e `analytics.*` no MongoDB | Bruto 90 dias, execuções para sempre |
| Mudanças | Quem mudou o quê, e quando? | `events.changes`, escrito na hora, nunca em lote | Para sempre |
| Depuração | Por que quebrou? | Grafana Cloud Loki e arquivos por hora no Cloudflare R2 | 14 dias e 90 dias |

```mermaid
flowchart LR
  work["Uma unidade de trabalho"] --> trace["Trace<br/>as linhas de log"]
  work --> record["analytics<br/>.record"]
  trace --> loki["Loki<br/>14 dias"]
  trace --> r2["Arquivos por hora<br/>no R2, 90 dias"]
  trace --> cards["Cards de log<br/>no Discord"]
  record --> cards
  record --> mongo[("events<br/>traces")]
  record --> prom["Prometheus"]
```

- **O registro das execuções.** Toda execução termina num documento em `events.commands`, com
  como começou, como terminou e, num formulário, o passo onde parou, nunca um valor digitado.
  Uma execução que falhou ou demorou guarda o trace completo.
- **Cards de log, não linhas de log.** Os canais de log do Discord recebem um card por unidade
  de trabalho: um card do dia com cada execução na thread dele, um card por erro com a contagem
  de repetições e relatórios diários e semanais.
- **Loki e R2.** Cada linha de log é o mesmo JSON nos dois lugares, com os ids de trace,
  sessão, servidor e usuário e o release. Um envio que falhou vai para o stderr e para um
  contador.
- **Prometheus.** 22 métricas `keiko_*` cobrem interações, o tempo da primeira resposta, a
  latência das dependências, o event loop, a memória e os servidores. Todo label vem de uma
  lista fechada.
- **Dashboard e alertas no repositório.** O dashboard de lançamento do Grafana e os alertas
  dele ficam versionados, e um teste recusa qualquer um que leia uma métrica que não existe.
- **Um heartbeat** a cada 60 segundos para um monitor de uptime, então um bot parado, travado
  ou desconectado é notado.

### O que nunca entra no analytics

Conteúdo de mensagem, URL completa, um valor que um admin digitou e o Keiko aceitou, nome de
arquivo, data de aniversário, tokens, tracebacks, nome de canal ou de usuário **nunca entram no
analytics**. A única exceção é um valor que o Keiko recusou, cortado em 100 caracteres e
guardado por 90 dias. O `tests/behavioral/scenarios/test_analytics_funnel_flow.py` digita um
segredo num fluxo de verdade e confere que um valor aceito não aparece em nenhum evento nem em
nenhuma linha de log guardada.

## Releases

Um merge na `main` não faz deploy. O deploy só acontece quando um release é publicado no
GitHub, neste caminho:

```mermaid
flowchart TB
  tag["gh release create v1.0.1"] --> check["check: a suíte inteira"]
  check --> build["build: keiko-bot:v1.0.1"]
  build --> dry["Imagem nova: status e dry run<br/>a versão antiga ainda serve"]
  dry -- falha --> stays["A versão antiga continua servindo"]
  dry --> stop["Para o container antigo<br/>SIGTERM, 30 s"]
  stop --> migrate["Imagem nova: migrate"]
  migrate -- falha --> restart["Sobe o antigo de novo"]
  migrate --> swap["Guarda o antigo de lado<br/>sobe o novo"]
  swap --> ready(["Checagem de pronto"])
  ready -- falha --> fallback["Sobe o antigo de novo"]
  ready -- passa --> clean["Remove o antigo<br/>limpa o Redis, apaga imagens"]
```

- **Deploys por tag.** O workflow de release roda a suíte na tag, gera a imagem dessa versão e
  faz o deploy dela, um por vez. Um pre-release nunca faz deploy, e rodar uma versão antiga de
  novo só puxa a imagem dela.
- **A checagem de pronto** prova que o bot fez login no Discord e continua no ar, não só que
  nada falhou ainda. Um restart ou um login recusado falha na hora.
- **O fallback automático.** O container anterior fica guardado até o novo passar. Se a versão
  nova não sobe, falha na checagem ou é cancelada, o anterior volta como estava.
- **O Redis depois da troca.** Com a versão nova no ar, as chaves aposentadas são apagadas, e
  uma chave sem TTL falha o deploy.
- **Rollback de dados.** Nada desfaz uma migration. O rollback documentado restaura o backup do
  banco tirado antes do release.
- **O ensaio.** Um script roda o release do jeito que o workflow roda, numa VM local no formato
  do servidor de produção, sobre uma cópia do banco e com um bot de teste.

O container roda com memória e swap limitados a 1536 MB, publica as portas de webhook e de
métricas só em `127.0.0.1`, não leva nenhuma credencial na imagem e lê os segredos do AWS
SSM no início.

## Testes

A suíte tem **10k+ testes** em 190 arquivos. Quase todos rodam offline, sem rede e sem token do
Discord, e dão sempre o mesmo resultado. Só 126 precisam de um MongoDB de verdade.

| Camada | Onde |
|---|---|
| Testes unitários e de módulo | `tests/test_*.py`, `tests/core/`, `tests/scripts/` |
| Contratos da plataforma de formulários | `tests/forms/` |
| Cenários de comportamento: fluxos de admin inteiros pela plataforma real | `tests/behavioral/scenarios/` |
| Contratos dos componentes compartilhados | `tests/behavioral/contracts/` |
| Regressões, agrupadas por comando ou componente | `tests/behavioral/regressions/` |
| Golden books: um livro por comando | `tests/behavioral/golden/` |
| Histórias do catálogo: cada variante de cada componente | `tests/behavioral/stories/` |
| Os testes do próprio harness | `tests/behavioral/test_harness.py` |

- **Um harness de Discord próprio.** Imita o Discord com regras estritas e roda o código real,
  incluindo cliques antigos, restarts e os limites do Discord.
- **Transcrições golden.** Um livro por comando guarda cada tela e cada texto. Uma tela que
  muda para o admin precisa ser registrada antes de o livro ser gravado de novo.
- **Contratos compartilhados.** Uma mudança nas camadas compartilhadas só está pronta quando os
  contratos delas passam.
- **Bug vira teste permanente.** Cada bug reportado ganha um teste que falha antes da correção
  e nunca é apagado.
- **O guarda dos testes.** Mede cobertura e mutantes contra uma referência e precisa dizer
  SAFE.
- **Contra um MongoDB de verdade.** As migrations e os planos de consulta rodam num replica set
  na CI.
- **Memória.** Um teste de longa duração falha se o processo começar a vazar memória.

## Padrões de código para agentes, garantidos por testes

O `.claude/rules/code-style.md` tem 34 regras, cada uma escrita depois da revisão de código
de verdade, e cada uma diz o que a garante: 28 são garantidas por um teste ou pelo
`make lint`, 6 pela revisão. Algumas:

- Nenhuma camada compartilhada cita um comando, e um comando nunca importa outro.
- Nenhuma aparência escrita no código e nenhuma chamada bloqueante no motor.
- O lint confere formato, imports, docstrings, complexidade e tipos.
- Cada tipo de YAML tem um schema, e a referência gerada a partir dele precisa estar em dia.
- Cada texto existe nos dois idiomas, ou o bot não sobe.
- Um valor é recusado na tela onde é digitado, nunca depois do Confirmar.
- Comentários curtos, nomes claros e helpers abaixo de quem os chama.

## Ferramentas para agentes

A partir da v1, o repositório é feito para ser trabalhado por pessoas e por agentes de código.
O [CLAUDE.md](CLAUDE.md) é o ponto de partida. Ele diz o que ler antes de cada tipo de mudança,
quais checagens uma mudança precisa passar e como montar uma tela com o catálogo. Seis arquivos
de regras em `.claude/rules/` (estilo de código, planejamento, testes, correção de bugs, fluxo
de trabalho, design web) e quatro skills em `.claude/skills/`:

| Skill | O que faz |
|---|---|
| `keiko-architecture-review` | Uma revisão só de leitura de uma branch, um arquivo ou o projeto inteiro contra estas convenções |
| `keiko-writing-style` | A voz do Keiko e as palavras de cada tela, nos dois idiomas |
| `keiko-investigate` | Transforma um erro, um card de log colado ou um print dele em comandos do `make logs`, no código no ponto do traceback e no registro da execução, e só aponta uma causa a partir de uma fonte primária |
| `keiko-data` | Responde como os servidores usam o Keiko com uma consulta nomeada e só de leitura do `make data` |

- Um comando lê os logs recentes e os antigos, só para leitura.
- Outro responde perguntas prontas sobre como os servidores usam o Keiko, e em produção só lê.
- Um comando cria a pasta de um comando novo que já compila, e outro gera de novo a
  documentação.

A pasta `scripts/` tem scripts próprios do projeto, usados pelo `make` ou direto pela linha de
comando.

## Decisões de engenharia

| Conceito | Como o Keiko aplica |
|---|---|
| Recursos novos do Discord | Comandos de barra, menus de mensagem, cards de Components V2, modais com envio de arquivo e um tradutor de comandos para os dois idiomas |
| Transações no banco | MongoDB 7 em replica set, para as migrations rodarem em transações, com o cliente assíncrono do pymongo |
| Cache que pode sumir | Toda chave do Redis tem TTL, então perder o Redis custa velocidade, nunca dados |
| Schemas estritos | pydantic 2 valida todo arquivo YAML: formulários, textos, o catálogo de design e o de analytics |
| Webhooks verificados | Twitch, YouTube e Kick precisam assinar cada evento, com as assinaturas RSA da Kick conferidas pelo cryptography, e a API de lembretes precisa se autenticar |
| Backups criptografados | pyrage (age) sela o backup diário e o arquivo mensal de eventos |
| Imagem sem segredos | Os segredos vêm do AWS SSM Parameter Store na hora de subir, e a imagem Docker não leva nenhum |
| Logs em dois níveis | Grafana Cloud Loki recebe cada linha a partir de INFO, e o Cloudflare R2 guarda os arquivos de log por hora |
| Monitoramento versionado | prometheus_client e discord-ext-prometheus, com o dashboard e as regras de alerta do Grafana em `docs/grafana/` |
| CI com banco de verdade | `make lint` e a suíte em cada pull request, as migrations contra um replica set de verdade e um workflow de release por tag |
| Testes além da cobertura | Um harness de Discord próprio e um executor de mutantes do próprio projeto, junto com pytest, pytest-asyncio e hypothesis |

## Rodar, testar e contribuir

Você precisa de:

- Python 3.12, Docker com Compose e `make`
- Uma aplicação do Discord com o token de um bot

Crie um `.env` na raiz com estas chaves. O [app/config.py](app/config.py) lista as dos outros
serviços.

```bash
DISCORD_BOT_TOKEN=...
APPLICATION_ID=...
MONGO_URL=mongodb://localhost:27017
REDIS_URL=redis://localhost:6379
```

Depois rode:

```bash
make setup       # o virtualenv e as dependências
make docker-up   # o Redis, e o MongoDB como replica set de um nó
make migrate     # cria o banco, ou aplica o que estiver pendente
make run         # sobe o Keiko
```

Para testar:

```bash
.venv/bin/pip install -r requirements-test.txt   # as dependências de teste
make test-fast    # enquanto você trabalha
make test         # antes de um pull request
make lint         # antes de um pull request
make test-guard   # antes de um pull request
```

### Por onde começar

Comece pelo [CLAUDE.md](CLAUDE.md), depois o doc do tipo de mudança:

| Mudança | Leia |
|---|---|
| Um comando novo | [docs/commands.md](docs/commands.md) |
| Um formulário, um card, um painel, o motor | [docs/form-configuration.md](docs/form-configuration.md) |
| Uma tela | [docs/design-system.md](docs/design-system.md) |
| Um teste | [docs/testing-strategy.md](docs/testing-strategy.md), [docs/form-scenario-testing.md](docs/form-scenario-testing.md) |
| Uma coleção, um índice, uma migration | [docs/data-model.md](docs/data-model.md), [docs/migrations.md](docs/migrations.md) |
| Uma métrica, um evento, uma linha de log | [docs/analytics.md](docs/analytics.md) |
| Um release, o deploy, operar o bot | [docs/releasing.md](docs/releasing.md) |

Todo texto que um usuário vê segue o [estilo de escrita do Keiko](.claude/skills/keiko-writing-style/SKILL.md).

## Licença

[GNU AGPL v3](LICENSE), com um termo adicional: quem rodar o Keiko para outras pessoas, modificado ou não, precisa manter visível o crédito "Baseado no Keiko, de rukasudev" e oferecer o código das suas mudanças a quem usa o bot. O termo completo está no [NOTICE](NOTICE). Copyright (c) 2022 rukasudev.
