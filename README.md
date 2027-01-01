# FindMyWorker: backend

[Leer en español](README.es.md) · [Live demo](https://find-my-worker-frontend.vercel.app) · [Web app repository](https://github.com/anuarthr/FindMyWorkerFrontend)

FindMyWorker connects people in Santa Marta, Colombia, with plumbers, electricians, painters and other tradespeople. A client describes the problem, finds someone, agrees on the job by chat, approves the hours worked and leaves a review. It is a portfolio project: the people in the demo are invented and the payment is simulated.

This repository holds the API and all the AI: an agent with tools, answers with sources (RAG), a gateway that picks the model and keeps to its quota, conversation memory, traces with OpenTelemetry, an MCP server and evaluations that run in CI. Every AI feature also works without a language model, and has a set of test cases and a measured result.

<p align="center">
  <img src="docs/images/agent.en.png" width="620" alt="The hiring assistant proposes three plumbers and shows, for each one, what the reviews say about their punctuality">
</p>

*Someone asks for a punctual plumber. The assistant puts the best rated one (4.9) last, because a review says that plumber arrived two hours late. It also makes a mistake: it says it found nothing about Marta's punctuality, and a review says «Se demoró un poco en llegar» (took a while to arrive). Local run with invented people: it replays what `gpt-oss-20b` answered on 2026-12-22 to a scenario used to tune its instructions. Prices are in Colombian pesos.*

## Try the demo

Open the [demo](https://find-my-worker-frontend.vercel.app) now and keep reading: the free server sleeps when nobody uses it, and can take a couple of minutes to wake up. Then press **Open the demo** and tap a sample account: there is nothing to sign up for or type. The app is in Spanish and English; the sample data, in Spanish.

| Sample account | What to open |
|---|---|
| Client | **Describe the problem** opens the search, which starts with **Tell me what's wrong**. **Search with the assistant** opens the assistant of the picture, if the server has it switched on. **Help** is in the account menu. In the chat of an order in progress, **What did we agree on?** (in the sample chats it finds the price, the day, the time and the materials) |
| Plumber, electrician or painter | The other side: profile, portfolio, orders and hours |
| Administrator | **AI quality**, **Model gateway** and **AI traces**: who answered each request, how long it took, how many tokens it spent and what failed |

## What the AI does, and how well

The *rules* are word lists and conditions in the code: what answers when there is no language model. NDCG@5 grades the order of the first five results, from 0 to 1.

| Feature | Measured | What that does not prove |
|---|---|---|
| **[Search](docs/RECOMMENDATION_ARCHITECTURE.md)**<br>Write what you need, and it ranks workers by words (TF-IDF), trade, rating and distance | NDCG@5 of **0.861** on 40 test queries. With TF-IDF alone, 0.755 | That real clients would agree: the queries, the 46 workers and the rule that grades them came from the same hand. Distance is not measured |
| **[Tell me what's wrong](docs/PROBLEM_INTAKE.md)**<br>Turns a description into a trade, an urgency and the words to search | `gpt-oss-20b` got the trade right in **23 of 23** test descriptions and the urgency in 22. Rules, without a model: 19 and 15 | That it finds better people: with the search the app uses, the text as written does about as well. And it is a single run, recorded on 2026-12-15 |
| **[Hiring assistant](docs/HIRING_AGENT.md)**<br>An agent, with its own loop and no framework, that searches, reads reviews and proposes up to three people, with the review behind each verdict. It cannot hire, pay or cancel | `gpt-oss-20b` completed **16 of 16** scenarios; rules, 13. It read the reviews right in 6 of 8 cases; rules, 7 | How it does with new requests: its instructions (`a6`) were tuned on those same scenarios, and it is a single live run, on 2026-12-22. On 8 kept apart, an earlier version completed 7 and the rules 5 (6 with today's code) |
| **[Help with sources](docs/KNOWLEDGE_RAG.md)** (RAG)<br>Answers with linked passages from the app's help and from Colombian consumer law, or says it found nothing. It searches by words and, with a provider of vectors, by meaning too (pgvector). A model can write the answer, citing a passage in every sentence | By words, on 30 test questions: the first five passages bring **65%** of the useful ones. It says it found nothing for 7 of the 10 without an answer, and also for 7 of the 20 with one. Written by `gpt-oss-120b`, on 30 others: **14 of 20** right, and it says so for 10 of the 10 without an answer | How the written answers do with new questions: those 30 were used to tune them. They were graded by Claude, a language model, and by no person: of the 14, only 10 are fully backed by what they cite |
| **[What did we agree on?](docs/CHAT_AGREEMENTS.md)**<br>Reads the chat of an order and lists the price, day, time and materials agreed, each with the messages that prove it | 20 test chats with 49 agreements. Rules, the default: **42 right** and 4 made up. `gpt-oss-120b`, with the help of the rules and the checks of the code: 46 right and 2 made up | That the model reads better than the rules: without their help it also gets 42 right, and a difference like this comes up by chance about 3 times in 10 |

Everything that can be measured without calling a model was measured again on 2026-12-28 at commit [`7bce16b`](https://github.com/anuarthr/FindMyWorkerBackend/commit/7bce16b7d98c5695a1e93216ca636b4bf5ca8ffa), with the recorded answers of each model. The live runs were not repeated and keep their own date.

<p align="center">
  <img src="docs/images/agreements.en.png" width="680" alt="On the left, what the client and the plumber agreed in the chat. On the right, the two messages that prove the price">
</p>

*"What did we agree on?" with an invented chat, one of those used to tune the rules. They read it, without a model, and each detail opens the messages that prove it.*

## Under the hood

| Piece | Measured | What that does not prove |
|---|---|---|
| **[Model gateway](docs/AI_GATEWAY.md)**<br>Every call the app makes to a language model goes through it. It counts the quota before asking, pauses a model that keeps failing, tries the next one and keeps errors, latency and tokens for a panel | Simulated days of 240 requests: a model answers **75%** of them with a second model as backup, and 38% without it | What real traffic would do: this one is invented and has the whole quota to itself. Only "Tell me what's wrong" has a second model, from the same provider; the others go straight to the rules or, in the help, to the passages |
| **[Agent memory](docs/AGENT_MEMORY.md)**<br>The conversation lives in PostgreSQL, and each message starts from what fits in 2,500 tokens | After 51 turns, a call takes about **2,450 tokens** instead of 10,000, and keeps 34 of 37 facts | That the model answers as well with less: on the 8 conversations used to tune the notes, in a single live run with earlier instructions (2026-12-23), it got 3 right with the notes in place of the old turns and 5 with everything |
| **[Traces](docs/AI_TRACES.md)**<br>The steps of each answer with OpenTelemetry, kept for 14 days in the app's own database, without any text | In 24 scenarios answered by the rules, the trace alone shows the same **5 failures** as the evaluation | Why a model chose a step: the trace says which one, with what data and what came next |
| **[Filters](docs/PROBLEM_INTAKE.md#privacidad)**<br>They mask the phones, emails, links, addresses and ID numbers they recognize before a text goes to a model. Except in the help, they also take out sentences that give the model orders (prompt injection) | None of **21 attacks** on "Tell me what's wrong" got what it asked for (`gpt-oss-20b`, a single live run, 2026-12-16) | That they stop new attacks, or attacks on the other features: these were written along with the filter, which missed 3 that the instructions stopped. Some ways of writing a phone or an address get through, and names are only masked in the chat |
| **[MCP server](docs/MCP_SERVER.md)**<br>Five tools for an AI assistant: search, read a profile or its reviews, follow an order and ask for a service, once the person confirms | **15 test tasks** pass in CI, each with its call already written | That a model would choose those calls. It has only been tried with the client of the official SDK, not with a desktop assistant |

```mermaid
%%{init: {"flowchart": {"rankSpacing": 28, "nodeSpacing": 40, "wrappingWidth": 420}}}%%
flowchart TB
    web["Web app"] --> api["API (Django)"]
    mcp["MCP server, for AI assistants"] --> api
    api --> ai["Tell me what's wrong · Hiring assistant<br/>Help with sources · What did we agree on?"]
    api --> search["Search"]
    api --- db[("PostgreSQL: PostGIS, pgvector, conversations,<br/>model calls and traces")]
    ai --> filters["Filters"] --> gateway["Model gateway"]
    ai -->|"the assistant's tools"| search
    gateway -.->|"no model can answer"| rules["Rules or literal passages"]
    gateway --> models["gpt-oss-20b and gpt-oss-120b, on Groq"]
    models --> checks["Checks in the code:<br/>people, figures and quotes"]
    rules --> answer["Answer"]
    checks -->|"what passes them"| answer
```

- **The code checks what it can of what a model writes, before anyone sees it**: that the workers came out of a search, that the figures match the data, and that the reviews, messages or passages exist. It does not check the meaning: the mistake in the first picture got through. What fails is left out, goes back to the model or gives way to the rules, depending on the feature.
- **By default no model is called.** `LLM_PROVIDER=simulated` replays recorded answers for the examples and leaves the rest to the rules. With `LLM_PROVIDER=openai` (the format of the API: the models run on Groq) and a key, "Tell me what's wrong" asks a model. The assistant, the written answers and the model that reads the chat are three separate switches, off by default ([.env.example](.env.example)).

## Measured, and left out

| Idea | Result | Why it stayed out |
|---|---|---|
| [Embeddings in the search](users/search_eval/README.md) | NDCG@5 of 0.865 with them and 0.861 without | The difference could be down to chance, and the model does not fit in the 512 MB of the free server |
| [A trained trade classifier](intake/classifier/README.md) | Macro F1 of 0.892 on 63 test texts; word lists, 0.819 | With so few texts, the difference could be down to chance too |
| [A trained reader of reviews](orders/review_aspects/README.md) | Macro F1 of 0.713 on 204 test reviews; word lists, 0.726 | It does not beat the lists, which the assistant uses as a second opinion |
| [A second model that checks the written answers](docs/KNOWLEDGE_RAG.md#otro-modelo-la-revisa) | On 50 new sentences, it finds 4 of the 11 with something wrong and stops 8 of the 39 good ones; counting shared words, 4 and 10 | It does not beat counting words, although it found 23 of 27 on the sentences it was tuned with. It only runs with the written answers, which are off |

Macro F1 is the average of the F1 of each class, which combines precision and recall, from 0 to 1.

## How far to trust these figures

- In the first table, each set of cases is split in two: one part to tune and the other only to report. When a figure comes from the tuning part, the table says so.
- CI measures again on every pull request with the recorded answers, and fails if a result drops. Another test compares the measured figures of this page with those. The live runs are not recorded in the repository, so CI cannot repeat them.
- **All the cases are invented and the sets are small.** Most were written and labelled by Claude, a language model, with no human review. They tell whether a change helps or hurts, not how it would go with real clients.

## Run it

On Linux or WSL, with Docker and Python 3.12 or 3.13. GeoDjango needs system libraries; on Ubuntu, `sudo apt-get install python3-venv binutils gdal-bin libgeos-dev libproj-dev`.

```bash
git clone https://github.com/anuarthr/FindMyWorkerBackend.git
cd FindMyWorkerBackend
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env                         # enough for a local copy
docker volume create backend_postgres_data   # docker-compose.yml expects it
docker compose up -d db                      # PostgreSQL; give it a few seconds

python manage.py migrate
python manage.py seed_demo                   # the people, orders and reviews of the demo
python manage.py load_knowledge              # the sources of the help
daphne -p 8000 core.asgi:application         # the API and the WebSocket of the chat
```

It needs neither Redis nor any key. The [web app](https://github.com/anuarthr/FindMyWorkerFrontend) expects the API at `http://localhost:8000`.

```bash
pip install -r requirements-mcp.txt          # only for the MCP server and its tests
python manage.py test                        # the whole suite

# Measure again, without a key, a network or a database
python manage.py evaluate_search_vectors --split test
python manage.py evaluate_intake --mode recorded --model openai/gpt-oss-20b
python manage.py evaluate_agent --mode rules
python manage.py evaluate_agent_memory
python manage.py evaluate_answers
python manage.py evaluate_agreements --split test
python manage.py simulate_gateway
```

Built with Django 6, Django REST Framework, Channels, PostgreSQL (PostGIS and pgvector), scikit-learn, OpenTelemetry and the MCP SDK. It runs on Render, with the database and the photos on Supabase and the web app on Vercel.

## Documentation

It is in Spanish. Besides the documents linked above:

- [FRONTEND_API_SPEC.md](docs/FRONTEND_API_SPEC.md): the API, starting with the [list of routes](docs/FRONTEND_API_SPEC.md#rutas)
- [AGENT_API.md](docs/AGENT_API.md): the assistant inside the app, with its quota, its times and what it keeps
- [DEPLOYMENT.md](docs/DEPLOYMENT.md): production, step by step
- [TECHNICAL_DECISIONS.md](docs/TECHNICAL_DECISIONS.md): decisions, and what the codes in the comments stand for (HU2, IA-04)

## Author

Anuarth Rincon, [@anuarthr](https://github.com/anuarthr)
