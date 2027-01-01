"""
What a trace can hold, by name. recorder.py drops everything else before saving.

gen_ai.*, http.* and error.type are OpenTelemetry's names. The first ones come from its conventions
for generative AI (open-telemetry/semantic-conventions-genai, commit 984cd33, read on 2026-12-24),
which are still in «Development»: they can change, and they are written only here. findmyworker.*
are ours, for what the conventions do not cover.

No name holds a text: neither what the person wrote nor what the model answered, nor the
instructions, nor the arguments and the results of a tool. OpenTelemetry leaves them out by
default too. What a tool was asked for is kept as codes and numbers: the trade, not the words.

A sentence does not fit in a code, but a name or a phone number does. Whoever writes one makes sure
that it is ours, and not something that a person or the model wrote.
"""
OPERATION = 'gen_ai.operation.name'
PROVIDER = 'gen_ai.provider.name'
REQUEST_MODEL = 'gen_ai.request.model'
RESPONSE_MODEL = 'gen_ai.response.model'
MAX_TOKENS = 'gen_ai.request.max_tokens'
TEMPERATURE = 'gen_ai.request.temperature'
REASONING_LEVEL = 'gen_ai.request.reasoning.level'
FINISH_REASONS = 'gen_ai.response.finish_reasons'
INPUT_TOKENS = 'gen_ai.usage.input_tokens'
OUTPUT_TOKENS = 'gen_ai.usage.output_tokens'  # the ones the model thought with, included
REASONING_TOKENS = 'gen_ai.usage.reasoning.output_tokens'
AGENT = 'gen_ai.agent.name'
AGENT_ROOT = 'gen_ai.agent.invocation.root'
CONVERSATION = 'gen_ai.conversation.id'
PROMPT = 'gen_ai.prompt.name'
PROMPT_VERSION = 'gen_ai.prompt.version'
TOOL = 'gen_ai.tool.name'
TOOL_TYPE = 'gen_ai.tool.type'
TOP_K = 'gen_ai.retrieval.top_k'
HTTP_STATUS = 'http.response.status_code'
ERROR = 'error.type'

# The whole answer.
FEATURE = 'findmyworker.feature'  # what was used: intake, agent, knowledge or agreements
SOURCE = 'findmyworker.source'  # who answered: model, cache, rules, guard or search
OUTCOME = 'findmyworker.outcome'
REASON = 'findmyworker.reason'  # why the model did not answer

# What was asked for and what came out, in more than one step.
TRADE = 'findmyworker.trade'
ZONE = 'findmyworker.zone'
MINIMUM = 'findmyworker.minimum_rating'
WORKERS = 'findmyworker.workers'  # the ones found, read or shown, in order

# ai_gateway
ROUTE = 'findmyworker.gateway.route'
REQUEST_ID = 'findmyworker.gateway.request_id'  # the one of its rows in ModelCall
DEPLOYMENT = 'findmyworker.gateway.deployment'
ATTEMPT = 'findmyworker.gateway.attempt'
STATES = 'findmyworker.gateway.states'  # «deployment=state», when nobody could answer

# intake
IN_SCOPE = 'findmyworker.intake.in_scope'
URGENCY = 'findmyworker.intake.urgency'
REDACTIONS = 'findmyworker.intake.redactions'
BLOCKED = 'findmyworker.intake.blocked_sentences'

# hiring_agent
TURN = 'findmyworker.agent.turn'
ASKS = 'findmyworker.agent.asks'  # the message has a question
STOPPED = 'findmyworker.agent.stopped'  # why there was no answer
QUALITY = 'findmyworker.agent.quality'  # what the person asked for that only the reviews tell
CLEARED = 'findmyworker.agent.messages_cleared'
NOTED = 'findmyworker.agent.messages_as_notes'
TOOL_OUTCOME = 'findmyworker.tool.outcome'
TRADES = 'findmyworker.proposal.trades'
MEETS = 'findmyworker.proposal.meets'  # whether each one has the quality
REASONS_KEPT = 'findmyworker.proposal.reasons_kept'
NOTICE = 'findmyworker.proposal.notice'

# knowledge. The keys of the passages are the ones of knowledge/corpus.
PASSAGES = 'findmyworker.knowledge.passages'  # the ones the search gave, best first
CITED = 'findmyworker.knowledge.cited'  # the ones the answer rests on
ENOUGH = 'findmyworker.knowledge.enough'  # the search alone would have shown them
MODE = 'findmyworker.knowledge.mode'  # words or hybrid
VERDICTS = 'findmyworker.knowledge.verdicts'  # what the reviewer says of each sentence: yes, partly or no

# agreements. What a chat says is not here: only about which topics, and how much of it was read.
MESSAGES_READ = 'findmyworker.agreements.messages_read'
MESSAGES_TOTAL = 'findmyworker.agreements.messages_total'
MASKED = 'findmyworker.agreements.masked'  # pieces of personal data hidden before anyone reads them
STRIPPED = 'findmyworker.agreements.messages_stripped'  # messages with orders for the model
AGREED = 'findmyworker.agreements.agreed'  # price, date, time, materials
PROPOSED = 'findmyworker.agreements.proposed'
LEFT_OUT = 'findmyworker.agreements.left_out'  # which rule broke each item that is not shown
LOWERED = 'findmyworker.agreements.lowered'  # items said to be agreed that only one of them says

MAX_CODE = 80
MAX_ITEMS = 10


def _code(value):
    """One word: a sentence does not fit."""
    return value if isinstance(value, str) and 0 < len(value) <= MAX_CODE and not any(map(str.isspace, value)) else None


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _flag(value):
    return value if isinstance(value, bool) else None


def _several(kind):
    def read(values):
        if not isinstance(values, (list, tuple)):
            return None
        return [value for value in map(kind, values) if value is not None][:MAX_ITEMS]
    return read


KINDS = {
    **dict.fromkeys((
        OPERATION, PROVIDER, REQUEST_MODEL, RESPONSE_MODEL, REASONING_LEVEL, AGENT, CONVERSATION, PROMPT, PROMPT_VERSION,
        TOOL, TOOL_TYPE, ERROR, FEATURE, SOURCE, OUTCOME, REASON, ROUTE, REQUEST_ID, DEPLOYMENT, URGENCY, TRADE,
        STOPPED, QUALITY, TOOL_OUTCOME, ZONE, MODE,
    ), _code),
    **dict.fromkeys((
        MAX_TOKENS, TEMPERATURE, INPUT_TOKENS, OUTPUT_TOKENS, REASONING_TOKENS, TOP_K, HTTP_STATUS, ATTEMPT,
        REDACTIONS, BLOCKED, TURN, MINIMUM, CLEARED, NOTED, MESSAGES_READ, MESSAGES_TOTAL, MASKED, STRIPPED, LOWERED,
    ), _number),
    **dict.fromkeys((AGENT_ROOT, IN_SCOPE, ASKS, NOTICE, ENOUGH), _flag),
    **dict.fromkeys((
        FINISH_REASONS, STATES, TRADES, MEETS, PASSAGES, CITED, VERDICTS, AGREED, PROPOSED, LEFT_OUT,
    ), _several(_code)),
    WORKERS: _several(_number),
    REASONS_KEPT: _several(_flag),
}


def known(attributes):
    """The attributes with a name of the list and a value of its kind, ready for a JSON. None and '' are not values."""
    read = {name: KINDS[name](value) for name, value in attributes.items() if name in KINDS}
    return {name: value for name, value in read.items() if value is not None}
